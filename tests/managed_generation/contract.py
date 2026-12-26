"""Test the direct child, exact request, uncertain writes and admission."""
import contextlib
import http.server
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

if not __debug__:
    raise SystemExit('Assertions required before starting this fixture')

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tests/native_service_host'))
import gateway_role_contract as role
from tools.serve_recovery import binding, core_http, ledger, quota_store
from tools.serve_recovery import usage_policy, usage_store

COUNTS = dict(cases=0, posts=0, rejected=0, refused=0, completed=0,
              interrupted=0, duplicates=0)


def expected():
    with patch.object(core_http, 'request', return_value={'http_status': 503}) as mock:
        try:
            core_http.self_check(1234, None)
        except (ValueError, RuntimeError):
            pass
        assert mock.call_args.args == (1234, 'POST', '/v1/chat/completions')
        return ledger.canonical(mock.call_args.kwargs['body'])


def reply(fault):
    msg = dict(role='assistant', content='{"ok":true}')
    row = dict(message=msg, finish_reason='stop')
    result = dict(id='chatcmpl-test', choices=[row],
                  usage=dict(prompt_tokens=47, completion_tokens=4, total_tokens=51))
    changes = dict(refusal=dict(content=None, refusal='Unable to answer.'),
                   empty=dict(content=None, refusal=' \n\t'),
                   unicode_blank=dict(content=None, refusal='\u3000\u00a0\u2005'),
                   markers=dict(content=None, refusal='<q4t_refusal>text'),
                   mixed=dict(refusal='No'), tools=dict(tool_calls=[dict(id='call_test')]),
                   false=dict(content='{"ok":false}'), type=dict(content='{"ok":1}'),
                   duplicate_content=dict(content='{"ok":false,"ok":true}'))
    msg.update(changes.get(fault, {}))
    if fault == 'length':
        row.update(finish_reason='length')
    if fault == 'multiple':
        result['choices'].append(row)
    if fault == 'bad-usage':
        result['usage']['total_tokens'] = 52
    return ledger.canonical(result)


class Handler(role.Handler):
    def do_POST(self):
        assert not self.server.control and self.path == role.CHAT
        data = self.server.data
        raw = self.rfile.read(int(self.headers['Content-Length']))
        assert raw == expected()
        assert self.headers['X-Q4T-Client-Id'] == data['client']
        assert self.headers['X-Q4T-Gateway-Token'] == data['token']
        assert self.headers['Connection'] == 'close'
        with (self.server.directory / 'posts').open('ab') as out:
            out.write(b'1')
        self.close_connection = True
        fault = data['fault']
        if fault == 'drop':
            return
        if fault == 'pause':
            time.sleep(2)
            return
        body = reply(fault)
        self.send_response(int(fault) if fault in ('500', '503') else 200)
        self.send_header('Content-Type', 'text/html' if fault == 'media' else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        if fault == 'framing':
            self.send_header('content-length', str(len(body)))
        self.end_headers()
        if fault == 'truncated':
            body = body[:-2]
        if fault == 'trailing':
            body += b'!'
        self.wfile.write(body[:5])
        time.sleep(.015)
        self.wfile.write(body[5:])


def backend(directory):
    data = json.loads((directory / 'backend.json').read_bytes())
    for control, port in enumerate(data['ports']):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
        server.directory = directory
        server.control, server.data = bool(control), data
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
    name = f"\0q4t-client-policy-{os.geteuid()}-{data['service']}-{data['generation']}"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.bind(name)
    listener.listen()
    (directory / 'up').touch()
    while True:
        with listener.accept()[0] as peer:
            try:
                peer.settimeout(2)
                raw = peer.recv(4096)
                if not raw:
                    continue
                request = json.loads(raw)
                if request['op'] == 'status':
                    if (directory / 'unavailable').exists():
                        continue
                    value = dict(status=data['status'])
                else:
                    assert request['op'] == 'usage_restore'
                    body = peer.recv(65536)
                    assert len(body) == request['bytes'] and role.sha(body) == request['sha256']
                    # Lose a successful reply. Only identical retries are safe.
                    receipt = directory / 'receipt'
                    if receipt.exists():
                        assert receipt.read_bytes() == body
                    else:
                        receipt.write_bytes(body)
                        if data['fault'] == 'retry':
                            continue
                    value = dict(usage=dict(frozen=False, recovered=True,
                                            snapshot=None, receipt_sha256=role.sha(body)))
                peer.send(ledger.canonical(dict(ok=True, error='', **value)))
            except OSError:
                pass


def until(probe, seconds=5, interval=.015):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = probe()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError('generation contract deadline')


class Session:
    def __init__(self, binary, binaries, directory, cleanup, fault, gpu=None):
        self.c = c = role.Case(binaries / 'q4t-guardian', binaries / 'q4t-ingress',
                               directory, cleanup, synthetic_root=False)
        self.file = c.run / 'posts'
        self.fault = fault
        self.generation = 2 if fault == 'exact' else 1
        self.token = secrets.token_hex(32)
        self.gpu = gpu is not None
        plan = c.plan
        engine = binaries / 'q4t' if self.gpu else Path(sys.executable).resolve()
        plan['binary_sha256'] = role.sha(engine.read_bytes())
        if self.gpu:
            plan['protocol_sha256'] = gpu['protocol']
        registry = plan['recovery_profiles']
        registry['identity'].update(binary_sha256=plan['binary_sha256'],
                                    protocol_sha256=plan['protocol_sha256'])
        for proof in registry['qualifications'].values():
            proof.update(identity_sha256=ledger.digest(registry['identity']))
        base = plan['backend_policy']
        if fault in ('next', 'ineligible'):
            base['clients'][0]['tokens_per_minute'] = 575
        if fault == 'ineligible':
            base['clients'][1]['max_prompt_tokens'] = 511
        role.gateway_config.validate(plan)
        quota_store.initialize_bound(c.access, base)
        usage_store.initialize_bound(c.access)
        policy = binding.policy_bytes(base, self.token)
        (c.run / 'client.json').write_bytes(policy)
        (c.run / 'client.json').chmod(0o600)
        c.file.write_bytes(ledger.canonical(plan) + b'\n')
        c.file.chmod(0o600)
        info = dict(engine=str(engine), file=str(c.file), digest=role.sha(c.file.read_bytes()),
                    service=c.id, raw=policy.decode(), generation=self.generation, real=self.gpu)
        inherited = []
        if self.gpu:
            info.update(gpu)
            inherited.append(gpu['lease_fd'])
        else:
            info['fixture'] = str(HERE)
            self.fixture(policy)
        self.channel, end = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        cleanup.callback(self.channel.close)
        self.channel.settimeout(40)
        with end, (c.run / 'test.log').open('wb') as out:
            self.proc = subprocess.Popen([binary, str(end.fileno())],
                pass_fds=(*inherited, end.fileno()), cwd=directory,
                stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                env={'PATH': '/nonexistent', 'LANG': 'C.UTF-8'})
        cleanup.callback(self.stop)
        who = self.call(**info)
        self.owner = role.supervisor.process_identity(who['pid'])
        assert who['start_ticks'] == self.owner['start_ticks']
        if not self.gpu:
            until((c.run / 'up').exists)

    def fixture(self, policy):
        c, fault = self.c, self.fault
        approved = role.cp.binding(policy)
        observed = c.config
        observed['listeners']['public']['port'] = c.ports[1]
        observed['listeners']['operations']['port'] = c.ports[2]
        observed['runtime'].update(mtp_enabled=True, mtp_k=3, media_enabled=False)
        observed['client_policy'].update(approved)
        observed['cuda_async_pool'] = dict(requested_mib=0, effective_limit_bytes=0)
        status = dict(profile='q4t-native-client-policy-v1', configured=True,
                      mutable=True, publisher_alive=True, revision=0,
                      sha256=approved['sha256'], content_sha256=approved['content_sha256'],
                      global_inflight=8, global_queued=3, credential_values_redacted=True,
                      clients=['alpha', 'beta'])
        client = None if fault == 'ineligible' else core_http.self_check_client(json.loads(policy))
        row = dict(service=c.id, ports=c.ports[1:], client=client, token=self.token, fault=fault,
                   generation=self.generation, observed=observed, status=status)
        (c.run / 'backend.json').write_bytes(ledger.canonical(row))
        if fault == 'exact':
            owner = role.supervisor.process_identity(os.getpid())
            usage_store.execute(c.access, dict(op='begin', sequence=1, generation=1, owner=owner))
            clients = [dict(id=key, window_started=False, window_ns='0',
                            **dict.fromkeys(usage_policy.COUNTS, '0')) for key in status['clients']]
            snapshot = dict(version=1, captured_ns=str(time.monotonic_ns()),
                            policy_revision='0', policy_sha256=status['content_sha256'],
                            clients=clients)
            usage_store.execute(c.access, dict(op='seal', sequence=2, generation=1,
                                               owner=owner, snapshot=snapshot))

    def call(self, **message):
        self.channel.send(ledger.canonical(message))
        data = self.channel.recv(65536)
        assert data, ('controller exit', self.proc.poll())
        return json.loads(data)

    def step(self, **kwargs):
        state = self.call(op='step', **kwargs)
        assert not state['dead']
        assert ('proof' in state) == state['ready']
        return state

    def begin(self, fault='', delay=.0):
        row = self.call(op='begin', fault=fault, delay_ns=int(1e9 * delay))
        assert not row['dead']
        return row['ok']

    def verify(self, state):
        c = self.c
        proof = state['proof']
        assert proof['model_owner'] == self.owner
        assert proof['model_generation'] == self.generation
        value = role.test_gateway.snapshot(c.plan, self.generation, self.token)['binding']
        value.update(capacity_sha256=ledger.digest(c.plan['capacity_profile']))
        assert proof['binding'] == value
        if self.fault == 'exact':
            payload = (c.run / 'receipt').read_bytes()
            assert payload != b'null' and proof['receipt_sha256'] == role.sha(payload)
            assert not state['gate']
        else:
            assert not proof['receipt_sha256'] and state['gate']

    def detach(self):
        until(lambda: self.call(op='detach'))
        assert not self.begin()
        assert not self.step()['ready']

    def stop(self):
        if self.proc.poll() is None:
            try:
                assert self.call(op='stop')
            finally:
                self.channel.close()
        assert self.proc.wait(timeout=6) == 0

    def check(self):
        fault, c = self.fault, self.c
        if fault in ('protocol', 'bootstrap', 'reserved', 'ineligible'):
            assert not self.begin() and not self.file.exists()
            COUNTS['rejected'] += 1
            return
        if fault == 'valid':
            for key in ('owner', 'raw', 'capacity'):
                assert not self.begin(key) and not self.file.exists()
                COUNTS['rejected'] += 1
        if fault == 'outage':
            (c.run / 'unavailable').touch()
        assert self.begin(delay=60 if fault == 'exact' else .4 if fault == 'wait-gate' else 0)
        assert not self.begin()
        COUNTS['duplicates'] += 1

        def tick():
            state = self.step()
            return state if state['failed'] or state['checked'] else None

        if fault == 'pause':
            until(lambda: self.step() and self.file.exists())
            assert not self.step()['checked']
            COUNTS['interrupted'] += 1
        else:
            result = until(tick)
            if fault not in SUCCESS:
                assert result['failed'] and not result['checked']
                assert all(self.step()['failed'] for _ in range(3))
                COUNTS['rejected'] += 1
            else:
                assert result['refusal'] == (fault == 'refusal')
                assert result['prompt'] == 47 and result['completion'] == 4
                if fault == 'outage':
                    for _ in range(10):
                        assert not self.step()['ready']
                        time.sleep(.025)
                    (c.run / 'unavailable').unlink()
                if fault == 'wait-gate':
                    assert not self.step()['ready']

                def ready():
                    value = self.step()
                    return value if value['ready'] else None

                self.verify(until(ready))
                COUNTS['completed'] += 1
                COUNTS['refused'] += int(result['refusal'])
        self.detach()
        assert self.file.read_bytes() == b'1'
        COUNTS['posts'] += 1


def run(binary, binaries, directory, scenarios):
    for fault in scenarios:
        with tempfile.TemporaryDirectory(dir=directory) as tmp, contextlib.ExitStack() as cleanup:
            case = Session(binary, binaries, Path(tmp), cleanup, fault)
            case.check()
        COUNTS['cases'] += 1
        print('PASS', fault)
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))


SUCCESS = ('valid', 'next', 'refusal', 'outage', 'retry', 'exact', 'wait-gate')
SCENARIOS = SUCCESS + ('protocol', 'bootstrap', 'reserved', 'ineligible', 'drop', 'pause',
                       'empty', 'unicode_blank', 'markers', 'mixed', 'tools', 'length', 'multiple', 'bad-usage',
                       'false', 'type', 'duplicate_content', '500', '503', 'media', 'framing',
                       'truncated', 'trailing')

if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1] == '--backend':
        backend(Path(sys.argv[2]))
    else:
        run(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:4]), sys.argv[4:] or SCENARIOS)
