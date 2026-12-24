"""Real Thor HTTP gateway and native v28 parent with synthetic model decisions."""
from contextlib import ExitStack
import fcntl
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_gateway import gateway
from tools.serve_recovery import access_io, access_store, journal, ledger, test_gateway
from tools.serve_recovery import access_policy as policy

SERVICE = 'abcdef12-4567-4890-abcd-0123456789ab'
ALPHA, BETA, NEW, EXTRA = ('A' * 40, 'B' * 40, 'C' * 40, 'D' * 40)
COUNTS = dict(fixtures=0, gateways=0, inspections=0, rejected=0, writes=0, http=0)
CHAT = '/v1/chat/completions'
CONTROL = '/v1/requests/cancel'


def clients(keys, extra=False):
    result = [dict(id='alpha', api_keys=keys), dict(id='beta', api_keys=[BETA])]
    if extra:
        result.append(dict(id='gamma', api_keys=[EXTRA]))
    return result


class Backend(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.do_POST()

    def do_POST(self):
        owner = self.server.owner
        raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        row = dict(client=self.headers.get('X-Q4T-Client-Id'),
                   token=self.headers.get('X-Q4T-Gateway-Token') == 'e' * 64,
                   bearer='Authorization' in self.headers,
                   lane=self.server.lane, path=self.path)
        owner.records.append(row)
        self.send_response(200)
        if raw and json.loads(raw).get('stream'):
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(b'data: ' + json.dumps(row).encode() + b'\n\n')
            self.wfile.flush()
            owner.release.wait(12)
            self.wfile.write(b'data: [DONE]\n\n')
            self.close_connection = True
        else:
            out = ledger.canonical(row)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)


class Case:
    def __init__(self, directory, binary, engine, ingress, cleanup):
        self.root = directory / 'state'
        self.root.mkdir(mode=0o700)
        self.binding = access_store.binding(self.root, SERVICE)
        self.initial = policy.from_keys(clients([ALPHA]))
        access_store.initialize_bound(self.binding, self.initial)
        self.head = self.root / 'client-access/policy.json'
        self.pending = self.head.with_name('policy.pending')
        self.engine = engine
        self.records = []
        self.release = threading.Event()
        self.address = 'q4t-access-cpu-' + str(uuid.uuid4())
        ports = []
        for lane in ('data', 'control'):
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Backend)
            server.owner = self
            server.lane = lane
            ports.append(server.server_port)
            cleanup.callback(server.server_close)
            threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
            cleanup.callback(server.shutdown)
        with socket.socket() as choose:
            choose.bind(('127.0.0.1', 0))
            self.port = choose.getsockname()[1]
        self.manager = subprocess.Popen(
            [binary, ingress], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env={'PATH': '/nonexistent', 'LC_ALL': 'C'})
        cleanup.callback(self.close)
        base = gateway.policy(dict(test_gateway.config(directory, (self.port, *ports))['policy'],
                                   per_client_inflight=1, global_inflight=8,
                                   per_client_rps=100, burst=128))
        config = dict(version=3, parent_pid=self.manager.pid,
                      parent_start_ticks=journal.process_start(self.manager.pid),
                      address=self.address, policy=base, tls=None, access_deferred=True,
                      tls_lease='q4t-access-tls-' + str(uuid.uuid4()))
        path = directory / 'ingress.json'
        path.write_bytes(ledger.canonical(config))
        path.chmod(0o600)
        self.child = self.call('init', backend=ports[0], operations=ports[1],
                               address=self.address, bootstrap=self.initial)['pid']
        COUNTS['gateways'] += 1
        COUNTS['fixtures'] += 1
        self.wait(lambda: not self.observed()['configured'])

    def call(self, op='status', **args):
        self.manager.stdin.write(ledger.canonical(dict(op=op, **args)) + b'\n')
        self.manager.stdin.flush()
        return json.loads(self.manager.stdout.readline())

    def close(self):
        self.release.set()
        self.manager.stdin.close()
        result = self.manager.wait(timeout=8)
        message = self.manager.stderr.read()
        self.manager.stdout.close()
        self.manager.stderr.close()
        assert result == 0 and not message, (result, message[:128])

    def observed(self):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(1)
            peer.connect('\0' + self.address + '-access')
            peer.send(b'{"op":"status"}')
            return json.loads(peer.recv(4096))['status']

    def wait(self, condition, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            assert self.manager.poll() is None
            try:
                if condition():
                    return
            except (OSError, ValueError):
                pass
            time.sleep(.025)
        raise AssertionError('gateway deadline')

    def sync(self):
        expected = policy.describe(self.data())
        self.wait(lambda: self.call()['current'] and self.observed() == expected)
        assert self.call()['pid'] == self.child

    def begin(self):
        self.call('park', parked=False)
        self.sync()

    def data(self):
        return json.loads(self.head.read_bytes())['state']['policy']

    def update(self, keys, extra=False, large=False):
        with access_store.open_bound(self.binding) as writer:
            prior = writer.head['state']['policy']
            candidate = policy.from_keys(clients(keys, extra), prior)
            if large:
                for i in range(policy.MAX_HISTORY - len(candidate['key_owners'])):
                    digest = hashlib.sha256(f'old-test-key-{i}'.encode()).hexdigest()
                    candidate['key_owners'][digest] = 'alpha'
            receipt = writer.transact(str(uuid.uuid4()), prior['revision'], candidate)
            assert receipt['policy_sha256'] == policy.digest(candidate)
        COUNTS['writes'] += 1
        return candidate

    def check(self, valid=True):
        def snapshot():
            return {p: (p.stat().st_ino, p.stat().st_ctime_ns, p.read_bytes())
                    for p in self.head.parent.iterdir()}
        original = snapshot()
        result = subprocess.run([self.engine, 'service', 'verify-access', '--state',
                                 self.root, '--service-id', SERVICE],
                                capture_output=True, env={'PATH': '/nonexistent'}, timeout=5)
        assert snapshot() == original
        text = result.stdout + result.stderr
        for secret in (SERVICE, ALPHA, BETA, NEW, EXTRA, policy.key_digest(ALPHA),
                       'alpha', 'beta', 'key_owners', 'key_sha256'):
            assert secret.encode() not in text
        if valid:
            assert result.returncode == 0 and not result.stderr
            expected = dict(policy.describe(self.data()), format='q4t-managed-access-v1')
            assert json.loads(result.stdout) == expected
            COUNTS['inspections'] += 1
        else:
            assert result.returncode == 1 and not result.stdout
            COUNTS['rejected'] += 1

    def request(self, key, code, path=CHAT, client=None):
        before = len(self.records)
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=4)
        try:
            conn.request('POST', path, '{}', {'Authorization': 'Bearer ' + key})
            response = conn.getresponse()
            raw = response.read()
            assert response.status == code, (path, response.status, code)
            if code == 200:
                assert json.loads(raw) == dict(client=client, token=True, bearer=False,
                    lane='control' if path == CONTROL else 'data', path=path)
            assert len(self.records) == before + (code == 200)
            COUNTS['http'] += 1
        finally:
            conn.close()


def rotation(c):
    c.request(ALPHA, 503)
    c.check()
    c.begin()
    c.request(ALPHA, 200, client='alpha')
    c.request('invalid', 401)
    c.call('grant', business=False)
    c.request(ALPHA, 503)
    c.call('grant', business=True)
    stream = http.client.HTTPConnection('127.0.0.1', c.port, timeout=7)
    try:
        stream.request('POST', CHAT, '{"stream":true}', {'Authorization': 'Bearer ' + ALPHA})
        response = stream.getresponse()
        assert response.status == 200 and b'"client": "alpha"' in response.readline()
        COUNTS['http'] += 1
        c.update([ALPHA, NEW])
        c.sync()
        c.request(NEW, 429)
        c.update([NEW])
        c.sync()
        c.request(ALPHA, 401)
        c.request(NEW, 200, CONTROL, 'alpha')
        c.update([])
        c.sync()
        c.request(NEW, 401)
        c.request(BETA, 200, client='beta')
        c.release.set()
        assert b'[DONE]' in response.read()
    finally:
        c.release.set()
        stream.close()
    c.check()
    c.update([], extra=True)
    c.sync()
    c.request(EXTRA, 503)
    c.call('grant', business=True, extra=True)
    c.request(EXTRA, 200, client='gamma')
    c.request(ALPHA, 401)
    print('PASS HTTP auth, independent lane approval, rotation, SSE, 429, revocation and added client')



def restart(c):
    original = c.head.read_bytes()
    c.update([])
    c.begin()
    c.request(ALPHA, 401)
    c.request(BETA, 200, client='beta')
    expected = c.head.read_bytes()
    c.head.unlink()
    c.wait(lambda: not c.call()['current'])
    assert c.call()['installed'] and not c.head.exists()
    c.request(BETA, 200, client='beta')
    c.request(ALPHA, 401)
    c.call('park', parked=True)
    prior = c.child
    c.child = c.call('restart')['pid']
    COUNTS['gateways'] += 1
    assert c.child != prior
    c.wait(lambda: not c.observed()['configured'])
    c.request(ALPHA, 503)
    c.request(BETA, 503)
    c.call('park', parked=False)
    time.sleep(.2)
    assert not c.call()['installed'] and not c.head.exists()
    c.head.write_bytes(original)
    c.head.chmod(0o600)
    time.sleep(1.3)
    assert not c.call()['installed'] and not c.observed()['configured']
    c.head.write_bytes(expected)
    c.sync()
    c.request(ALPHA, 401)
    c.request(BETA, 200, client='beta')
    print('PASS same live policy on storage loss, no stale startup or revoked key after replacement')


def uncertain(c):
    c.begin()
    c.call('lose')
    c.update([NEW])
    c.wait(lambda: c.call()['dropped'] == 1)
    assert c.call()['installed'] and not c.call()['current']
    assert c.observed() == policy.describe(c.data())
    c.request(ALPHA, 401)
    c.request(BETA, 200, client='beta')
    c.update([])
    c.sync()
    c.request(NEW, 401)
    c.request(BETA, 200, client='beta')
    assert c.data()['revision'] == 2 and c.call()['dropped'] == 1
    print('PASS lost publication acknowledgement, later revocation and unaffected client')


def stalled(c):
    c.begin()
    c.call('hold', active=True)
    c.update([NEW])
    c.wait(lambda: c.call()['held'] >= 3)
    assert c.call()['installed'] and not c.call()['current']
    assert c.observed() == policy.describe(c.initial)
    c.request(ALPHA, 503)
    c.request(BETA, 200, client='beta')
    c.call('hold', active=False)
    c.sync()
    c.request(ALPHA, 401)
    c.request(NEW, 200, client='alpha')
    print('PASS changed owner paused on admin loss, unrelated owner remains available')


def overtaken(c, across=False):
    c.begin()
    c.call('lose')
    c.update([NEW])
    c.wait(lambda: c.call()['dropped'] == 1)
    c.call('hold', active=True)
    c.update([])
    c.wait(lambda: c.call()['held'] >= 2)
    c.call('stale', across=across)
    c.call('hold', active=False)
    c.wait(lambda: c.call()['delayed'] == 1)
    c.sync()
    c.request(NEW, 401)
    c.request(ALPHA, 401)
    c.request(BETA, 200, client='beta')
    if across:
        print('PASS pre-deadline query answered after retirement boundary still requires a new poll')
    else:
        print('PASS delayed status cannot displace an unacknowledged intermediate installation')


def crossing(c):
    overtaken(c, across=True)


def fragments(c):
    c.begin()
    c.call('truncate')
    c.update([], large=True)
    c.wait(lambda: c.call()['truncated'] == 1)
    assert not c.call()['current'] and c.call()['installed']
    assert c.observed() == policy.describe(c.initial)
    c.request(BETA, 200, client='beta')
    c.sync()
    assert c.observed()['history_keys'] == 4096
    c.request(ALPHA, 401)
    c.request(BETA, 200, client='beta')
    print('PASS truncated worker packet preserves active snapshot and bounded retry restores all owners')


def large(c):
    for n in range(128):
        c.update([ALPHA] if n % 2 else [NEW])
    c.update([NEW], large=True)
    assert len(c.head.read_bytes()) > 2 * 128 * 1024
    assert len(json.loads(c.head.read_bytes())['state']['receipts']) == 128
    c.check()
    c.begin()
    assert c.observed()['history_keys'] == 4096
    c.request(ALPHA, 401)
    c.request(NEW, 200, client='alpha')
    c.update([])
    c.sync()
    c.request(NEW, 401)
    c.request(BETA, 200, client='beta')
    print('PASS 4096 historical owners, 128 receipts and multi-frame live revocation')


def pending(c):
    c.update([NEW])
    first = c.head.read_bytes()
    c.update([])
    final = c.head.read_bytes()
    c.head.write_bytes(first)
    damaged = json.loads(final)
    damaged['state']['receipts'][0]['policy_sha256'] = 'a' * 64
    damaged['sha256'] = ledger.digest(damaged['state'])
    c.pending.write_bytes(ledger.canonical(damaged))
    c.pending.chmod(0o600)
    c.check(False)
    c.call('park', parked=False)
    time.sleep(.3)
    assert c.head.read_bytes() == first and c.pending.read_bytes() == ledger.canonical(damaged)
    assert not c.call()['installed'] and not c.observed()['configured']
    c.request(NEW, 503)
    c.pending.write_bytes(final)
    c.wait(lambda: not c.pending.exists())
    c.sync()
    assert c.head.read_bytes() == final
    c.request(NEW, 401)
    c.request(BETA, 200, client='beta')
    c.check()
    print('PASS read-only refusal, damaged pending prefix and exact recovery of a real revocation')


def guards(c):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as claim:
        claim.bind(access_io.claim_address(SERVICE, 'access'))
        c.call('park', parked=False)
        time.sleep(.25)
        assert not c.call()['installed']
        c.request(ALPHA, 503)
    with c.head.with_name('writer.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        c.check(False)
        time.sleep(1.2)
        assert not c.call()['installed']
        c.request(ALPHA, 503)
    c.sync()
    before = c.call()['decisions']
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as foreign:
        foreign.settimeout(2)
        foreign.connect('\0' + c.address)
        try:
            foreign.send(ledger.canonical(dict(version=1, client='alpha', lane='data')))
            assert not foreign.recv(4096)
        except (ConnectionResetError, BrokenPipeError):
            pass
    assert c.call()['decisions'] == before
    c.request(ALPHA, 200, client='alpha')
    print('PASS legacy reader claim, busy writer and unrecognized admission peer')


def different(c):
    c.update([NEW])
    c.begin()
    expected = c.head.read_bytes()
    for change in ('same', 'history', 'slot'):
        head = json.loads(expected)
        value = head['state']['policy']
        if change == 'same':
            value['clients'][0]['key_sha256'] = [policy.key_digest(ALPHA)]
            revision = 1
        else:
            revision = value['revision'] = 2
            if change == 'history':
                value['key_owners'][policy.key_digest(ALPHA)] = 'beta'
            else:
                value['clients'].reverse()
            head['state']['receipts'].append(dict(id=str(uuid.uuid4()), revision=2))
        head['state']['receipts'][-1].update(
            request_sha256=ledger.digest(dict(expected_revision=revision-1, policy=value)),
            policy_sha256=policy.digest(value))
        head['sha256'] = ledger.digest(head['state'])
        c.head.write_bytes(ledger.canonical(head))
        time.sleep(1.2)
        assert c.call()['installed'] and not c.call()['current']
        assert c.observed()['revision'] == 1
        c.request(ALPHA, 401)
        c.request(NEW, 200, client='alpha')
    c.head.write_bytes(expected)
    c.sync()
    c.update([])
    c.sync()
    c.request(NEW, 401)
    print('PASS conflicting revision, transferred history and reordered slots cannot replace live access')


def integrity(c):
    c.update([NEW])
    current = c.head.read_bytes()
    for change in ('format', 'binding', 'marker', 'digest', 'policy', 'request',
                   'duplicate', 'owner', 'oversized', 'permissions', 'link'):
        head = json.loads(current)
        row = head['state']['receipts'][0]
        if change == 'format':
            head['format'] = 'q4t-client-limits-store-v1'
        elif change == 'binding':
            head['service_id'] = str(uuid.uuid4())
        elif change == 'marker':
            head['state_identity'][1] += 1
        elif change == 'policy':
            row['policy_sha256'] = 'b' * 64
        elif change == 'request':
            row['request_sha256'] = 'c' * 64
        elif change == 'owner':
            head['state']['policy']['key_owners'][policy.key_digest(NEW)] = 'beta'
        elif change == 'permissions':
            c.head.chmod(0o644)
        elif change == 'link':
            os.link(c.head, c.root / 'extra')
        head['sha256'] = ledger.digest(head['state']) if change != 'digest' else 'd' * 64
        raw = ledger.canonical(head)
        if change == 'duplicate':
            raw = b'{"state":null,' + raw[1:]
        if change == 'oversized':
            raw += b' ' * policy.MAX_BYTES
        c.head.write_bytes(raw)
        c.check(False)
        if change == 'link':
            (c.root / 'extra').unlink()
        c.head.chmod(0o600)
    c.head.write_bytes(current)
    c.check()
    print('PASS eleven malformed or unsafe snapshots refused without operator writes')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    binary, engine, ingress = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
    for scenario in (rotation, restart, uncertain, stalled, overtaken, crossing,
                     fragments, large, pending, guards, different, integrity):
        with tempfile.TemporaryDirectory(dir=binary.parent) as directory, ExitStack() as cleanup:
            scenario(Case(Path(directory), binary, engine, ingress, cleanup))
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))
