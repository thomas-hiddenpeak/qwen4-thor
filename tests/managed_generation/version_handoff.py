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


if __name__ == '__main__':
    fixed = Path(sys.argv[4])
    f, approved, _ = init([*sys.argv[1:4], 'handoff'])
    assert sys.argv[5] in ('handoff', 'guards')
    run = exercise if sys.argv[5] == 'handoff' else guards
    result = run(f, approved, fixed)
    (f.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PASS', sys.argv[5])
