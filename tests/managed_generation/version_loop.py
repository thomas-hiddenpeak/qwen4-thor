"""L2 Thor version fault and checkpoint transfer. Requires gpu_exclusive."""
from copy import deepcopy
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
    raise SystemExit("Assertions required")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from version_contract import Registered, read, sha, policy, store, uid
from owner_contract import control, exchange, kill_owned, role


def init(argv):
    exe, work, path, mode = argv
    os.umask(0o077)
    assert os.geteuid() and Path(work).resolve().is_relative_to(Path.cwd()/".q4t-work")
    approved = read(Path(path))
    packages = [(Path(r['root']['package']), r['root']['manifest_sha256']) for r in approved]
    f = Registered(Path(exe).resolve(), Path(work), packages)
    f.call(f.args(0))
    f.generation = f.call(f.args(0, 0))["generation_sha256"]
    f.seed(dict(format='q4t-version-registration-intent-v1', registration=approved[int(mode in ('transfer', 'handoff'))]))
    f.rotate()
    return f, approved, mode


def business(f, first_role='gateway', second_role='gateway'):
    gateway = read(f.packages[0][0]/'gateway-policy.json')
    assert gateway['listen_host'] == '127.0.0.1'
    case = SimpleNamespace(c=SimpleNamespace(ports=[gateway['listen_port']]))
    identity = f.identity(0)
    status = f.call(['managed-status', *identity])
    guardian = f.exe.parent/'q4t-guardian'
    command = [f.exe, 'service', 'managed-run', *identity, '--model-dir', f.model,
               '--lease', f.lease, '--expected-revision', str(status['revision']),
               '--expected-outer-revision', str(status['outer_revision']),
               '--version-cycle-id', f.cycle]
    with (f.work/'service.log').open('xb') as log:
        proc = subprocess.Popen(command, env={'PATH': '/nonexistent',
                                'Q4T_MANAGED_LEASE_FD': str(f.fd)}, pass_fds=(f.fd,),
                                stdout=log, stderr=log, stdin=subprocess.DEVNULL)
    last = None
    observed = []
    report = dict(chats=[], stages=observed, dependencies=[])

    def wait(test, timeout):
        nonlocal last
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            assert proc.poll() is None, ('owner exit', proc.returncode)
            try:
                row = control.request(f.sid, 'status', timeout=.6)
            except OSError:
                time.sleep(.2)
                continue
            v = row['version_recovery']
            assert v and v['enabled'] and not v['role_launch_authority']
            current = [row['state'], row['model_generation'], row['controller_generation'],
                       row['gateway_generation'], row['business_ready'], v['selected'],
                       v['pending'], v['protected'], v['probe_count'], v['state_available']]
            if last != current:
                print('stage', *current, flush=True)
                last = current
                observed.append(current)
            if row['state'] == 'WAIT_DEPENDENCY':
                health = row.get('controller_health') or {}
                reason = [current[1], health.get('reason'), row.get('model_launch_memory')]
                waits = report['dependencies']
                if not waits or waits[-1] != reason:
                    print('waiting', *reason, flush=True)
                    waits.append(reason)
            assert not (v['pending'] and row['business_ready'])
            assert row['model_generation'] <= 2
            if test(row, v):
                return row
            if v['reason'] or row['recovery_frozen']:
                (f.work/'diagnostic.json').write_text(json.dumps(row))
            time.sleep(.15)
        raise AssertionError(('deadline', last))

    def ready(index):
        row = wait(lambda row, v: row['business_ready'] and v['state_available']
                   and row['model_generation'] == index+1, 142)
        v = row['version_recovery']
        assert v['selected'] == v['launch_payload'] == ('primary', 'fallback')[index]
        assert v['fallback_consumed'] == bool(index) and not v['protected']
        assert row['gateway_bound_model'] == row['model_generation']
        engine = f.packages[index][0]/'engine/q4t'
        assert row['model_binary_sha256'] == sha(engine)
        for name in ('model', 'controller', 'gateway', 'guardian', 'worker'):
            pid = (v if name == 'worker' else row)[name+'_pid']
            assert Path(f'/proc/{pid}/exe').samefile(engine if name == 'model' else guardian)
            assert b'libpython' not in Path(f'/proc/{pid}/maps').read_bytes()
        exchange(case, gateway['clients'][0]['api_key'], 401)
        report['chats'].append(exchange(case, f.new_key, 200, chat=True))
        live = f.call(['managed-status', *identity])
        assert live['business_ready'] and live['version_recovery'] == {
            k: v[k] for k in ('selected', 'pending', 'protected', 'fallback_consumed',
                              'state_available')}
        print('PASS Chat', v['selected'], flush=True)
        return row

    def fail(row, name, index):
        time.sleep(1)
        pid = row[name+'_pid']
        assert pid > 1
        fd = os.pidfd_open(pid)
        try:
            assert role.supervisor.process_identity(pid)['start_ticks'] == row[name+'_start_ticks']
            image = f.packages[index][0]/'engine/q4t' if name == 'model' else guardian
            assert Path(f'/proc/{pid}/exe').samefile(image)
            signal.pidfd_send_signal(fd, signal.SIGSEGV)
        finally:
            os.close(fd)

    try:
        first = ready(0)
        worker = first['version_recovery']
        kill_owned(worker, 'worker', guardian)
        again = wait(lambda r, v: v['state_available'] and v['worker_pid'] != worker['worker_pid'], 19)
        assert again['business_ready'] and again['model_pid'] == first['model_pid']
        assert not again['version_recovery']['fallback_consumed']
        report['observer_replaced'] = True
        fail(again, first_role, 0)
        wait(lambda r, v: v['pending'], 44)
        phase = read(f.state/'client-usage/policy.json')['state']['policy']['phase']
        assert phase == ('sealed' if first_role == 'gateway' else 'active')
        fallback = ready(1)
        assert first['guardian_pid'] == fallback['guardian_pid']
        for name in policy.ROLES:
            assert fallback[name+'_generation'] > first[name+'_generation']
            assert fallback[name+'_pid'] != first[name+'_pid']
        fail(fallback, second_role, 1)
        terminal = wait(lambda r, v: v['protected'], 44)
        assert not terminal['business_ready'] and terminal['state'] == 'QUARANTINED'
        assert terminal['version_recovery']['probe_count'] == 2
        assert not any(read(f.state/'ledger.json')['state']['active'].values())
    finally:
        finish = f.call(['managed-stop', *identity])
        assert finish['stop_durable'] and finish['cleanup_confirmed']
        assert proc.wait(timeout=15) == 0
    value = f.compare('terminal')
    assert value['completed'] and value['terminal_fault'] and len(value['faults']) == 1
    assert value['terminal_fault']['role'] == second_role
    assert value['faults'][0]['role'] == first_role
    f.reject_launch('terminal refuses restart', 'recovery exhausted')
    assert not list(f.state.glob('managed-*'))
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(('127.0.0.1', gateway['listen_port'])) != 0
    usage = read(f.state/'client-usage/policy.json')['state']['policy']
    assert usage['phase'] == ('sealed' if second_role == 'gateway' else 'active')
    assert bool(usage['source']) == (first_role == 'gateway')
    return dict(report, model_starts=2, retired=True, terminal=True, revoked=401,
                stopped=True, sealed=usage['phase'] == 'sealed', roles=[first_role, second_role],
                inherited=bool(usage['source']), generations=value['completed']['generations'])


def seed_faults(f, finish, first_role='model'):
    def proof(name, n):
        return dict(desired='RUNNING', boot_id=value['boot_id'],
                    payload_sha256=value['registry']['payloads'][name]['manifest_sha256'],
                    generations={role: n for role in policy.ROLES},
                    termination_requested=False, **{key: True for key in policy.GUARDS})

    def fault(facts, generation):
        return dict(role=first_role if generation == 1 else 'model',
                    generation=generation, boot_id=facts['boot_id'],
                    payload_sha256=facts['payload_sha256'], kind='native_process_signal',
                    fingerprint='a'*64, signal=11)
    value = read(f.head)['state']['policy']
    facts = proof('primary', 1)
    value = policy.observe(value, fault(facts, 1), facts, uid())
    f.commit(value)
    if finish:
        facts = proof('fallback', 2)
        value = policy.finish(value, facts, value['registry']['payloads']['fallback']['binding_sha256'])
        f.commit(value)
        value = policy.observe(value, fault(facts, 2), facts, uid())
        f.commit(value)
    return value


def transfer(f, approved):
    from tools.serve_recovery import root_transfer, version_registration, version_store
    from tools.serve_recovery import root_checkpoints, profile_manager

    # Prepare a retained v28 outcome and its real successor registration.
    b = f.cycle
    before_b = seed_faults(f, True)
    registration = deepcopy(approved[0])
    a = registration['registry']['cycle_id'] = uid()
    registration['bootstrap_boot_id'] = store.stamp().boot_id
    version_registration.install(f.state, registration, request_id=a, expected_cycle=b)
    before_a = seed_faults(f, False)
    protected = f.protected()
    receipt = f.state/'root-version-transfer.json'
    deferred = f.state/'version-selection/policy.pending'
    pool = f.state/'version-checkpoints'
    result = dict(model_starts=0, cuts=[], rejections=[], transfers=[])

    def command(index, before, rev, target=None):
        return [*f.args(index, before, rev, target), '--version-cycle-id', (a, b)[before],
                '--target-version-cycle-id', (a, b)[index]]

    def cut(command, name, when='before', number=1):
        f.call(command, expected=75, cut=(name, when, number))
        assert protected == f.protected()
        result['cuts'].append([name.replace(a, 'a').replace(b, 'b'), when, number])
        print('PASS interruption', *result['cuts'][-1], flush=True)

    def reject(label, args):
        prior = sha(f.head)
        f.call(args, expected=1)
        assert prior == sha(f.head) and protected == f.protected()
        result['rejections'].append(label)
        print('PASS refusal', label, flush=True)

    def check(command, index, revision, old, target):
        row = f.call(command)
        assert row['revision'] == revision and row['desired'] == 'STOPPED'
        assert not row['model_actions'] and not row['automatic_start']
        prior = sha(f.head)
        assert f.call(command)['replayed'] and sha(f.head) == prior
        records = root_transfer.records(f.binding)
        transaction = root_transfer.validate(read(receipt), f.binding, records)
        content = transaction['transfer']
        assert content['before'] == old and content['checkpoint'] == target
        with version_store.open_bound(f.binding) as writer:
            actual = writer.head['state']['policy']
        assert actual == content['candidate'] == dict(target, revision=old['revision']+1)
        for value in (old, actual):
            marker = root_transfer.marker(f.binding, records[value['registry']['cycle_id']])
            assert root_checkpoints.read(f.state, marker) == value
        version = f.call(['verify-versions', *f.identity(index), '--model-dir', f.model])
        assert version == dict(policy.describe(actual), registrations=2,
                               format='q4t-managed-versions-v1')
        profile = read(f.state/'profile-selection/policy.json')['state']['policy']
        profile_manager.matches(profile, read(f.packages[1-index][0]/'manifest.json'))
        assert protected == f.protected() and not deferred.exists()
        assert f.call(['managed-status', *f.identity(index)])['cleanup_confirmed']
        assert (f.default/'service').resolve(strict=True) == f.packages[index][0]
        result['transfers'].append(dict(revision=revision, pending=version['pending'],
                                        terminal=version['protected'], spent=version['fallback_consumed']))
        print('PASS transfer', revision, flush=True)
        return actual

    forward = command(1, 0, 2)
    reject('missing target pin', forward[:-2])
    reject('unknown target', [*forward[:-1], uid()])
    reject('wrong predecessor', [*forward[:-3], uid(), *forward[-2:]])
    cut(forward, 'root-version-transfer.json')
    reject('different request', command(1, 0, 2))
    cut(forward, a+'.bound')
    cut(forward, a+'.json')
    cut(forward, 'policy.json')
    staged = deferred.read_bytes()
    deferred.write_bytes(b'!' + staged[1:30])
    reject('foreign journal stage', forward)
    deferred.write_bytes(staged)
    cut(forward, b+'.json')
    cut(forward, 'service.json', 'after')
    actual_b = check(forward, 1, 4, before_a, before_b)
    reverse = command(0, 1, 4, f.generation)
    marker = pool/(a+'.json')
    original = marker.rename(f.work/'saved')
    reject('lost checkpoint', reverse)
    original.rename(marker)
    cut(reverse, 'root-version-transfer.json', 'after')
    cut(reverse, 'policy.json')
    cut(reverse, 'service.json')
    actual_a = check(reverse, 0, 6, actual_b, dict(before_a))
    assert actual_a['switch'] == before_a['switch'] and actual_a['completed'] is None
    second = command(1, 0, 6)
    newer = check(second, 1, 8, actual_a, actual_b)
    assert newer['terminal_fault'] == before_b['terminal_fault']
    return result


if __name__ == '__main__':
    f, approved, mode = init(sys.argv[1:])
    assert mode in ('business', 'transfer', 'model')
    if mode == 'model':
        result = business(f, 'model', 'controller')
    elif mode == 'business':
        result = business(f)
    else:
        result = transfer(f, approved)
    (f.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PASS', mode)
