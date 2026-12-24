"""Isolated Guardian and model peers for the real v28 gateway actor."""
from contextlib import ExitStack
import copy
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_gateway import client_policy as cp
from tools.serve_recovery import access_policy, access_store, binding, gateway_config
from tools.serve_recovery import ledger, profile_contract, quota_policy, test_gateway
from tools.serve_recovery import test_profile_contract
from tools.serve_service import capacity, supervisor

ALPHA, BETA, NEW, EXTRA = (letter * 40 for letter in 'ABCD')
COUNTS = dict(actors=0, models=0, gateways=0, http=0, rejected=0, groups=0)
CHAT = '/v1/chat/completions'
CONTROL = '/v1/requests/cancel'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def identity():
    return sha(Path('/proc/self/exe').read_bytes())


def wait(check, seconds=6):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if check():
            return
        time.sleep(.02)
    raise AssertionError('gateway role deadline')


def local_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def policies():
    sample = test_profile_contract.ProfileContractTests()
    sample.setUp()
    record = sample.fixture()
    record['identity']['binary_sha256'] = identity()
    primary = capacity.normalize(dict(version=2, max_tokens=384, max_queued_requests=3))
    sample.config['max_queued_requests'].update(requested=3, effective=3)
    record['profiles'] = profile_contract.profiles(primary)
    for role, proof in record['qualifications'].items():
        proof.update(identity_sha256=ledger.digest(record['identity']),
                     capacity_sha256=ledger.digest(record['profiles'][role]))
    profile_contract.validate(record)
    return record, sample.config


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_args):
        pass

    def do_GET(self):
        assert self.server.control
        options = self.server.data
        fault = options.get('fault')
        code = 200
        if self.path in ('/livez', '/readyz'):
            body = dict(live=True, ready=True, status='ready')
            if fault == self.path:
                body = dict(live=True, ready=False, status='starting')
                code = 503
        else:
            assert self.path == '/v1/config'
            body = copy.deepcopy(options['observed'])
            if fault == 'protocol':
                body['protocol_source_sha256'] = 'a' * 64
            if fault == 'port':
                body['listeners']['operations']['port'] += 1
            if fault == 'capacity':
                body['slots']['capacities'][0] -= 1
            if fault == 'reserved':
                body['limits']['control_connections'] -= 1
            if fault == 'bootstrap':
                body['client_policy']['revision'] += 1
            if fault == 'wait':
                options['waiting'] = True
                time.sleep(.35)
        raw = ledger.canonical(body)
        self.send_response(code)
        self.send_header('Content-Length', str(len(raw)))
        if fault == 'duplicate' and self.path == '/v1/config':
            self.send_header('content-length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        data = self.server.data
        data['forwarded'] += 1
        assert self.rfile.read(int(self.headers['Content-Length'])) == b'{}'
        assert self.headers.get('Authorization') is None
        assert self.headers['X-Q4T-Gateway-Token'] == data['token']
        assert self.path == (CONTROL if self.server.control else CHAT)
        value = dict(client=self.headers['X-Q4T-Client-Id'],
                     generation=data['generation'], path=self.path)
        raw = ledger.canonical(value)
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def backend():
    # A separate disposable process owns both real loopback listener inodes
    # and the per-generation quota socket. It has no model or CUDA access.
    data = json.loads(sys.stdin.readline())
    data.update(forwarded=0, waiting=False, polls=0)
    servers = []
    for control, port in enumerate(data['ports']):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
        server.control, server.data = bool(control), data
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
    address = f"\0q4t-client-policy-{os.geteuid()}-{data['service']}-{data['generation']}"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.bind(address)
    listener.listen()

    def observe():
        while True:
            with listener.accept()[0] as peer:
                try:
                    peer.settimeout(1)
                    assert json.loads(peer.recv(4096)) == dict(op='status')
                    data['polls'] += 1
                    if data.get('outage'):
                        continue
                    peer.send(ledger.canonical(dict(ok=True, error='', status=data['status'])))
                except OSError:
                    pass
    threading.Thread(target=observe, daemon=True).start()
    print('ready', flush=True)
    for line in sys.stdin:
        args = json.loads(line)
        if args.pop('drop_port', False):
            servers[0].shutdown()
            servers[0].server_close()
        data.update(args)
        print(json.dumps({k: data[k] for k in ('forwarded', 'waiting', 'polls')}), flush=True)


class Model:
    def __init__(self, owner, generation, role, token, *, spawn=subprocess.Popen, **args):
        config = owner.plan
        row = test_gateway.snapshot(config, generation, token)
        selected = config['recovery_profiles']['profiles'][role]
        row['binding']['capacity_sha256'] = ledger.digest(selected)
        base = config['backend_policy']
        policy = cp.binding(binding.policy_bytes(base, token))
        observed = copy.deepcopy(owner.config)
        observed['listeners']['public']['port'] = owner.ports[1]
        observed['listeners']['operations']['port'] = owner.ports[2]
        observed['runtime'].update(mtp_enabled=selected['mtp_enabled'],
                                   mtp_k=3 if selected['mtp_enabled'] else None,
                                   media_enabled=False)
        observed['client_policy'].update(policy)
        observed['cuda_async_pool'] = dict(requested_mib=0, effective_limit_bytes=0)
        self.status = dict(profile='q4t-native-client-policy-v1', configured=True,
                           mutable=True, publisher_alive=True, revision=0,
                           sha256=policy['sha256'], content_sha256=policy['content_sha256'],
                           global_inflight=8, global_queued=3,
                           credential_values_redacted=True, clients=['alpha', 'beta'])
        payload = dict(service=owner.id, generation=generation, observed=observed,
                       ports=owner.ports[1:], token=token, status=self.status, **args)
        self.proc = spawn([sys.executable, '-IBu', str(Path(__file__).resolve()), '--backend'],
                          text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.send(payload)
        assert self.proc.stdout.readline().strip() == 'ready'
        who = supervisor.process_identity(self.proc.pid)
        row.update(model_owner=who, model_pid=who['pid'], model_start_ticks=who['start_ticks'],
                   model_admission_open=True, business_ready=False, gateway_bound_model=0)
        self.row = row
        COUNTS['models'] += 1

    def send(self, payload):
        self.proc.stdin.write(json.dumps(payload) + '\n')
        self.proc.stdin.flush()

    def change(self, **kwargs):
        self.send(kwargs)
        return json.loads(self.proc.stdout.readline())

    def stop(self):
        self.proc.stdin.close()
        assert self.proc.wait(timeout=4) == 0
        self.proc.stdout.close()


class Case:
    def __init__(self, binary, ingress, path, cleanup, tls=False, *, synthetic_root=True):
        self.path = path
        self.id = str(uuid.uuid4())
        self.root = path / 'state'
        self.root.mkdir(mode=0o700)
        self.run = path / 'run'
        self.run.mkdir(mode=0o700)
        self.initial = access_policy.from_keys(self.clients([ALPHA]))
        self.access = access_store.binding(self.root, self.id)
        access_store.initialize_bound(self.access, self.initial)
        self.ports = []
        while len(self.ports) < 3:
            port = local_port()
            if port not in self.ports:
                self.ports.append(port)
        registry, self.config = policies()
        value = test_gateway.config(self.run, self.ports)
        del value['nginx'], value['nginx_sha256']
        value.update(version=4, access=self.access,
                     native_ingress=str(ingress), native_ingress_sha256=sha(ingress.read_bytes()),
                     backend_policy=quota_policy.from_base(value['backend_policy']),
                     binary_sha256=identity(), protocol_sha256=registry['identity']['protocol_sha256'],
                     recovery_profiles=registry, capacity_profile=registry['profiles']['primary'])
        value['policy'].update(per_client_rps=100, burst=128)
        self.context = None
        if tls:
            from tools.serve_recovery.test_native_access import certificates
            assets = path / 'assets'
            certificates(assets)
            self.context = ssl.create_default_context(cafile=assets/'ca.pem')
            value.update(tls=dict(certificate=str(assets/'server.pem'),
                                  key=str(assets/'server.key'), ca='',
                                  require_client_certificate=False))
        self.plan = gateway_config.validate(value)
        self.binary = binary
        self.model = self.proc = self.reader = None
        self.override = {}
        self.outage = False
        self.errors = []
        self.calls = 0
        self.serial = 0
        self.file = self.run / 'gateway.json'
        if not synthetic_root:
            return
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.listener.bind(f'\0q4t-{os.geteuid()}-{self.id}')
        self.listener.listen(16)
        cleanup.callback(self.listener.close)
        cleanup.callback(self.close)
        self.launch_model(1)

    @staticmethod
    def clients(keys, extra=False):
        rows = [dict(id='alpha', api_keys=keys), dict(id='beta', api_keys=[BETA])]
        if extra:
            rows.append(dict(id='gamma', api_keys=[EXTRA]))
        return rows

    def rotate(self, keys, extra=False):
        with access_store.open_bound(self.access) as writer:
            prior = writer.head['state']['policy']
            policy = access_policy.from_keys(self.clients(keys, extra), prior)
            writer.transact(str(uuid.uuid4()), prior['revision'], policy)
        address = f'\0q4t-ingress-{os.geteuid()}-{self.id}-{self.serial}-access'

        def installed():
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
                peer.settimeout(1)
                peer.connect(address)
                peer.send(b'{"op":"status"}')
                return json.loads(peer.recv(4096))['status'] == access_policy.describe(policy)
        wait(installed)

    def launch_model(self, generation, role='primary', token='e'*64, **args):
        if self.model:
            self.model.stop()
        self.model = Model(self, generation, role, token, **args)
        self.row = self.model.row.copy()

    def supervise(self):
        try:
            with selectors.DefaultSelector() as events:
                events.register(self.listener, selectors.EVENT_READ)
                events.register(self.channel, selectors.EVENT_READ)
                count = 0
                while True:
                    for event, _ in events.select(2):
                        if event.fileobj == self.listener:
                            with self.listener.accept()[0] as peer:
                                peer.settimeout(1)
                                cred = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                                assert struct.unpack('3i', cred)[0] == self.proc.pid
                                assert json.loads(peer.recv(4096)) == dict(
                                    op='binding', service_id=self.id, version=1)
                                self.calls += 1
                                if not self.outage:
                                    reply = dict(self.row, **self.header)
                                    reply.update(self.override)
                                    peer.send(ledger.canonical(reply))
                        else:
                            raw = self.channel.recv(4096)
                            if not raw:
                                return
                            msg = json.loads(raw)
                            count += 1
                            assert (msg['version'], msg['service_id'], msg['generation'],
                                    msg['sequence']) == (1, self.id, self.serial, count)
                            fields = msg['event']
                            if fields == 'bound':
                                if msg['model_generation'] == self.row['model_generation']:
                                    self.row.update(gateway_bound_model=msg['model_generation'],
                                                    business_ready=True)
                            elif fields == 'unbound':
                                self.row.update(gateway_bound_model=0, business_ready=False)
                                self.failures.append(msg['binding_failure']['reason'])
                            elif fields == 'ready':
                                self.header.update(gateway_ready=True)
                            else:
                                assert fields == 'heartbeat'
                                self.beats += 1
        except BaseException as error:
            self.errors.append(error)

    def start(self, *, corrupt=None, reject=False):
        assert self.proc is None
        self.serial += 1
        self.failures, self.beats = [], 0
        config = copy.deepcopy(self.plan)
        if callable(corrupt):
            corrupt(config)
        raw = ledger.canonical(config) + b'\n'
        self.file.write_bytes(raw)
        self.file.chmod(0o644 if corrupt == 'permission' else 0o600)
        self.channel, end = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        who = supervisor.process_identity(os.getpid())
        env = dict(PATH='/nonexistent', Q4T_SERVICE_ID=self.id,
                   Q4T_GATEWAY_GENERATION=str(self.serial), Q4T_VERSION_RECOVERY='1',
                   Q4T_GUARDIAN_PID=str(os.getpid()),
                   Q4T_GUARDIAN_START=str(who['start_ticks'] + (corrupt == 'ticks')),
                   Q4T_CONTROL_FD=str(end.fileno()))
        parent = 'f'*64 if corrupt == 'parent' else identity()
        digest = 'f'*64 if corrupt == 'digest' else sha(raw)
        self.proc = subprocess.Popen([self.binary, '--managed-gateway', parent, digest,
                                      '--config', self.file],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, pass_fds=(end.fileno(),), env=env)
        end.close()
        COUNTS['actors'] += 1
        if reject:
            assert self.proc.wait(timeout=5) == 1
            assert not (self.run/f'gateway-{self.serial}').exists()
            self.stop(expected=1)
            COUNTS['rejected'] += 1
            return
        self.header = dict(version=1, service_id=self.id, guardian_pid=os.getpid(),
                           guardian_start_ticks=who['start_ticks'], gateway_pid=self.proc.pid,
                           gateway_start_ticks=supervisor.process_identity(self.proc.pid)['start_ticks'],
                           gateway_generation=self.serial, gateway_ready=False)
        self.reader = threading.Thread(target=self.supervise, daemon=True)
        self.reader.start()
        self.await_status(lambda: self.header['gateway_ready'])
        COUNTS['gateways'] += 1

    def await_status(self, fn):
        def poll():
            if self.errors:
                raise self.errors[0]
            assert self.proc.poll() is None, self.proc.returncode
            return fn()
        try:
            wait(poll)
        except AssertionError:
            print('diagnostics', self.calls, self.beats, self.failures[-6:])
            raise

    def bound(self):
        self.await_status(lambda: self.row['business_ready'] and
                          self.row['gateway_bound_model'] == self.model.row['model_generation'])

    def stop(self, expected=0):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
        status = self.proc.wait(timeout=8)
        if self.reader:
            self.reader.join(timeout=3)
            assert not self.reader.is_alive()
        self.channel.close()
        logs = self.proc.stdout.read() + self.proc.stderr.read()
        self.proc.stdout.close()
        self.proc.stderr.close()
        self.proc = self.reader = None
        assert not self.errors, self.errors
        assert status == expected and not logs, (status, len(logs))

    def close(self):
        try:
            self.stop()
        finally:
            if self.model:
                self.model.stop()

    def request(self, key, code, client=None, path=CHAT, reason=None):
        before = self.model.change()['forwarded']
        conn = (http.client.HTTPSConnection('127.0.0.1', self.ports[0], timeout=4,
                                            context=self.context) if self.context else
                http.client.HTTPConnection('127.0.0.1', self.ports[0], timeout=4))
        try:
            conn.request('POST', path, '{}', {'Authorization': 'Bearer ' + key})
            response = conn.getresponse()
            data = response.read()
            assert response.status == code, (response.status, code, self.failures[-3:])
            if code == 200:
                assert json.loads(data) == dict(client=client, path=path,
                                                generation=self.model.row['model_generation'])
            if reason:
                assert json.loads(data)['error']['code'] == reason, reason
            assert self.model.change()['forwarded'] == before + (code == 200)
            COUNTS['http'] += 1
        finally:
            conn.close()


def basic(c):
    c.start()
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    c.request(BETA, 200, 'beta', CONTROL)
    c.request('wrong', 401)
    print('PASS dynamic actor, data and control, private token and client identity')


def faults(c):
    c.start()
    c.bound()
    for override, reason in (
        (dict(stop_requested=True), 'service_stopping'),
        (dict(state='QUARANTINED'), 'service_quarantined'),
        (dict(quota_wait_ms=5000), 'service_quota_wait'),
        (dict(business_ready=False), 'service_recovering'),
    ):
        c.override = override
        c.request(ALPHA, 503, reason=reason)
    c.override = dict(state='READY_DEGRADED')
    c.bound()
    c.request(BETA, 200, 'beta')
    c.override = {}
    c.outage = True
    c.request(ALPHA, 503)
    c.await_status(lambda: not c.row['business_ready'])
    c.outage = False
    c.bound()
    c.request(BETA, 200, 'beta')
    for key in ('model_pid', 'model_start_ticks', 'gateway_generation',
                'gateway_start_ticks', 'guardian_pid', 'gateway_bound_model'):
        c.override = {key: 1234567890}
        c.request(BETA, 503)
        c.override = {}
        c.bound()
    c.request(ALPHA, 200, 'alpha')
    print('PASS per-request Guardian authority, stop, quarantine, quota, degraded, outage and stale ownership')


def slots(c):
    c.model.change(outage=True)
    c.start()
    c.await_status(lambda: c.model.change()['polls'] >= 2)
    assert not c.row['business_ready']
    c.request(ALPHA, 503)
    def publish(value):
        before = c.model.change(status=value, outage=False)['polls']
        c.await_status(lambda: c.model.change()['polls'] >= before + 2)

    publish({k: v for k, v in c.model.status.items() if k != 'sha256'})
    assert not c.row['business_ready']
    c.request(BETA, 503)
    publish(c.model.status)
    c.bound()
    c.model.change(outage=True)
    c.rotate([NEW], True)
    c.request(NEW, 200, 'alpha')
    c.request(ALPHA, 401)
    c.request(EXTRA, 503)
    status = dict(c.model.status, revision=1, clients=['alpha', 'beta', 'gamma'],
                  content_sha256='4'*64, sha256='5'*64)
    for key in ('global_queued', 'global_inflight', 'publisher_alive', 'sha256', 'clients'):
        publish({k: v for k, v in status.items() if k != key})
        c.request(BETA, 200, 'beta')
        c.request(EXTRA, 503)
    for update in (dict(global_queued=2), dict(global_inflight=True),
                   dict(publisher_alive=False), dict(sha256='f')):
        publish(dict(status, **update))
        c.request(NEW, 200, 'alpha')
        c.request(EXTRA, 503)
    publish(status)
    c.request(EXTRA, 200, 'gamma')
    for ids in (['alpha', 'beta', 'delta'], ['alpha', 'beta'], ['beta', 'alpha', 'gamma']):
        before = c.model.change(status=dict(status, revision=2, clients=ids))['polls']
        c.await_status(lambda: c.model.change()['polls'] >= before + 2)
        c.request(EXTRA, 503)
        if ids[0] == 'alpha':
            c.request(BETA, 200, 'beta')
        else:
            c.request(BETA, 503)
        before = c.model.change(status=status)['polls']
        c.await_status(lambda: c.model.change()['polls'] >= before + 2)
        c.bound()
    c.model.change(outage=True)
    c.rotate([], True)
    c.request(NEW, 401)
    c.request(BETA, 200, 'beta')
    c.request(EXTRA, 200, 'gamma')
    print('PASS initial quota observation, outage, added client, unchanged prefix and slot conflict')


def generations(c):
    c.start()
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    original = c.row.copy()
    c.override = dict(binding=dict(c.row['binding'], gateway_token='8'*64))
    c.request(ALPHA, 503)
    c.override = {}
    c.bound()
    c.launch_model(2, 'light', 'f'*64)
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    c.request(BETA, 200, 'beta', CONTROL)
    c.override = original
    c.request(ALPHA, 503)
    c.override = {}
    c.bound()
    c.model.change(drop_port=True)
    c.request(ALPHA, 503)
    c.launch_model(3, token='7'*64)
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    print('PASS primary to light to primary, process death, changed token, stale generation and listener loss')


def observations(c):
    checks = (('/livez', 'gateway_observation_unavailable'),
              ('/readyz', 'gateway_observation_unavailable'),
              ('protocol', 'gateway_identity_mismatch'),
              ('port', 'gateway_identity_mismatch'),
              ('capacity', 'gateway_capacity_mismatch'),
              ('reserved', 'gateway_capacity_mismatch'),
              ('bootstrap', 'gateway_client_policy_mismatch'),
              ('duplicate', 'gateway_observation_unavailable'))
    c.model.change(fault='/livez')
    c.start()
    for fault, reason in checks:
        c.model.change(fault=fault)
        start = len(c.failures)
        c.await_status(lambda: reason in c.failures[start:])
        assert not c.row['business_ready']
        c.request(ALPHA, 503)
    c.model.change(fault='wait')
    c.await_status(lambda: c.model.change()['waiting'])
    c.override = dict(model_generation=1234)
    c.await_status(lambda: 'gateway_generation_changed' in c.failures)
    assert not c.row['business_ready']
    c.override = {}
    c.model.change(fault=None)
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    print('PASS health, protocol, operations port, capacity, policy, duplicate length and generation change mid-probe')


def identities(c):
    def short_queue(p):
        registry = p['recovery_profiles']
        for role, value in registry['profiles'].items():
            value['max_queued_requests'] = 1
            registry['qualifications'][role]['capacity_sha256'] = ledger.digest(value)
        p['capacity_profile'] = registry['profiles']['primary']
        profile_contract.validate(registry)

    for mutation in ('permission', 'parent', 'ticks', 'digest',
                     lambda p: p.update(unknown=1),
                     lambda p: p['access'].update(service_id=str(uuid.uuid4())),
                     lambda p: p['access']['state_identity'].__setitem__(1, 1),
                     lambda p: p.update(native_ingress_sha256='4'*64),
                     lambda p: p['policy'].update(listen_host='192.168.1.11'),
                     lambda p: p['policy']['clients'][0].update(id='other'),
                     lambda p: p.update(protocol_sha256='d'*64),
                     lambda p: p['recovery_profiles']['profiles']['light'].update(max_len=16),
                     short_queue,
                     lambda p: p['backend_policy']['clients'][0].update(max_inflight=8),
                     lambda p: p['recovery_profiles']['qualifications']['light'].update(capabilities_sha256='d'*64),
                     lambda p: p['recovery_profiles']['qualifications']['light'].update(identity_sha256='f'*64)):
        c.start(corrupt=mutation, reject=True)
    c.start()
    c.bound()
    c.request(BETA, 200, 'beta')
    print('PASS refused private inputs, wrong peer, owner, executable, endpoints, client, profile and receipt')


def ingress_pid(c):
    address = f'\0q4t-ingress-{os.geteuid()}-{c.id}-{c.serial}-access'
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.connect(address)
        cred = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        pid, uid, _ = struct.unpack('3i', cred)
    assert uid == os.geteuid()
    assert Path(f'/proc/{pid}/exe').resolve() == Path(c.plan['native_ingress'])
    assert int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1]) == c.proc.pid
    return pid


def tls(c):
    from tools.serve_recovery import tls_control
    c.start()
    c.bound()
    c.request(ALPHA, 200, 'alpha')
    child = ingress_pid(c)
    original = Path(c.plan['tls']['certificate'])
    original.write_bytes((original.parent/'next.pem').read_bytes())
    result = tls_control.request(c.id, c.serial, 'reload',
                                 binary_sha256=c.plan['native_ingress_sha256'],
                                 parent_pid=c.proc.pid, parent_start=c.header['gateway_start_ticks'])
    assert result['ready'] and result['entrypoint_pid'] == child
    c.request(BETA, 200, 'beta', CONTROL)
    c.rotate([])
    c.request(ALPHA, 401)
    c.request(BETA, 200, 'beta')
    print('PASS verified TLS handshake, in-place certificate reload and independent access revocation')


def cleanup(c):
    c.start()
    c.bound()
    c.rotate([])
    child = ingress_pid(c)
    pid = c.model.proc.pid
    c.stop()
    assert not Path(f'/proc/{child}').exists() and c.model.proc.poll() is None
    c.row.update(gateway_bound_model=0, business_ready=False)
    c.start()
    c.bound()
    c.request(ALPHA, 401)
    c.request(BETA, 200, 'beta')
    child = ingress_pid(c)
    capability = os.pidfd_open(child)
    try:
        assert ingress_pid(c) == child
        signal.pidfd_send_signal(capability, signal.SIGABRT)
    finally:
        os.close(capability)
    c.proc.wait(timeout=6)
    c.stop(expected=-signal.SIGABRT)
    assert not Path(f'/proc/{child}').exists() and c.model.proc.pid == pid
    assert c.model.proc.poll() is None
    print('PASS orderly retirement, gateway replacement, durable revocation and attributed child exit')


def run(binary, ingress, directory, scenarios):
    for scenario in scenarios:
        with tempfile.TemporaryDirectory(dir=directory) as root, ExitStack() as cleanup:
            case = Case(binary, ingress, Path(root), cleanup, scenario.__name__ == 'tls')
            scenario(case)
            COUNTS['groups'] += 1
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    if sys.argv[1:] == ['--backend']:
        backend()
    else:
        run(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]), (basic, faults, slots, generations, observations, identities, tls, cleanup))
