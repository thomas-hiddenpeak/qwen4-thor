"""Manual private Guardian integration. Only the explicit GPU form uses q4t."""
import contextlib
import copy
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import time
import uuid
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required before starting this fixture')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract import ROOT, binding, ledger, quota_store, role, until, usage_policy, usage_store
from business import exchange
from tools.serve_recovery import control, store


HISTORY = {'unknown-history': 2, 'full-history': 16}


def setup(c, engine, header, mode):
    plan = c.plan
    image = engine.read_bytes()
    plan['binary_sha256'] = role.sha(image)
    if header:
        protocol = re.search(r'kProtocol\[\] = "([0-9a-f]{64})"', header.read_text())[1]
        assert protocol.encode() in image
        plan['protocol_sha256'] = protocol
    registry = plan['recovery_profiles']
    registry['identity'].update(binary_sha256=plan['binary_sha256'],
                                protocol_sha256=plan['protocol_sha256'])
    for proof in registry['qualifications'].values():
        proof.update(identity_sha256=ledger.digest(registry['identity']))
    role.gateway_config.validate(plan)
    quota_store.initialize_bound(c.access, plan['backend_policy'])
    usage_store.initialize_bound(c.access)
    with store.Store(c.root, c.id, initialize=True) as writer:
        writer.require_service_contract()
        if mode in HISTORY:
            # Acknowledgement lifts quarantine but does not clear failures.
            prior = copy.deepcopy(writer.state)
            prior['generations']['model'] = HISTORY[mode]
            prior['failures'] = [dict(generation=i, fingerprint=ledger.digest([i]),
                                      unknown=mode == 'unknown-history', at=0)
                                 for i in range(1, HISTORY[mode] + 1)]
            prior['quarantine'] = ('unknown_exit_repeated' if mode == 'unknown-history'
                                   else 'failure_history_full')
            request = dict(id=str(uuid.uuid4()), expected_revision=prior['revision'],
                           operation='acknowledge', args=dict(reason=prior['quarantine']))
            resumed, _ = ledger.transition(prior, request, writer.clock())
            writer.commit(resumed)
    for i in ((HISTORY[mode] + 1,) if mode in HISTORY else (1, 2)):
        policy = binding.policy_bytes(plan['backend_policy'], secrets.token_hex(32))
        (c.run / f'client-{i}.json').write_bytes(policy)
        if not header:
            observed = copy.deepcopy(c.config)
            observed['listeners']['public']['port'] = c.ports[1]
            observed['listeners']['operations']['port'] = c.ports[2]
            observed['runtime'].update(mtp_enabled=True, mtp_k=3, media_enabled=False)
            observed['client_policy'].update(role.cp.binding(policy))
            observed['cuda_async_pool'] = dict(requested_mib=0, effective_limit_bytes=0)
            (c.run / f'config-{i}').write_bytes(ledger.canonical(observed))
    c.file.write_bytes(ledger.canonical(plan) + b'\n')
    return role.sha(c.file.read_bytes())


def state(c):
    return json.loads((c.root / 'ledger.json').read_bytes())['state']


def lock(path):
    handle = path.open('a+b')
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=30)


RACES = ('stop-tick', 'stop-close', 'stop-drain')
HEALTH = ('observe', 'ple', 'cuda', 'probe-stop')
BUDGETS = ('repeat-ple', 'probe-required', 'fault-stop', 'reply-stop', *HISTORY)


def launch(c, engine, header, model, mode, cleanup, *, device=False):
    digest = setup(c, engine, header, mode)
    with contextlib.ExitStack() as stack:
        instance = stack.enter_context(lock(c.root / 'guardian.lock')).fileno()
        if header or device:
            lease = ROOT / '.q4t-work/gpu-exclusive.lock'
            fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
            assert os.path.samefile(f'/proc/self/fd/{fd}', lease)
            assert (mode == 'device-real' if device else
                    mode in ('normal', 'stop-tick', 'observe'))
        else:
            lease = c.root / 'cpu.lock'
            fd = stack.enter_context(lock(lease)).fileno()
        log = stack.enter_context((c.path / 'service.log').open('xb'))
        role_mode = mode if mode in RACES or mode == 'normal' else 'pending'
        if mode in HEALTH or mode in BUDGETS:
            role_mode = 'observe'
        if mode in ('fault-stop', 'reply-stop') or mode in HISTORY or mode.startswith('device-'):
            role_mode = mode
        args = [c.binary, '--session-root', c.file, digest, c.id, lease, str(fd),
                str(instance), engine, model or c.run, 'gpu' if header and mode == 'normal' else role_mode]
        proc = subprocess.Popen(args, pass_fds=(fd, instance), cwd=c.path,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env={'PATH': '/nonexistent', 'LANG': 'C.UTF-8'})
        cleanup.callback(stop_process, proc)
        return proc


def status(c, proc):
    assert proc.poll() is None, ('Guardian exit', proc.returncode)
    try:
        row = control.request(c.id, 'status', timeout=.5)
    except OSError:
        return {}
    assert row['guardian_pid'] == proc.pid and not row['recovery_frozen']
    return row


def pending(c, proc, mode):
    until(lambda: status(c, proc) and (c.run / 'registered').exists(), seconds=12)
    active = state(c)['active']['model']
    assert active['phase'] == 'spawned' and active['generation'] == 1
    pid = active['owner']['pid']
    assert Path(f'/proc/{pid}/exe').resolve() == c.binary
    assert not status(c, proc)['business_ready'] and not (c.run / 'executed-1').exists()
    if mode != 'stop':
        if mode == 'lease':
            (c.root / 'cpu.lock.recovery-required').touch()
        else:
            assert mode == 'policy'
            (c.run / 'client-1.json').write_bytes((c.run / 'client-2.json').read_bytes())
        (c.run / 'allow').touch()
        until(lambda: not Path(f'/proc/{pid}').exists(), seconds=6)
    return dict(at_spawned='barrier', generation=1, fault=mode)


def active(c, proc, engine, generation, gpu):
    def ready():
        row = status(c, proc)
        if not row:
            return
        assert row['controller_generation'] <= 1 and row['model_generation'] <= generation
        if (row['business_ready'] and row['model_generation'] == generation and
                row['gateway_bound_model'] == generation and (c.run / f'check-{generation}').exists()):
            return row
    row = until(ready, seconds=310 if gpu else (80 if generation > 2 else 18), interval=.06)
    grant = state(c)['active']['model']
    assert grant['generation'] == generation and grant['phase'] == 'ready'
    owner = role.supervisor.process_identity(row['model_pid'])
    assert grant['owner'] == owner and not row['quota_wait_ms']
    assert row['model_binary_sha256'] == c.plan['binary_sha256']
    assert row['model_protocol_sha256'] == c.plan['protocol_sha256']
    c.proc, c.serial = SimpleNamespace(pid=row['gateway_pid']), row['gateway_generation']
    ingress = role.ingress_pid(c)
    for pid in (proc.pid, row['controller_pid'], row['gateway_pid'], owner['pid'], ingress):
        if pid != ingress:
            expected = engine if pid == owner['pid'] else c.binary
            assert Path(f'/proc/{pid}/exe').resolve() == expected
        assert b'libpython' not in Path(f'/proc/{pid}/maps').read_bytes()
    prompt, completion = map(int, (c.run / f'check-{generation}').read_text().split())
    assert prompt > 0 and completion > 0
    print('verified ready grant', generation, flush=True)
    return owner, (row['controller_pid'], row['gateway_pid'], ingress), dict(
        generation=generation, private_prompt=prompt, private_completion=completion,
        quota_wait_ms=0, verified_model=True, no_libpython_observed=True)


def replace(c, proc, engine, gpu):
    case = SimpleNamespace(c=c)
    old, roles, first = active(c, proc, engine, 1, gpu)
    invalid = exchange(case, role.NEW, 401)
    first['chat'] = exchange(case, role.ALPHA, 200, chat=True)
    started = time.monotonic()
    (c.run / 'replace').touch()
    until(lambda: (c.run / 'retired-1').exists(), seconds=38)
    assert (c.run / 'sealed-1').exists() and not Path(f"/proc/{old['pid']}").exists()
    current, same, second = active(c, proc, engine, 2, gpu)
    elapsed = time.monotonic() - started
    assert 0 <= elapsed < 60 and same == roles and current != old
    second['chat'] = exchange(case, role.BETA, 200, chat=True)
    return current, dict(generations=[first, second], invalid_key=invalid, same_roles=True,
                         recovery_seconds=round(elapsed, 3))


def interrupt(c, proc, engine, gpu):
    owner, _, first = active(c, proc, engine, 1, gpu)
    first['chat'] = exchange(SimpleNamespace(c=c), role.ALPHA, 200, chat=True)
    (c.run / 'replace').touch()
    until((c.run / 'in-stop-check').exists, seconds=3)
    return owner, dict(generations=[first], stop_during_check=True)


def observe(c, proc, engine, gpu, mode):
    owner, roles, first = active(c, proc, engine, 1, gpu)
    case = SimpleNamespace(c=c)
    series = []

    def change(name):
        assert not gpu
        path = c.run / 'health-mode'
        temp = path.with_suffix('.tmp')
        temp.write_text(name)
        temp.replace(path)

    def expect(name):
        opened = name == 'open'
        marker = c.run / f'probe-{len(series) + 1}-{name}'

        def matches():
            row = status(c, proc)
            if not row:
                return False
            assert row['model_generation'] == row['controller_generation'] == 1
            assert row['model_pid'] == owner['pid']
            assert (row['controller_pid'], row['gateway_pid'], role.ingress_pid(c)) == roles
            return (marker.exists() and row['model_ready'] is (name not in ('ple', 'cuda')) and
                    row['model_admission_open'] is opened and
                    row['business_ready'] is opened)

        until(matches, seconds=7, interval=.06)
        current = state(c)
        assert current['active']['model']['owner'] == owner and current['quarantine'] is None
        if name in ('ple', 'cuda'):
            check_incidents(c, current, name, 1)
        else:
            assert not current['failures']
        if not opened:
            exchange(case, role.ALPHA, 503)
        series.append(name)
        print('observed', name, flush=True)

    expect('open')
    faults = []
    if not gpu and mode == 'observe':
        for cause in ('not-ready', 'bad-state', 'contradiction', 'duplicate', 'extra',
                      'truncated', 'timeout'):
            change(cause)
            expect('closed' if cause == 'not-ready' else 'missing')
            if cause == 'not-ready':
                # A response with contradictory extra fields must leave
                # admission closed until a fully valid pair arrives.
                change('bad-ready')
                expect('missing')
                faults.append('bad-ready')
            change('ok')
            expect('open')
            faults.append(cause)
    first['chat'] = exchange(case, role.ALPHA, 200, chat=True)
    if mode in ('ple', 'cuda'):
        change(mode)
        expect(mode)
        change('ok')
        time.sleep(2.4)
        row = status(c, proc)
        assert not row['model_admission_open'] and not row['business_ready']
        assert row['model_pid'] == owner['pid'] and row['model_generation'] == 1
        check_incidents(c, state(c), mode, 1)
        assert len(list(c.run.glob('probe-*'))) == len(series)
    if mode == 'probe-stop':
        change('timeout')
        until((c.run / 'waiting').exists, seconds=4)
    return owner, dict(generations=[first], same_roles=True, observations=series,
                       recovered=faults, pending_on_stop=mode == 'probe-stop')


def check_incidents(c, current, mode, count):
    cause = {'ple': 'PLE_UNAVAILABLE', 'cuda': 'CUDA_CONTEXT'}[mode]
    expected = ledger.digest(dict(binary=c.plan['binary_sha256'], assets={},
                                  configuration={}, cause=cause))
    assert len(current['failures']) == count
    for i, failure in enumerate(current['failures'], 1):
        assert failure['fingerprint'] == expected and failure['generation'] == i
        assert failure['unknown'] is False
        assert current['not_before']['model'] > failure['at']


def budget(c, proc, engine, mode):
    if mode in HISTORY:
        number = HISTORY[mode] + 1
        owner, _, first = active(c, proc, engine, number, False)
        first['chat'] = exchange(SimpleNamespace(c=c), role.ALPHA, 200, chat=True)
        before = state(c)['failures']
        (c.run / 'health-mode').write_text('ple')
        until((c.run / f'denied-{number}').exists, seconds=10)
        row = control.request(c.id, 'status', timeout=2)
        assert row['model_generation'] == number and not row['business_ready']
        assert row['recovery_frozen'] and row['state'] == 'QUARANTINED'
        current = state(c)
        full = mode == 'full-history'
        reason = 'failure_history_full' if full else 'unknown_exit_repeated'
        assert current['quarantine'] == reason and current['active']['model'] is None
        assert current['failures'][:number - 1] == before
        count = number - int(full)
        assert len(current['failures']) == count
        if not full:
            assert current['failures'][-1]['generation'] == number
            assert current['failures'][-1]['unknown'] is False
        return owner, dict(generations=[first], denied=True, quarantine=reason,
                           frozen=True, incidents=count)
    if mode in ('fault-stop', 'reply-stop'):
        owner, _, first = active(c, proc, engine, 1, False)
        first['chat'] = exchange(SimpleNamespace(c=c), role.ALPHA, 200, chat=True)
        (c.run / 'health-mode').write_text('ple')
        marker = 'withdrawn' if mode == 'reply-stop' else 'in-stop-check'
        until((c.run / marker).exists, seconds=6)
        return owner, dict(generations=[first], stop_during_fault=True,
                           reply_before_signal=mode == 'reply-stop')
    repeat = mode == 'repeat-ple'
    cause = 'ple' if repeat else 'cuda'
    owner, report = observe(c, proc, engine, False, cause)
    before = state(c)
    check_incidents(c, before, cause, 1)
    (c.run / 'replace').touch()
    until((c.run / 'retired-1').exists, seconds=9)
    if repeat:
        second, _, generation = active(c, proc, engine, 2, False)
        assert second != owner
        owner = second
        after = state(c)
        assert after['clock']['logical_ns'] >= before['not_before']['model']
        generation['chat'] = exchange(SimpleNamespace(c=c), role.BETA, 200, chat=True)
        report['generations'].append(generation)
        change = c.run / 'new-mode'
        change.write_text('ple')
        change.replace(c.run / 'health-mode')
    count = len(report['generations'])
    until((c.run / f'denied-{count}').exists, seconds=12)
    row = control.request(c.id, 'status', timeout=2)
    assert row['model_generation'] == count and not row['business_ready']
    assert row['recovery_frozen'] is repeat
    current = state(c)
    check_incidents(c, current, cause, count)
    assert current['quarantine'] == ('repeated_model_fault' if repeat else None)
    assert current['active']['model'] is None
    report.update(denied=True, quarantine=current['quarantine'], incidents=count)
    return owner, report


def sealed(c, owner, report):
    count = len(report['generations'])
    number = report['generations'][-1]['generation']
    assert (c.run / f'sealed-{number}').exists()
    journal = json.loads((c.root / 'client-usage/policy.json').read_bytes())['state']['policy']
    usage_policy.validate(journal)
    assert journal['phase'] == 'sealed' and journal['generation'] == number and journal['owner'] == owner
    clients = journal['snapshot']['clients']
    assert [v['id'] for v in clients] == ['alpha', 'beta']
    if count == 1:
        assert clients[1]['admitted'] == clients[1]['settled_tokens'] == '0'
    for value, generation in zip(clients[:count], report['generations'], strict=True):
        assert value['admitted'] == '1'
        assert int(value['settled_tokens']) == generation['chat']['tokens']
    report.update(sealed=True, preserved_client_totals=True)


def exercise(work, guardian, ingress, engine, mode, header, model):
    directory = work / mode
    directory.mkdir(mode=0o700)
    with contextlib.ExitStack() as cleanup:
        c = role.Case(guardian, ingress, directory, cleanup, synthetic_root=False)
        proc = launch(c, engine, header, model, mode, cleanup)
        if mode == 'normal':
            owner, report = replace(c, proc, engine, bool(header))
        elif mode in BUDGETS:
            owner, report = budget(c, proc, engine, mode)
        elif mode in HEALTH:
            owner, report = observe(c, proc, engine, bool(header), mode)
        elif mode in RACES:
            owner, report = interrupt(c, proc, engine, bool(header))
        else:
            report = pending(c, proc, mode)
        if mode != 'reply-stop':
            control.request(c.id, 'stop', timeout=16)
        assert proc.wait(timeout=24) == 0
        final = state(c)
        assert final['desired'] == 'STOPPED' and not any(final['active'].values())
        if mode in ('ple', 'cuda'):
            check_incidents(c, final, mode, 1)
            report.update(incidents=1, probe_required=mode == 'cuda')
        elif mode in HEALTH or mode in RACES or mode == 'normal':
            assert not final['failures']
        if mode in HISTORY:
            assert final['quarantine'] == report['quarantine']
            assert len(final['failures']) == report['incidents']
        elif mode in ('fault-stop', 'reply-stop'):
            count = len(final['failures'])
            assert count in (0, 1) and final['quarantine'] is None
            if mode == 'reply-stop':
                assert count == 0
            check_incidents(c, final, 'ple', count)
            report.update(incidents=count)
        elif mode in BUDGETS:
            assert final['quarantine'] == report['quarantine']
            check_incidents(c, final, 'ple' if mode == 'repeat-ple' else 'cuda',
                            report['incidents'])
        expected = 2 if mode in ('normal', 'repeat-ple') else HISTORY.get(mode, 0) + 1
        assert final['generations']['model'] == expected
        if mode == 'normal' or mode in RACES or mode in HEALTH or mode in BUDGETS:
            sealed(c, owner, report)
        else:
            assert not list(c.run.glob('executed-*'))
            report['execs'] = 0
        lock(c.root / 'guardian.lock').close()
        if not header:
            lock(c.root / 'cpu.lock').close()
        report.update(stopped=True, retired=True)
        print('PASS', mode, flush=True)
        return report


def main(guardian, ingress, engine, work, header=None, model=None, *, stop_tick=False,
         observe_health=False, budgets=False):
    assert os.geteuid() != 0 and bool(header) == bool(model)
    if header:
        assert engine.name == 'q4t' and model.is_dir()
        assert model == (Path.home() / 'models/dev/llm/garnermccloud/'
                         'Qwen3.8-Flash-Next-NVFP4-SSD-Stream').resolve()
    else:
        assert engine.name == 'peer' and b'fixture allowance' in engine.read_bytes()
    os.umask(0o077)
    work.mkdir(mode=0o700)

    def stop(*_):
        raise InterruptedError('stage interrupted')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(600 if header else (200 if budgets else 100))
    start = time.monotonic()
    report = dict(real_engine=bool(header), test_launcher=True, real_guardian=True,
                  native_journal=True, registered_service_changed=False,
                  programs={p.name: role.sha(p.read_bytes()) for p in [guardian, ingress, engine]})
    modes = ['normal'] if header else ['normal', 'stop', 'lease', 'policy', *RACES]
    if stop_tick:
        assert header
        modes = ['stop-tick']
    if observe_health:
        modes = ['observe'] if header else HEALTH
    if budgets:
        assert not header
        modes = BUDGETS
    for mode in modes:
        report[mode] = exercise(work, guardian, ingress, engine, mode, header, model)
    signal.alarm(0)
    report['elapsed_seconds'] = round(time.monotonic() - start, 3)
    (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    stop_tick = sys.argv[1:2] == ['--stop-tick']
    observe_health = sys.argv[1:2] == ['--observe-health']
    budgets = sys.argv[1:2] == ['--fault-budgets']
    args = sys.argv[2:] if stop_tick or observe_health or budgets else sys.argv[1:]
    main(*(Path(value).resolve() for value in args), stop_tick=stop_tick,
         observe_health=observe_health, budgets=budgets)
