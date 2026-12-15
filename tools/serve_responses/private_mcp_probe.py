"""Read a reviewed private record through q4t's native HTTPS MCP worker.

Offline unless --read is explicit. No tool execution, automatic retries,
model calls, credentials in arguments, or private response logging.
"""
import argparse
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_gateway import client_policy
from tools.serve_responses import private_record_probe as records
from tools.serve_responses.private_record_probe import check, parse
from tools.serve_service import package

CATALOG = 'tools/list'
RESOURCE = 'resources/read'
DIGESTS = ('engine_sha256', 'policy_sha256', 'ca_sha256', 'catalog_sha256', 'record_sha256')
IDENTITY = ('engine_sha256', 'policy_sha256', 'ca_sha256', 'connector_id', 'generation', 'uri')
SUCCESS = ('mcp_binding_checked', 'mcp_record_matched', 'mcp_tenant_records_matched')


def review(path):
    obj = parse(client_policy.read_private(path))
    check(type(obj) is dict and obj.keys() == {
        'version', 'connector_id', 'generation', 'scope', 'bearer', 'uri', *DIGESTS})
    check(type(obj['version']) is int and obj['version'] == 1)
    for key in DIGESTS:
        check(type(obj[key]) is str and re.fullmatch('[0-9a-f]{64}', obj[key]))
    for key, limit in (('connector_id', 256), ('generation', 128), ('scope', 512),
                       ('bearer', 4096)):
        value = obj[key]
        check(type(value) is str and 0 < len(value) <= limit and re.fullmatch('[!-~]+', value))
    uri = obj['uri']
    check(type(uri) is str and len(uri.encode()) <= 8192 and
          re.fullmatch(r'[A-Za-z][A-Za-z0-9+.-]*:[^\x00-\x20\x7f]+', uri))
    return obj


def binding(binary, args):
    primary = review(args.review)
    accounts = [primary]
    if args.peer_review is not None:
        peer = review(args.peer_review)
        check(all(primary[k] == peer[k] for k in IDENTITY))
        check(all(primary[k] != peer[k] for k in ('scope', 'bearer', 'record_sha256')))
        accounts.append(peer)
    raw = client_policy.read_private(args.policy)
    check(hashlib.sha256(raw).hexdigest() == primary['policy_sha256'])
    policy = parse(raw)
    target, = (t for t in policy['targets'] if t['kind'] == 'connector_id'
               and t['id'] == primary['connector_id'])
    check(target.get('transport', 'http') == 'http' and target['url'].startswith('https://'))
    check(target['generation'] == primary['generation'])
    check(all(a['scope'] in target['scopes'] for a in accounts))
    opts = policy['fetch']
    check(opts['allow_http'] is False and opts.get('max_redirects', 0) == 0 and
          type(opts['timeout_ms']) is int and 0 < opts['timeout_ms'] <= 10000)
    ca = Path(opts['ca_file'])
    check(ca.is_absolute())
    with open(ca, 'rb', opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        check(stat.S_ISREG(os.fstat(f.fileno()).st_mode))
        trust = f.read(records.MAX_CA + 1)
    check(0 < len(trust) <= records.MAX_CA and
          hashlib.sha256(trust).hexdigest() == primary['ca_sha256'])
    check(hashlib.file_digest(binary, 'sha256').hexdigest() == primary['engine_sha256'])
    # q4t validates the policy and returns the digest of the bytes it parsed.
    image = Path('/proc') / str(os.getpid()) / 'fd' / str(binary.fileno())
    package.mcp_policy_binding(image, args.policy, raw)
    return accounts, target['url'], dict(opts, max_redirects=0, ca_file='/proc/self/fd/4'), trust


def transfer(channel, request, end):
    def send(data):
        remaining = end - time.monotonic()
        check(remaining > 0)
        channel.settimeout(remaining)
        channel.sendall(data)

    def recv():
        header = records.receive(channel, records.FRAME.size, end)
        version, sequence, size = records.FRAME.unpack(header)
        check((version, sequence) == (1, 1) and 0 < size <= 5 << 20)
        return parse(records.receive(channel, size, end))

    wire = json.dumps(request, ensure_ascii=False).encode()
    check(0 < len(wire) <= 1 << 20)
    send(records.FRAME.pack(1, 1, len(wire)) + wire)
    reply = recv()
    permitted = reply == {'type': 'before_call'}
    if permitted:
        check(request['method'] == RESOURCE)
        send(b'\x01')
        reply = recv()
    check(reply['type'] == 'result' and reply['call_permitted'] is permitted and
          reply['outcome_unknown'] is False and reply['session'] is None and
          reply['sessions'] == 0 and reply['reply']['commit_unknown'] is False)
    return reply


def exchange(binary, trust, url, options, bearer, method, uri):
    check(method in (CATALOG, RESOURCE))
    request = dict(url=url, exact_target=True, headers={}, authorization=bearer,
                   options=options, timeout_ms=options['timeout_ms'], session=None,
                   method=method, params={'uri': uri} if method == RESOURCE else {})
    # Use the pinned image and trust root on every exchange. A new process
    # cannot reuse a session or a cursor belonging to the other account.
    parent, child = socket.socketpair()
    with parent, child, os.fdopen(os.memfd_create('q4t-mcp-probe-ca'), 'wb') as ca:
        ca.write(trust)
        ca.flush()
        image = fcntl.fcntl(binary.fileno(), fcntl.F_DUPFD_CLOEXEC, 5)
        try:
            command = [binary.name, '--mcp-worker', str(os.getpid()), str(1 << 30)]
            actions = [(os.POSIX_SPAWN_OPEN, i, os.devnull, os.O_RDWR, 0) for i in range(3)]
            actions += [(os.POSIX_SPAWN_DUP2, child.fileno(), 3),
                        (os.POSIX_SPAWN_DUP2, ca.fileno(), 4)]
            pid = os.posix_spawn('/proc/self/fd/' + str(image), command, records.ENV,
                                 file_actions=actions)
        finally:
            os.close(image)
        child.close()
        end = time.monotonic() + 3 + options['timeout_ms'] / 1000
        try:
            result = transfer(parent, request, end)
            parent.settimeout(max(0, end - time.monotonic()))
            check(not parent.recv(1))
            while time.monotonic() < end:
                done, code = os.waitpid(pid, os.WNOHANG)
                if done:
                    pid = None
                    check(os.waitstatus_to_exitcode(code) == 0)
                    return result
                time.sleep(.01)
            raise TimeoutError
        finally:
            if pid is not None:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                os.waitpid(pid, 0)


def denied(result):
    reply = result['reply']
    value = reply.get('value')
    return (reply['status'] == 502 and reply['code'] == 'mcp_http_error' and
            type(value) is dict and type(value.get('upstream_status')) is int and
            value['upstream_status'] in (401, 403))


def succeeded(result, method):
    reply = result['reply']
    return (reply['status'] == 200 and not reply['code'] and result['error'] is None and
            result['call_permitted'] is (method == RESOURCE) and type(result['result']) is dict)


def catalog_digest(tools):
    check(type(tools) is list and len(tools) <= 256)
    names = set()
    for tool in tools:
        name = tool['name']
        check(type(name) is str and name and name not in names and type(tool['inputSchema']) is dict)
        names.add(name)
    # Insensitive to harmless reordering, sensitive to schema and permission changes.
    encoded = json.dumps(sorted(tools, key=lambda t: t['name']), sort_keys=True,
                         allow_nan=False, ensure_ascii=False, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def probe(args):
    with open(args.engine, 'rb', opener=lambda p, f: os.open(p, f | os.O_NONBLOCK)) as binary:
        check(stat.S_ISREG(os.fstat(binary.fileno()).st_mode))
        accounts, url, options, trust = binding(binary, args)
        if not args.read:
            return 'mcp_binding_checked'
        uri = accounts[0]['uri']

        def request(method, bearer=''):
            return exchange(binary, trust, url, options, bearer, method, uri)

        def guarded():
            return all(denied(request(m)) for m in (CATALOG, RESOURCE))

        if not guarded():
            return 'anonymous_denial_unconfirmed'
        paired = len(accounts) == 2
        for account in (accounts + accounts[:1] if paired else accounts):
            listing = request(CATALOG, account['bearer'])
            if not succeeded(listing, CATALOG):
                return 'catalog_unavailable'
            tools = listing['result']['tools']
            if not hmac.compare_digest(catalog_digest(tools), account['catalog_sha256']):
                return 'catalog_mismatch'
            resource_result = request(RESOURCE, account['bearer'])
            if not succeeded(resource_result, RESOURCE):
                return 'authorized_read_failed'
            contents = resource_result['result']['contents']
            if (type(contents) is not list or len(contents) != 1 or
                    contents[0].get('uri') != uri or 'blob' in contents[0]):
                return 'resource_binding_mismatch'
            failure = records.check_record(dict(status=200, value=contents[0].get('text')),
                                           account, accounts)
            if failure:
                return failure
        if not guarded():
            return 'final_anonymous_denial_unconfirmed'
        return 'mcp_tenant_records_matched' if paired else 'mcp_record_matched'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ('engine', 'policy', 'review'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--peer-review', type=Path)
    parser.add_argument('--read', action='store_true')
    args = parser.parse_args(argv)
    try:
        status = probe(args)
    except Exception:
        status = 'preflight_failed'
    print(json.dumps(dict(status=status, automatic_retry=False)))
    return 0 if status in SUCCESS else 1


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(main())
