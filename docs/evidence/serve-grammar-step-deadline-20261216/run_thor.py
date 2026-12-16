"""One short isolated candidate test of grammar step rejection, cleanup and service continuity."""
from contextlib import ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import time
import uuid

here = Path(__file__).resolve().parent
root = next(p for p in here.parents if (p / '.git').exists())
stage = "serve-grammar-step-deadline-20261216"
evidence = root / 'docs/evidence'
origin = evidence / 'serve-responses-group-20261215'
previous = evidence / 'serve-storage-guard-release-20261216'
actor_dir = evidence / 'serve-reader-provider-release-20261215'
sys.path[:0] = [str(root), str(here), str(actor_dir)]
from capacity_actor import run as business
import step
from tools.evalscope import gpu_exclusive
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_ops import contracts
from tools.serve_realtime.ingress_fixture import NativeIngress, certificate
from tools.serve_recovery import journal, quota_control, usage_control, profile_contract
from tools.serve_recovery.child import verify_lease
from tools.serve_service import package

host = Path('/home/rm01/models/dev/qwen4-thor')
state = host / 'build/service-native-state'
limits = dict(model_starts=1, transient_stops=1,
              public_calls=6, generation_submissions=3, seconds=480)


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open('x') as writer:
        json.dump(value, writer, indent=2)
        writer.write('\n')


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def protected():
    paths = [p for p in state.rglob('*') if p.is_file() and
             (p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery'))
              or p == state / 'ledger.json')]
    assert len(paths) == 13
    paths += [state / k / 'policy.json' for k in
              ('service-publication', 'version-selection', 'profile-selection')]
    paths += [host / 'build' / f for f in
              ('q4t', 'q4t.release.json', 'service.release.json', 'service/manifest.json')]
    return {str(p.relative_to(host)): sha(p) for p in paths}


def ports(release=None):
    with ExitStack() as held:
        addresses = release or [0] * 3
        sockets = [held.enter_context(socket.socket()) for _ in addresses]
        for s, number in zip(sockets, addresses, strict=True):
            if release:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('127.0.0.1', number))
        return tuple(s.getsockname()[1] for s in sockets)


def get(port, url, certificate=None, key=None):
    if certificate:
        context = ssl.create_default_context(cafile=certificate)
        connection = http.client.HTTPSConnection('127.0.0.1', port, timeout=15, context=context)
    else:
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        connection.request('GET', url, headers={'Authorization': 'Bearer ' + key} if key else {})
        response = connection.getresponse()
        return response.status, response.read(3*1024*1024 + 1)
    finally:
        connection.close()


def checked_inputs():
    issue = read(previous / 'issued.json')
    pub = issue['publication']
    assert pub['publication_revision'] == 792 and pub['desired'] == 'STOPPED'
    verify_registration(host / 'build', pub, stopped_handoff=True)
    ledger = read(state / 'ledger.json')['state']
    assert ledger['desired'] == 'STOPPED' and not any(ledger['active'].values())
    role = read(previous / 'registration/packages.json')['primary']
    bundle = Path(role['package'])
    assert sha(bundle / 'manifest.json') == role['manifest_sha256']
    assert role['manifest_sha256'] == pub['primary']
    n = read(here / 'native.json')
    assert n['prior'] == role['binary'] == pub['engine']
    assert sha(here / 'q4t') == n['engine']
    inputs = here/'identity/generated/q4t/server/chat_protocol_sources.json'
    assert sha(inputs) == n['source_manifest']
    assert all(sha(root/k)==h for k,h in read(inputs).items())
    assert n['server'] == sha(here/'libq4t_server.a')
    assert sha(root/'tools/serve_responses/program_client.py')==role['client_files']['tools/serve_responses/program_client.py']
    assert Path(read(root/'build/stored-tool-wire/sdk-plan.json')['sdks']['python-2.8.1']).exists()
    assert sha(bundle / 'profile-light.json') == role['profile_sha256']['light']
    assert sha(bundle / 'engine/manifest.json') == role['engine_manifest_sha256']
    assert sha(bundle / 'engine/q4t') == role['binary']
    assert sha(bundle / 'bin/q4t-ingress') == role['ingress_sha256']
    for name, digest in role['client_files'].items():
        assert sha(bundle / 'engine/clients' / name) == digest
    return dict(role, binary=n['engine'], protocol=n['protocol']), bundle


def run(out, fd):
    started = time.monotonic()
    role, bundle = checked_inputs()
    fixed = protected()
    core = bundle / 'engine'
    exe = here / 'q4t'
    profile = read(bundle / 'manifest.json')['recovery_profiles']['profiles']['light']
    meta = read(core / 'manifest.json')
    meta['settings']['profile'] = profile
    work = out / 'runtime'
    work.mkdir(mode=0o700)
    save(out / 'plan.json', dict(limits=limits, protected=fixed, target=role['manifest_sha256'],
        binary=role['binary'], protocol=role['protocol'], previous=sha(previous / 'issued.json'),
        origin=sha(origin / 'capacity.wire.tar.gz'),
        driver=sha(here / 'run_thor.py'), actor=sha(here / 'step.py'),
        ops={name: sha(Path(module.__file__)) for name, module in
             [('diagnose', step.diagnose), ('privacy', step.privacy)]}))
    port, op, front = ports()
    tls = certificate(out / 'tls')
    token = secrets.token_hex(32)
    keys = {name: secrets.token_hex(32) for name in ('alpha', 'beta')}
    clients = [dict(c, requests_per_minute=60, tokens_per_minute=32000)
               for c in read(core/'client-policy.json')['clients'] if c['id'] in keys]
    assert len(clients) == 2
    policy = out / 'client-policy.json'
    proc = gateway = channel = None
    result = dict(status='INCOMPLETE', model_starts=0)
    try:
        save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients))
        args = package.command(core, meta, state_directory=work)
        assert args[0] == str(core/'q4t') and args.count('--no-mtp') == 1
        args[0]=str(exe)
        workers=meta['live_workers']['files']
        assert {k:sha(here/k) for k in package.LIVE_WORKERS}==workers
        assert args.count('--live-worker-sha256')==1
        args[args.index('--live-worker-sha256')+1]=','.join(workers[k] for k in package.LIVE_WORKERS)
        for flag, value in {'--port': port, '--operations-port': op,
                            '--client-policy-file': policy, '--object-store-dir': out/'objects'}.items():
            assert args.count(flag) == 1
            args[args.index(flag) + 1] = str(value)
        identity = str(uuid.uuid4())
        env = dict(os.environ, Q4T_SERVICE_ID=identity, Q4T_POLICY_PARENT_PID=str(os.getpid()),
                   Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),
                   Q4T_MODEL_GENERATION='1')
        channel = usage_control.Channel(quota_control.address(identity, 1))
        with (out / 'model.log').open('xb') as log:
            proc = subprocess.Popen(args, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=log, env=env, pass_fds=(fd,))
        result.update(pid=proc.pid, model_starts=1)
        end = started + 210
        while time.monotonic() < end:
            assert proc.poll() is None
            try:
                if get(op, '/readyz')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(.2)
        else:
            raise TimeoutError('model readiness')
        assert sha(Path('/proc', str(proc.pid), 'exe')) == role['binary']
        status, raw = get(op, '/v1/config')
        config = json.loads(raw)
        assert status == 200 and config['protocol_source_sha256'] == role['protocol']
        assert config['runtime']['mtp_enabled'] is False
        profile_contract.configuration(profile, contracts.configuration(config, version=5))
        channel.request('usage_restore')
        for _ in range(300):
            if channel.step(proc.pid, journal.process_start(proc.pid))['applied']:
                break
            time.sleep(.02)
        else:
            raise TimeoutError('usage restore')
        gateway = NativeIngress(out/'ingress', bundle/'bin/q4t-ingress', front, port, op, token,
                                keys, tls, lambda: proc.poll() is None)
        cert = tls['certificate']
        status, raw = get(front, '/v1/capabilities', cert, keys['alpha'])
        assert status == 200 and json.loads(raw)['protocol_source_sha256'] == role['protocol']
        assert sha(Path('/proc', str(gateway.process.pid), 'exe')) == role['ingress_sha256']
        failed = step.exercise(origin, get, save, proc, exe, op, front, cert, keys['alpha'], out)
        save(out/'failed-then-drained.json', failed)
        recovered = business(front, cert, keys, config['model'], 'light', out, role='primary',
                             distribution=root)
        save(out/'sdk.json', recovered)
        assert recovered['model_requests'] == 2 and recovered['requests'] == 4
        report = step.postcheck(failed, get, proc, op, out)
        log = step.privacy.read_log(out/'model.log')
        timing, = [r for r in log['events'] if r['kind']=='grammar-step']
        end, = [r for r in log['events'] if r.get('event')=='end' and r.get('reason')==step.TARGET]
        save(out/'timing.json',dict(timing=timing,end=end))
        assert timing['id_hash'] == end['id_hash']
        assert timing['step']>0 and timing['elapsed_us']>=2_000_000
        assert timing['phase'] in step.privacy.STEP_PHASES
        assert 0<=timing['max_poll_gap_us']<=timing['elapsed_us']
        assert not config['runtime']['mtp_enabled']
        save(out/'report.json', report)
        result.update(status='PASS', profile='light', role='source-light', model_requests=3,
                      public_calls=6, model_restarts=0, fault_injections=1)
    finally:
        try:
            if channel:
                channel.close()
        finally:
            try:
                if gateway:
                    gateway.close()
            finally:
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(35)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(8)
                for path in (policy, Path(tls['key']), out/'ingress/ingress.json'):
                    path.unlink(missing_ok=True)
                assert ports((port, op, front)) == (port, op, front)
                result.update(exit=proc.returncode if proc else None, ports_released=True,
                              protected_unchanged=protected() == fixed, seconds=time.monotonic()-started)
                save(out/'result.json', result)
    assert result['exit'] == 0 and result['protected_unchanged']
    assert result['seconds'] < limits['seconds']
    checked_inputs()


if __name__ == '__main__':
    os.umask(0o077)
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_lease(lease, gpu_exclusive.common_lock())
    output = Path(sys.argv[1]).resolve(strict=True)
    assert output.is_relative_to(root / '.q4t-work' / stage)
    assert output.name == 'http' and not list(output.iterdir())
    import signal
    def deadline(*args):
        raise TimeoutError('bounded fault-injection window')
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(limits['seconds'])
    try:
        run(output, lease)
    finally:
        signal.alarm(0)
