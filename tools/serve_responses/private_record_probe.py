"""Opt-in, one-record check for a private hosted shell HTTPS source.

Run only with the operator's private review and trusted engine. The default
checks the binding offline. --read makes at most two GETs without model access.
No source text, URL, credential, file identity or private digest is reported.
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
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_gateway import client_policy
from tools.serve_service import package


FRAME = struct.Struct('=QQQ')
MAX_FRAME = 512 << 10
MAX_CA = 2 << 20
ENV = {'LC_ALL': 'C', 'MALLOC_ARENA_MAX': '1'}


def check(condition):
    if not condition:
        raise ValueError('invalid record preflight')


def parse(raw):
    return json.loads(raw.decode('utf-8'), object_pairs_hook=client_policy.unique,
                      parse_constant=lambda _: check(False))


def binding(binary, policy_path, review_path):
    review = parse(client_policy.read_private(review_path))
    check(type(review) is dict and review.keys() == {
        'version', 'scope', 'bearer', 'engine_sha256', 'ca_sha256',
        'policy_sha256', 'record_sha256'})
    check(type(review['version']) is int and review['version'] == 1)
    for key in ('engine_sha256', 'ca_sha256', 'policy_sha256', 'record_sha256'):
        check(type(review[key]) is str and re.fullmatch('[0-9a-f]{64}', review[key]))
    token = review['bearer']
    check(type(token) is str and re.fullmatch('[!-~]{1,4096}', token))
    raw = client_policy.read_private(policy_path)
    check(hashlib.sha256(raw).hexdigest() == review['policy_sha256'])
    policy = parse(raw)
    check(review['scope'] in policy['scopes'])
    options = policy['fetch']
    check(options['allow_http'] is False and options['max_redirects'] == 0 and
          type(options['timeout_ms']) is int and 0 < options['timeout_ms'] <= 10000)
    ca = Path(options['ca_file'])
    check(ca.is_absolute())
    with open(ca, 'rb', opener=lambda p, f: os.open(p, f | os.O_NONBLOCK | os.O_NOFOLLOW)) as stream:
        check(stat.S_ISREG(os.fstat(stream.fileno()).st_mode))
        trust = stream.read(MAX_CA + 1)
    check(0 < len(trust) <= MAX_CA and hashlib.sha256(trust).hexdigest() == review['ca_sha256'])
    check(hashlib.file_digest(binary, 'sha256').hexdigest() == review['engine_sha256'])
    # The registered native parser owns URI and scope syntax. It returns the
    # hash of exactly the bytes it parsed. Only these bytes feed the reader.
    image = Path('/proc') / str(os.getpid()) / 'fd' / str(binary.fileno())
    package.shell_network_policy_binding(image, policy_path, raw)
    return review, policy, trust


def receive(channel, size, end):
    chunks = bytearray()
    while len(chunks) < size:
        channel.settimeout(max(0, end - time.monotonic()))
        data = channel.recv(size - len(chunks))
        check(data)
        chunks.extend(data)
    return bytes(chunks)


def read_once(binary, trust, policy, bearer):
    # Use the reviewed executable and CA bytes for both reads. The isolated
    # native worker accepts its command on socket 3. No private argv or env.
    request = dict(url=policy['endpoint'], bearer=bearer,
                   fetch=dict(policy['fetch'], ca_file='/proc/self/fd/4'))
    wire = json.dumps(request).encode()
    check(0 < len(wire) <= MAX_FRAME)
    parent, child = socket.socketpair()
    with parent, child, os.fdopen(os.memfd_create('q4t-probe-ca'), 'wb') as ca:
        ca.write(trust)
        ca.flush()
        # Duplicate the executable above the worker's fixed socket and CA FDs.
        image = fcntl.fcntl(binary.fileno(), fcntl.F_DUPFD_CLOEXEC, 5)
        try:
            command = [binary.name, '--shell-resource-worker', str(os.getpid()), str(2 << 30)]
            actions = [(os.POSIX_SPAWN_OPEN, i, os.devnull, os.O_RDWR, 0) for i in range(3)]
            actions += [(os.POSIX_SPAWN_DUP2, child.fileno(), 3),
                        (os.POSIX_SPAWN_DUP2, ca.fileno(), 4)]
            pid = os.posix_spawn('/proc/self/fd/' + str(image), command, ENV, file_actions=actions)
        finally:
            os.close(image)
        child.close()
        end = time.monotonic() + 3 + policy['fetch']['timeout_ms'] / 1000
        try:
            parent.settimeout(max(0, end - time.monotonic()))
            parent.sendall(FRAME.pack(1, 1, len(wire)) + wire)
            version, sequence, size = FRAME.unpack(receive(parent, FRAME.size, end))
            check((version, sequence) == (1, 1) and 0 < size <= MAX_FRAME)
            reply = parse(receive(parent, size, end))
            parent.settimeout(max(0, end - time.monotonic()))
            check(not parent.recv(1))
            while True:
                child_pid, status = os.waitpid(pid, os.WNOHANG)
                if child_pid:
                    pid = None
                    check(os.waitstatus_to_exitcode(status) == 0)
                    break
                check(time.monotonic() < end)
                time.sleep(0.01)
        finally:
            if pid is not None:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                os.waitpid(pid, 0)
    check(type(reply) is dict and reply['commit_unknown'] is False)
    return reply


def probe(args):
    with open(args.engine, 'rb', opener=lambda p, f: os.open(p, f | os.O_NONBLOCK)) as binary:
        check(stat.S_ISREG(os.fstat(binary.fileno()).st_mode))
        review, policy, trust = binding(binary, args.policy, args.review)
        if not args.read:
            return 'binding_checked'
        # A generic 502 can be DNS, TLS, a redirect or a different HTTP error.
        # Only upstream 401 sets this native, non-retryable rejection marker.
        public = read_once(binary, trust, policy, '')
        if not (public.get('status') == 502 and public.get('code') == 'shell_resource_failed'
                and type(public.get('value')) is dict and
                public['value'].get('suppress_automatic_retry') is True):
            return 'anonymous_denial_unconfirmed'
        result = read_once(binary, trust, policy, review['bearer'])
        if result.get('status') != 200 or result.get('code') or type(result.get('value')) is not str:
            return 'authorized_read_failed'
        body = result['value'].encode()
        if not body or len(body) > 65536 or review['bearer'].encode() in body:
            return 'invalid_record'
        if not hmac.compare_digest(hashlib.sha256(body).hexdigest(), review['record_sha256']):
            return 'record_mismatch'
        return 'record_matched'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ('engine', 'policy', 'review'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--read', action='store_true', help='perform the reviewed private source check')
    args = parser.parse_args(argv)
    try:
        result = probe(args)
    except Exception:
        # Never print exceptions from private file, URI, TLS or reply parsing.
        result = 'preflight_failed'
    print(json.dumps(dict(status=result, automatic_retry=False)))
    return 0 if result in ('binding_checked', 'record_matched') else 1


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    raise SystemExit(main())
