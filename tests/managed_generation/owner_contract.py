"""Manual production-owner contract. Real launches require gpu_exclusive."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preflight_contract import ROOT, publish
from business import exchange, role
from tools.serve_recovery import access_manager, access_store, control, outer_manager
from tools.serve_recovery import outer_policy, outer_store, quota_manager, store
from tools.serve_recovery import usage_policy, usage_store


def read(path):
    return json.loads(path.read_bytes())


def install(root, package, digest):
    root.mkdir(mode=0o700)
    desc, model = publish(root, package, digest)
    sid = desc['service_id']
    with store.Store(root, sid, initialize=True) as writer:
        writer.require_service_contract()
    binding = access_store.binding(root, sid)
    seed = outer_policy.initial(sid, store.stamp())
    outer_store.initialize_bound(binding, seed)
    outer_manager.write_intent(root, dict(format=outer_manager.FORMAT, binding=binding,
                                         initial=seed, phase='complete'))
    outer_store.commit_once(binding, 'configure', dict(enabled=True))
    (root/'guardian.lock').touch(mode=0o600)
    header = read(package/'manifest.json')
    access_manager.initialize(root, desc, header)
    quota_manager.initialize(root, desc, header)
    usage_store.initialize_bound(binding)
    return sid, model


def kill_owned(row, name, image):
    pid = row[name + '_pid']
    assert pid > 1
    fd = os.pidfd_open(pid)
    try:
        assert role.supervisor.process_identity(pid)['start_ticks'] == row[name + '_start_ticks']
        assert Path(f'/proc/{pid}/exe').samefile(image)
        signal.pidfd_send_signal(fd, signal.SIGKILL)
    finally:
        os.close(fd)


def pause_reader(row, guardian):
    """Stop only the next disposable reader parented by our exact controller."""
    controller = row['controller_pid']
    base = Path(f'/proc/{controller}/fdinfo')
    until = time.monotonic() + 34
    while time.monotonic() < until:
        for entry in os.listdir(base):
            try:
                with open(base/entry, 'rb') as handle:
                    line = next((v for v in handle if v.startswith(b'Pid:')), None)
                if not line:
                    continue
                pid = int(line.split()[1])
                if pid <= 1 or pid in (row['model_pid'], row['guardian_pid']):
                    continue
                fd = os.pidfd_open(pid)
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
            try:
                path = Path(f'/proc/{pid}')
                if not (path/'exe').samefile(guardian):
                    continue
                args = (path/'cmdline').read_bytes().split(bytes([0]))
                if args[1:] != [b'--native-observe', b'']:
                    continue
                assert role.supervisor.process_identity(controller)['start_ticks'] == row[
                    'controller_start_ticks']
                assert (path/'stat').read_text().rsplit(')', 1)[1].split()[1] == str(controller)
                signal.pidfd_send_signal(fd, signal.SIGSTOP)
                return
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                continue
            finally:
                os.close(fd)
        time.sleep(.0005)
    raise AssertionError('no owned observation worker')


def run(exe, package, digest, scratch, mode):
    assert scratch.is_relative_to(ROOT / '.q4t-work') and os.geteuid() != 0
    os.umask(0o077)
    scratch.mkdir(mode=0o700)
    root = scratch/'state'
    sid, model = install(root, package, digest)
    header = read(package/'manifest.json')
    lease = Path(header['lock_path'])
    identity = ['--state', root, '--service-id', sid, '--package', package,
                '--manifest-sha256', digest]
    env = {'PATH': '/nonexistent'}
    pin = ['--model-dir', model, '--lease', lease,
           '--expected-revision', '0', '--expected-outer-revision', '1']
    program = [exe, 'service', 'managed-run', *identity]
    guardian = exe.with_name('q4t-guardian')

    def cli(op):
        r = subprocess.run([exe, 'service', op, *identity], capture_output=True,
                           timeout=65, env=env)
        assert r.returncode == 0 and not r.stderr, (op, r.returncode)
        return json.loads(r.stdout)

    before = cli('managed-status')
    assert before['state'] == 'STOPPED' and before['outer_revision'] == 1
    assert before['revision'] == before['charged_total'] == 0
    report = dict(approved=digest, mode=mode, rejects=[], checks=[], chats=[])
    if mode == 'negative':
        other = root/'other.lock'
        other.touch(mode=0o600)
        args = list(pin)
        args[3] = other
        for name, items in [('lease_binding', program + args),
                            ('duplicate', program + args + args[-2:]),
                            ('root', [guardian, '--managed-root', '4', '5', '6']),
                            ('controller', [guardian, '--managed-controller'])]:
            r = subprocess.run(items, capture_output=True, timeout=6, env=env)
            assert r.returncode in (1, 2), name
            report['rejects'].append(name)
        assert cli('managed-status') == before
        return report

    assert mode in ('control', 'business', 'monitor', 'resume', 'cooldown',
                    'stop-writer', 'progress', 'retire-writer')
    waiting = mode in ('cooldown', 'stop-writer')
    resume = waiting or mode == 'resume'
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    assert os.path.samefile(f'/proc/self/fd/{fd}', lease)
    options = dict(pass_fds=(fd,), stdin=subprocess.DEVNULL,
                   env=dict(env, Q4T_MANAGED_LEASE_FD=str(fd)))
    if resume:
        from previous_boot import history
        program[2] = 'managed-resume'

        def reject(label):
            current = cli('managed-status')
            result = subprocess.run(program + pin, **options, capture_output=True, timeout=8)
            assert result.returncode == 1 and cli('managed-status') == current
            assert not list(root.glob('managed-*'))
            report['rejects'].append(label)

        reject('stopped')
        history(root, sid, digest, 'idle' if waiting else 'running')
        prior = cli('managed-status')
        assert prior['desired'] == 'RUNNING' and prior['charged_total'] == 1
        reject('stale_revisions')
        pin[5] = str(prior['revision'])
        pin[7] = str(prior['outer_revision'])
    gw = read(package/'gateway-policy.json')
    assert gw['listen_host'] == '127.0.0.1' and not header['tls']
    case = SimpleNamespace(c=SimpleNamespace(ports=[gw['listen_port']]))
    if mode == 'control':
        for label, index in [('core_revision', 5), ('outer_revision', 7)]:
            wrong = list(pin)
            wrong[index] = '120'
            r = subprocess.run(program + wrong, **options, capture_output=True, timeout=8)
            assert r.returncode == 1 and cli('managed-status') == before
            assert not list(root.glob('managed-*'))
            report['rejects'].append(label)
    engine = package/'engine/q4t'
    available = socket.socket()
    available.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    available.bind(('127.0.0.1', gw['upstream_port']))
    available.listen(1)
    if mode not in ('control', 'retire-writer') and not waiting:
        available.close()
    launch_time = time.monotonic()
    with (scratch/'service.log').open('xb') as log:
        proc = subprocess.Popen(program + pin, **options, stdout=log, stderr=log)

    def state():
        return read(root/'ledger.json')['state']

    def wait(test, timeout):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            assert proc.poll() is None, ('owner exit', proc.returncode)
            try:
                row = control.request(sid, 'status', timeout=.5)
            except OSError:
                time.sleep(.2)
                continue
            assert not row['recovery_frozen'] and row['state'] != 'QUARANTINED'
            vector = [row[name] for name in ('state', 'controller_generation',
                      'gateway_generation', 'model_generation', 'business_ready')]
            if last != vector:
                print('observed', *vector, flush=True)
                last = vector
            assert max(vector[1:4]) <= 3
            if test(row):
                return row
            time.sleep(.25)
        raise AssertionError(('deadline', last))

    def ready(index):
        row = wait(lambda r: r['business_ready'] and r['model_generation'] == index
                   and r['gateway_bound_model'] == index, 305)
        assert row['model_binary_sha256'] == hashlib.sha256(engine.read_bytes()).hexdigest()
        assert row['model_protocol_sha256'] == header['recovery_profiles']['identity']['protocol_sha256']
        assert not row['quota_wait_ms'] and state()['active']['model']['phase'] == 'ready'
        for name in ('guardian', 'controller', 'gateway', 'model'):
            pid = row[name + '_pid']
            assert Path(f'/proc/{pid}/exe').samefile(engine if name == 'model' else guardian)
            assert b'libpython' not in Path(f'/proc/{pid}/maps').read_bytes()
        assert row['outer_owner_pid'] == proc.pid and row['outer_heartbeat_age_ms'] is not None and not row['outer_owner_lost']
        time.sleep(.7)
        live = cli('managed-status')
        assert live['business_ready'] and live['owner_pid'] == proc.pid
        report['checks'].append(dict(generation=index, model_verified=True,
                                     gateway=row['gateway_generation'],
                                     controller=row['controller_generation']))
        return row

    def chat():
        result = exchange(case, gw['clients'][0]['api_key'], 200, chat=True)
        report['chats'].append(result)
        print('Chat', result, flush=True)

    try:
        assert Path(f'/proc/{proc.pid}').is_dir()
        if resume:
            until = launch_time + 12
            while True:
                assert proc.poll() is None
                snapshot = read(root/'outer-recovery/policy.json')['state']['policy']
                # A prepared checkpoint has the new clock before its roles
                # have all retired. Wait for the final outer transaction.
                if (snapshot['clock']['boot_id'] == store.stamp().boot_id and
                        not snapshot['pending'] and
                        snapshot['last']['operation'] == ('request' if waiting else 'retired')):
                    break
                assert time.monotonic() < until
                time.sleep(.1)
            assert snapshot['total'] == 1 and not snapshot['pending']
            assert snapshot['revision'] == prior['outer_revision'] + (1 if waiting else 2)
            assert snapshot['last']['operation'] == ('request' if waiting else 'retired')
            assert not any(state()['active'].values())
            time.sleep(.12 if mode == 'stop-writer' else 1.5)
            assert read(root/'outer-recovery/policy.json')['state']['policy'] == snapshot
            assert cli('managed-status')['state'] == 'WAITING'
            report['checks'].append('original_cooldown_without_recharge')
            if mode == 'stop-writer':
                with (root/'writer.lock').open('rb') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    stopper = subprocess.Popen([exe, 'service', 'managed-stop', *identity],
                                               env=env, stdout=subprocess.PIPE,
                                               stderr=subprocess.PIPE)
                    try:
                        until = time.monotonic() + 4
                        while True:
                            live = cli('managed-status')
                            if live['state'] == 'PROTECTED':
                                break
                            assert time.monotonic() < until
                            time.sleep(.025)
                        assert live['stop_requested'] and not live['cleanup_confirmed']
                        assert not live['business_ready'] and not live['stop_durable']
                        assert state()['desired'] == 'RUNNING' and proc.poll() is None
                        assert stopper.poll() is None and live['owner_pid'] == proc.pid
                        assert read(root/'outer-recovery/policy.json')['state']['policy'] == snapshot
                    finally:
                        fcntl.flock(lock, fcntl.LOCK_UN)
                        out, err = stopper.communicate(timeout=8)
                assert not stopper.returncode and not err
                end = json.loads(out)
                report['checks'].append('protected_until_stop_persisted')
            elif mode == 'cooldown':
                row = wait(lambda r: r['controller_ready'] and r['gateway_pid'], 60)
                assert not state()['active']['model']
            else:
                ready(2)
                chat()
            if mode != 'stop-writer':
                assert time.monotonic() - launch_time >= 30
                report['checks'].append('elapsed_cooldown')
        elif mode == 'control':
            row = wait(lambda r: r['controller_ready'] and r['gateway_pid'], 20)
            time.sleep(1.6)
            assert not state()['active']['model']
            live = cli('managed-status')
            assert live['owner_pid'] == proc.pid and not live['business_ready']
            r = subprocess.run(program + pin, **options, capture_output=True, timeout=8)
            assert r.returncode == 1 and not state()['active']['model']
            report['rejects'].extend(['occupied_backend', 'second_owner'])
            kill_owned(row, 'guardian', guardian)
            time.sleep(2)
            live = cli('managed-status')
            assert not live['business_ready'] and live['owner_pid'] == proc.pid
            report['checks'].append('root_loss_stop_before_retry')
        elif mode == 'retire-writer':
            row = wait(lambda r: r['controller_ready'] and r['gateway_pid'], 20)
            assert not state()['active']['model'] and row['outer_owner_pid'] == proc.pid
            policy = root/'outer-recovery/policy.json'
            with (root/'outer-recovery/writer.lock').open('rb') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                before_loss = policy.read_bytes()
                attempt = read(policy)['state']['policy']['pending']
                assert attempt['owner']['pid'] == row['guardian_pid']
                kill_owned(row, 'guardian', guardian)
                deadline = time.monotonic() + 45
                while True:
                    assert time.monotonic() < deadline and proc.poll() is None
                    live = cli('managed-status')
                    assert live['owner_pid'] == proc.pid and not live['business_ready']
                    if live['state'] == 'PROTECTED':
                        break
                    time.sleep(.15)
                assert not Path(f"/proc/{row['guardian_pid']}").exists()
                assert policy.read_bytes() == before_loss and not state()['active']['model']
                assert cli('managed-status')['state'] == 'PROTECTED'
                report['checks'].append('protected_same_owner_same_ticket')
            available.close()
            next_row = ready(1)
            assert next_row['guardian_pid'] != row['guardian_pid']
            assert next_row['controller_generation'] == next_row['gateway_generation'] == 2
            first, second = read(policy)['state']['policy']['starts']
            assert first['ticket'] == attempt['ticket'] and first['serial'] == 1
            assert second['ticket'] != first['ticket'] and second['serial'] == 2
            delta = second['at'] - first['at']
            assert delta >= 30_000_000_000
            report['cooldown_ns'] = delta
            chat()
        elif mode == 'progress':
            first = ready(1)
            def observed(row):
                health = row.get('controller_health') or {}
                return (row['business_ready'] and row['state'] == 'READY' and
                        health.get('observation') == 'AVAILABLE' and
                        health.get('phase') == 'READY' and health.get('reason') == 'none')
            wait(observed, 8)
            chat()
            # Wait past the freshness window. Cached startup samples cannot
            # keep a disconnected progress reader healthy.
            time.sleep(3.5)
            later = wait(observed, 5)
            for key in ('model_pid', 'controller_pid', 'guardian_pid', 'gateway_pid'):
                assert first[key] == later[key]
            report['checks'].append('fresh_progress_after_chat_same_generation')
        elif mode == 'monitor':
            first = ready(1)
            pause_reader(first, guardian)
            lost = wait(lambda r: r['state'] == 'READY_DEGRADED' and r['business_ready'] and
                        (r.get('controller_health') or {}).get('reason') == 'nvml_unavailable', 7)
            assert lost['model_pid'] == first['model_pid']
            chat()
            restored = wait(lambda r: r['state'] == 'READY' and r['business_ready'] and
                            (r.get('controller_health') or {}).get('observation') == 'AVAILABLE', 40)
            for key in ('model_pid', 'controller_pid', 'guardian_pid', 'gateway_pid'):
                assert first[key] == lost[key] == restored[key]
            report['checks'].append('reader_timeout_and_recovery_same_model')
            chat()
            kill_owned(restored, 'controller', guardian)
            second = ready(2)
            assert second['guardian_pid'] == first['guardian_pid']
            assert second['controller_generation'] == 2
            assert second['model_pid'] != first['model_pid']
            report['checks'].append('controller_replaced_guardian_preserved')
            chat()
        else:
            first = ready(1)
            chat()
            kill_owned(first, 'gateway', guardian)
            next_gateway = wait(lambda r: r['business_ready'] and
                                r['gateway_generation'] == 2, 45)
            assert next_gateway['model_pid'] == first['model_pid']
            assert next_gateway['controller_pid'] == first['controller_pid']
            report['checks'].append('gateway_replaced_model_preserved')
            chat()
            kill_owned(next_gateway, 'guardian', guardian)
            second = ready(2)
            assert second['guardian_pid'] != first['guardian_pid']
            assert second['model_pid'] != first['model_pid']
            chat()
        if mode != 'stop-writer':
            end = cli('managed-stop')
        assert proc.wait(timeout=5) == 0
        assert end['stop_durable'] and end['cleanup_confirmed']
        end = cli('managed-status')
        charged = 2 if mode in ('business', 'resume', 'cooldown', 'retire-writer') else 1
        assert end['state'] == 'STOPPED' and end['charged_total'] == charged
        current = state()
        assert not any(current['active'].values()) and not current['quarantine']
        assert not list(root.glob('managed-*'))
        for name in ('guardian', 'outer-runtime', 'deployment', 'writer'):
            with (root/(name+'.lock')).open('r+b') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report.update(charged=end['charged_total'], stopped=True, locks_released=4,
                      generations=current['generations'])
        if mode != 'control' and not waiting:
            usage = usage_policy.describe(read(root/'client-usage/policy.json')['state']['policy'])
            expected = 1 if mode in ('progress', 'retire-writer') else 2
            assert usage['sealed'] and usage['generation'] == expected
            profile = read(root/'profile-selection/policy.json')['state']['policy']
            assert not profile['pending']
            report.update(usage_sealed=True, selected=profile['selected'])
        if resume:
            pin[5] = str(end['revision'])
            pin[7] = str(end['outer_revision'])
            reject('durable_stop')
        return report
    finally:
        available.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=65)


if __name__ == '__main__':
    def stop(*_):
        raise TimeoutError('manual check interrupted')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(780)
    binary, package, digest, directory, mode = sys.argv[1:]
    target = Path(directory).resolve()
    result = run(Path(binary).resolve(), Path(package).resolve(), digest, target, mode)
    (target/'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS', mode, flush=True)
