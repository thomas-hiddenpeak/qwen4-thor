"""Manual Thor L2 regression for transfers after a real unsealed crash."""
from copy import deepcopy
import json
from pathlib import Path
import sys

if not __debug__:
    raise SystemExit("Assertions required")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from version_loop import business, init, read, sha, store, uid
from tools.serve_recovery import version_registration


def exercise(f, approved, fixed):
    b = f.cycle
    registration = deepcopy(approved[0])
    f.cycle = a = registration['registry']['cycle_id'] = uid()
    registration['bootstrap_boot_id'] = store.stamp().boot_id
    version_registration.install(f.state, registration, request_id=a, expected_cycle=b)
    f.registrations = 2
    root = f.default/'.q4t-publication/generations'
    slots = set(root.iterdir())
    old = f.exe
    forward = [*f.args(1, 0, 2), '--version-cycle-id', a, '--target-version-cycle-id', b]
    bad = [*forward[:-1], uid()]
    f.exe = fixed
    f.call(bad, 1)
    assert set(root.iterdir()) == slots
    f.exe = old
    f.call(bad, 1)
    assert len(set(root.iterdir())-slots) == 1
    print('PASS rejected transfer no longer consumes a generation', flush=True)
    report = business(f, 'model', 'controller')
    f.call(forward, 1)
    assert read(f.state/'client-usage/policy.json')['state']['policy']['phase'] == 'active'
    assert (f.default/'service').resolve() == f.packages[0][0]
    print('PASS reproduced stopped publication refusal', flush=True)
    f.exe = fixed
    protected = f.protected()
    terminal = read(f.head)['state']['policy']
    reverse = [*f.args(0, 1, 4, f.generation), '--version-cycle-id', b,
               '--target-version-cycle-id', a]
    for request, index, rev in [(forward, 1, 4), (reverse, 0, 6)]:
        assert f.call(request)['revision'] == rev
        assert f.call(request)['replayed']
        assert (f.default/'service').resolve() == f.packages[index][0]
        assert f.call(['managed-status', *f.identity(index)])['cleanup_confirmed']
        assert protected == f.protected()
        print('PASS unsealed transfer', rev, flush=True)
    final = f.compare('protected after round trip')
    assert final == dict(terminal, revision=terminal['revision']+2)
    f.reject_launch('terminal after rollback', 'recovery exhausted')
    return dict(report, old_refused=True, untouched_usage=True, terminal_restored=True,
                rejected_generation_delta=[1, 0], revisions=[4, 6])


def guards(f, approved, fixed):
    # Construct retired v28 grants without starting model processes. Use a
    # real process identity to distinguish a live owner from a dead one.
    import os
    from previous_boot import cycle, transact
    from tools.serve_recovery import journal, usage_store
    from version_loop import seed_faults

    b = f.cycle
    registration = deepcopy(approved[0])
    a = registration['registry']['cycle_id'] = uid()
    registration['bootstrap_boot_id'] = store.stamp().boot_id
    version_registration.install(f.state, registration, request_id=a, expected_cycle=b)
    f.exe = fixed
    owner = dict(pid=os.getpid(), start_ticks=journal.process_start(os.getpid()),
                 boot_id=store.stamp().boot_id)
    command = [*f.args(1, 0, 2), '--version-cycle-id', a, '--target-version-cycle-id', b]
    root = f.default/'.q4t-publication/generations'
    slots = set(root.iterdir())
    denied = []

    def reject(label):
        expected = [*f.protected(), sha(f.head)]
        f.call(command, 1)
        assert expected == [*f.protected(), sha(f.head)] and set(root.iterdir()) == slots
        assert not (f.state/'root-version-transfer.json').exists()
        denied.append(label)
        print('PASS', label, flush=True)

    with store.Store(f.state, f.sid) as writer:
        transact(writer, 'desired', state='RUNNING')
        cycle(writer, owner)
    reject('running')
    with store.Store(f.state, f.sid) as writer:
        transact(writer, 'desired', state='STOPPED')
    usage = f.state/'client-usage/policy.json'
    empty = usage.read_bytes()
    stale = dict(owner, start_ticks=owner['start_ticks']-1)
    usage_store.execute(f.binding, dict(sequence=1, op='begin', owner=stale, generation=1))
    reject('no_matching_fault')
    # Restore the disposable empty fixture to exercise a different owner
    # for the same generation, then append an actual registered switch.
    usage.write_bytes(empty)
    usage_store.execute(f.binding, dict(sequence=1, op='begin', owner=owner, generation=1))
    seed_faults(f, False)
    reject('live_owner')
    usage_store.execute(f.binding, dict(sequence=2, op='begin', owner=stale, generation=2))
    reject('wrong_generation')
    return dict(model_starts=0, rejections=denied, unchanged_slots=True)


def early(f, approved, fixed):
    # The replacement gateway fails before any new model is authorized.
    # Both faults exist, but the unsealed window belongs to the old model.
    import os
    import subprocess
    from previous_boot import cycle, transact
    from tools.serve_recovery import journal, ledger, usage_store
    from version_loop import policy, seed_faults

    b = f.cycle
    registration = deepcopy(approved[0])
    f.cycle = a = registration['registry']['cycle_id'] = uid()
    registration['bootstrap_boot_id'] = store.stamp().boot_id
    version_registration.install(f.state, registration, request_id=a, expected_cycle=b)
    f.registrations = 2
    with subprocess.Popen([sys.executable, '-IB', '-c', 'import sys;sys.stdin.read()'],
                          stdin=subprocess.PIPE) as child:
        owner = dict(pid=child.pid, start_ticks=journal.process_start(child.pid),
                     boot_id=store.stamp().boot_id)
        child.stdin.close()
        assert child.wait(timeout=5) == 0
    with store.Store(f.state, f.sid) as writer:
        transact(writer, 'desired', state='RUNNING')
        cycle(writer, owner)
        transact(writer, 'fault', generation=1, fingerprint='f'*64, unknown=True)
        transact(writer, 'desired', state='STOPPED')
    usage_store.execute(f.binding, dict(sequence=1, op='begin', owner=owner, generation=1))
    before = seed_faults(f, False)
    proof = dict(desired='RUNNING', boot_id=owner['boot_id'],
                 payload_sha256=before['registry']['payloads']['fallback']['manifest_sha256'],
                 generations=dict(model=1, controller=1, gateway=2),
                 termination_requested=False, **{k: True for k in policy.GUARDS})
    event = dict(role='gateway', generation=2, boot_id=proof['boot_id'],
                 payload_sha256=proof['payload_sha256'], kind='native_process_signal',
                 fingerprint='b'*64, signal=11)
    terminal = policy.observe(before, event, proof, uid())
    f.commit(terminal)
    forward = [*f.args(1, 0, 2), '--version-cycle-id', a, '--target-version-cycle-id', b]
    reverse = [*f.args(0, 1, 4, f.generation), '--version-cycle-id', b,
               '--target-version-cycle-id', a]
    old = f.exe
    f.exe = fixed
    f.call(forward, 1)
    assert len(list((f.default/'.q4t-publication/generations').iterdir())) == 1
    print('PASS mismatched terminal generation refused')
    with store.Store(f.state, f.sid) as writer:
        transact(writer, 'desired', state='RUNNING')
        reply = transact(writer, 'authorize', role='gateway', proof={k: True for k in ledger.PROOFS})
        ticket = reply['grant']['ticket']
        transact(writer, 'spawned', role='gateway', ticket=ticket, owner=owner)
        transact(writer, 'retired', role='gateway', ticket=ticket, verified=True)
        transact(writer, 'desired', state='STOPPED')
        assert writer.state['generations'] == proof['generations']
    protected = f.protected()
    f.exe = old
    f.call(forward, 1)
    f.exe = fixed
    for command, revision in [(forward, 4), (reverse, 6)]:
        assert f.call(command)['revision'] == revision
        assert f.call(command)['replayed']
        assert protected == f.protected()
    assert f.compare('early terminal') == dict(terminal, revision=terminal['revision']+2)
    f.reject_launch('gateway failed before model grant', 'recovery exhausted')
    return dict(model_starts=0, prior_refused=True, mismatched_generation_refused=True,
                terminal_restored=True, usage_generation=1, unchanged_usage=True,
                generations=proof['generations'], revisions=[4, 6])


if __name__ == '__main__':
    fixed = Path(sys.argv[4])
    f, approved, _ = init([*sys.argv[1:4], 'handoff'])
    run = {'handoff': exercise, 'guards': guards, 'early': early}[sys.argv[5]]
    result = run(f, approved, fixed)
    (f.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PASS', sys.argv[5])
