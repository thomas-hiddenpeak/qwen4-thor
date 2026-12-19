"""Private rev794 engine and two successive TLS gateways in one GPU lease."""
from contextlib import ExitStack, closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
import uuid

import openai

ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))
from tools.evalscope.gpu_exclusive import common_lock
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery import journal, quota_control, usage_control
from tools.serve_recovery.child import verify_lease
from tools.serve_service import package


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n')


def available_ports():
    with ExitStack() as pool:
        ports = [pool.enter_context(socket.socket()) for _ in range(3)]
        for sock in ports:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in ports]


def stop_model(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=35)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=8)


def main(host, out, sdk):
    assert __debug__ and os.environ.get('PYTHONOPTIMIZE') is None
    assert openai.__version__ == '3.55.1'
    stage = Path(__file__).resolve().parent
    assert stage.parent == ROOT / '.q4t-work'
    sys.path.insert(0, str(stage))
    sys.path.insert(0, str(stage / 'client/tools/serve_responses'))
    import stream_client as reader
    assert digest(Path(reader.__file__)) == digest(ROOT / 'tools/serve_responses/stream_client.py')
    pins = load(ROOT / 'docs/evidence/serve-structured-phase-20261219/readback.json')
    assert len(pins['files']) == 8
    for path, sha in pins['files'].items():
        assert digest(stage / 'client' / path) == sha == digest(ROOT / path)
    sdks = load(sdk)
    for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
        assert Path(sdks['python-' + v]).is_file()
    implementation = ROOT / 'tools/examples/response_project_receipt.py'
    program = digest(implementation)
    build = host / 'build'
    bundle = (build / 'service').resolve(strict=True)
    core = bundle / 'engine'
    entry = bundle / 'bin/q4t-ingress'
    pub = load(ROOT / 'docs/evidence/serve-combined-delivery-20261217/issued.json')['publication']
    verify_registration(build, pub, stopped_handoff=True)
    assert pub['desired'] == 'STOPPED' and pub['primary'] == digest(bundle / 'manifest.json')
    assert pub['engine'] == digest(core / 'q4t') == digest(build / 'q4t')
    actual = load(bundle / 'manifest.json')
    assert digest(entry) == actual['files']['bin/q4t-ingress']
    manifest = load(core / 'manifest.json')
    manifest['settings']['profile'] = actual['recovery_profiles']['profiles']['primary']
    assert {k: digest(core / k) for k in package.LIVE_WORKERS} == manifest['live_workers']['files']
    state = build / 'service-native-state'

    def protected():
        db = load(state / 'ledger.json')['state']
        assert db['desired'] == 'STOPPED' and not any(db['active'].values())
        return {str(p.relative_to(state)): digest(p) for p in state.rglob('*') if p.is_file() and
                (p == state / 'ledger.json' or p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery')))}

    before = protected()
    assert len(before) == pub['protected_files']
    isolated = out / 'state'
    cmd = package.command(core, manifest, state_directory=isolated)
    assert cmd[0] == str(core / 'q4t')
    policy = out / 'clients.json'
    keys = {k: secrets.token_hex(32) for k in ('alpha', 'beta')}
    token = secrets.token_hex(32)
    clients = [dict(c, max_body_bytes=8 * 1024**2, requests_per_minute=60, tokens_per_minute=32000)
               for c in load(core / 'client-policy.json')['clients'] if c['id'] in keys]
    assert len(clients) == 2
    if out.name == 'preflight':
        print('rev', pub['publication_revision'], 'protected', len(before), 'clients', len(clients))
        return
    assert out.parent == stage
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(fd, common_lock())
    out.mkdir(mode=0o700)
    isolated.mkdir(mode=0o700)
    port, ops, front = available_ports()
    for flag, value in {'--port': port, '--operations-port': ops, '--client-policy-file': policy,
                        '--object-store-dir': out / 'objects'}.items():
        assert cmd.count(flag) == 1
        cmd[cmd.index(flag) + 1] = str(value)
    identity = str(uuid.uuid4())
    env = dict(os.environ, Q4T_SERVICE_ID=identity, Q4T_MODEL_GENERATION='1',
               Q4T_POLICY_PARENT_PID=str(os.getpid()),
               Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())))
    record = dict(revision=pub['publication_revision'], engine=pub['engine'], manifest=pub['primary'],
                  ingress=digest(entry), reader=digest(Path(reader.__file__)), sdk=openai.__version__,
                  gateways=[], program=program, actions=[], observations=[], status='INCOMPLETE')

    def get(path):
        with closing(HTTPConnection('127.0.0.1', ops, timeout=3)) as conn:
            conn.request('GET', path)
            reply = conn.getresponse()
            return reply.status, reply.read(3 << 20)

    def timeout(*args):
        raise TimeoutError('Beta L2 deadline')

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(360)
    proc = None
    try:
        with ExitStack() as pool:
            pool.callback(policy.unlink, missing_ok=True)
            save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients))
            pool.callback((out / 'tls/key.pem').unlink, missing_ok=True)
            tls = certificate(out / 'tls')
            channel = usage_control.Channel(quota_control.address(identity, 1))
            pool.callback(channel.close)
            log = pool.enter_context((out / 'model.log').open('xb'))
            proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=log, pass_fds=(fd,))
            pool.callback(stop_model, proc)
            record.update(starts=1, pid=proc.pid)
            deadline = time.monotonic() + 245
            while time.monotonic() < deadline:
                assert proc.poll() is None, 'Private engine exited before readiness'
                try:
                    if get('/readyz')[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(.25)
            else:
                raise TimeoutError('Private readiness')
            assert digest(Path('/proc', str(proc.pid), 'exe')) == pub['engine']
            status, raw = get('/v1/config')
            assert status == 200
            model = json.loads(raw)['model']
            channel.request('usage_restore')
            for _ in range(400):
                if channel.step(proc.pid, journal.process_start(proc.pid))['applied']:
                    break
                time.sleep(.02)
            else:
                raise TimeoutError('Private quota restore')

            gateways = pool.enter_context(ExitStack())

            def bind():
                gateways.close()
                directory = out / ('gateway-' + str(len(record['gateways'])))
                gateways.callback((directory / 'ingress.json').unlink, missing_ok=True)
                gateway = NativeIngress(directory, entry, front, port, ops, token, keys, tls,
                                        lambda: proc.poll() is None, body_bytes=8 * 1024**2,
                                        http_policy={'request_timeout_seconds': 60})
                gateways.callback(gateway.close)
                record['gateways'].append(gateway.process.pid)
                assert get('/readyz')[0] == 200 and proc.poll() is None

            bind()
            from exercise import project
            project(record, keys, model, front, get, bind, tls, sdks, out)
            assert program == digest(implementation)
            assert get('/readyz')[0] == 200 and proc.poll() is None
            record['status'] = 'OBSERVED'
    finally:
        signal.alarm(0)
        record.update(exit=proc.returncode if proc is not None else None, protected=len(before),
                      unchanged=protected() == before)
        save(out / 'results.json', record)
        for number in (port, ops, front):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('127.0.0.1', number))
        record['ports_free'] = True
        verify_lease(fd, common_lock())
        verify_registration(build, pub, stopped_handoff=True)
        save(out / 'results.json', record)
    assert record['unchanged'] and record['exit'] == 0


if __name__ == '__main__':
    os.umask(0o077)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
