"""Run the real supervisor decision and profile journal on a disposable CPU fixture."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import platform
import sys
from types import SimpleNamespace
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TRACE = HERE.parent / 'serve-pid-pressure-20261214/kernel.json'
sys.path.insert(0, str(ROOT))
from tools import serve_recovery as recovery
from tools.serve_recovery import ledger, profile_policy, resource_client, test_profile_integration as integration


def load(role, output):
    base = ROOT / 'tools/serve_recovery'
    source = base / 'profile_controller.py'
    if role == 'original':
        source = Path(sys.argv[2])
        assert sha256(source.read_bytes()).hexdigest() == (
            'a6dbf5a4d2b7d57f35fff28ae7a445ce38a9378c4797cd6c043153a372acf18e')
    output['controller_sha256'] = sha256(source.read_bytes()).hexdigest()
    key = 'tools.serve_recovery.profile_controller'
    spec = importlib.util.spec_from_file_location(key, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    recovery.profile_controller = module
    spec.loader.exec_module(module)
    recovery.controller.profile_controller = module


def run(role):
    assert role in ('original', 'candidate')
    bound = '--threads' in sys.argv
    path = HERE / 'kernel.json' if bound else TRACE
    trace = json.loads(path.read_bytes())
    result = dict(role=role, arch=platform.machine(), gpu_actions=0, model_starts=0,
                  trace_sha256=sha256(path.read_bytes()).hexdigest())
    load(role, result)
    rows = trace['samples']
    result['limit'] = trace['limit']
    result['indices'] = [1, 2, 3] if bound else [0, 1, 2, 3]
    if bound:
        assert all(row['binding_sha256'] == ledger.digest(trace['binding']) for row in rows)
        assert [row['pids_events']['max'] for row in rows] == [0] * 5
        assert [row['memcg']['pids.current'] for row in rows] == [1, 15, 16, 15, 1]
    else:
        assert [row['pids_events']['max'] for row in rows] == [0, 0, 1, 1]
        assert [row['memcg']['pids.current'] for row in rows] == [1, 16, 16, 1]
    assert all(not any(row['memory_events'].values()) for row in rows)
    assert len({row['binding_sha256'] for row in rows}) == 1
    fixture = integration.RuntimeTests()
    try:
        fixture.setUp()
        exercise(fixture, rows, result, trace.get('binding'))
    finally:
        assert fixture.doCleanups()
    assert fixture.runtime.worker.process is None and not fixture.fixture.directory.exists()
    result['cleaned'] = True
    return result


def exercise(f, rows, result, binding):
    actor = SimpleNamespace(base=deepcopy(f.fixture.base),
        manifest=dict(model_assets=f.registry['identity']['model_assets'],
                      recovery_profile_policy=profile_policy.DEFAULTS),
        phase='READY', reason='serving', grant=dict(generation=2),
        stopping=False, frozen=False, quarantined=False, ready=True,
        channel=Mock(), monitor=Mock(), policies=None, usage=None, watchdog=Mock(),
        resource_memory=Mock(), recovery_ready=Mock(return_value=True))
    if binding:
        # Exercise the actual output decoder, age and publication digest.
        actor.resource_memory = resource_client.Observer(
            binding, -1, worker=dict(path='/unused', sha256='a'*64), clock=lambda: t)
    else:
        # Only the limit and sample hashes survive from the original run.
        actor.resource_memory.binding = dict(publication=dict(record=dict(
            policy=dict(service=dict(pids_max=result['limit'])))))
    p = actor.profiles = recovery.profile_controller.Profiles(actor, f.registry, f.binding)
    f.runtime.close()
    s = f.runtime = p.selection
    s.nanos = lambda: f.now
    f.until(s.ready)
    assert s.prepare('light', 'cold_memory_capacity', 1)
    f.until(s.ready)
    assert s.confirm(2, 'light')
    f.until(s.ready)
    p.launch = 'light'
    p.started(2)
    assert s.state['configuration']['recovery_seconds'] == 120
    journal = f.state / 'profile-selection/policy.json'
    snapshot = None
    t = 399

    def supervise():
        nonlocal t, snapshot
        t += 1
        assert t <= 660
        f.now = t * ledger.SECOND
        if t == 522:
            f.until(s.ready)
            snapshot = journal.read_bytes()
            policy = json.loads(snapshot)['state']['policy']
            assert policy == s.state and policy['selected'] == 'light'
            intent = policy['pending']
            assert intent['target'] == 'primary' and intent['source_generation'] == 2
            assert policy['history'][-1] == intent and len(policy['history']) == 2
            result.update(pending_revision=policy['revision'], receipt_at=t,
                          intent=intent['request_id'], journal_sha256=sha256(snapshot).hexdigest())
        # Rebase the recorded kernel states onto the fixture's controlled
        # monotonic clock. These are simulated seconds, not a timed soak.
        index = 0 if t < 522 else 1 if t <= 530 else 2 if t == 531 else 3
        if binding:
            index = 1 if t < 522 else 2 if t <= 531 else 3
        row = deepcopy(rows[index])
        row['sampled_monotonic_ns'] = f.now
        if binding:
            observer = actor.resource_memory
            observer.job = Mock(reason=None, output=ledger.canonical(row))
            observer.job.process.returncode = 0
            observer.job.tick.return_value = True
            observer.tick(allow_query=False)
            assert observer.snapshot() == row and observer.job is None
        else:
            actor.resource_memory.snapshot.return_value = row
        actor.watchdog.snapshot.return_value = dict(row['physical'], state='OPEN',
                                                   sampled_monotonic=t)

    def idle(_):
        if t == 521:
            assert not s.ready() and s.operation == 'prepare'
            assert not p.switch_ready(actor)
            result['prepared_at'] = t
        elif t >= 522:
            assert s.ready() and journal.read_bytes() == snapshot
            assert actor.phase == 'READY' and actor.reason == 'serving_light'
        else:
            assert s.ready()

    def close_model(*, planned=False):
        if not planned:
            assert actor.stopping
            return True
        assert actor.phase == 'RECOVERING' and actor.reason == 'qualified_profile_switch'
        assert journal.read_bytes() == snapshot
        row = actor.resource_memory.snapshot()
        result.update(planned_at=t, held_polls=t-522,
                      current=row['memcg']['pids.current'], denied=row['pids_events']['max'])
        # Intercept the actual retirement boundary. A synthetic next generation
        # can only acknowledge the original receipt and cannot spend again.
        actor.stopping = True
        p.launch = 'primary'
        p.started(3)
        actor.grant['generation'] = 3
        assert not p.switch_ready(actor)
        f.until(s.ready)
        end = json.loads(journal.read_bytes())['state']['policy']
        assert end == s.state and end['pending'] is None and end['selected'] == 'primary'
        assert end['history'] == json.loads(snapshot)['state']['policy']['history']
        result.update(final_revision=end['revision'], charges=len(end['history']),
                      confirmed_id=end['history'][-1]['request_id'])
        return True

    actor.supervise, actor.idle, actor.close_model = supervise, idle, close_model
    recovery.controller.Controller.run(actor)
    actor.recovery_ready.assert_called_once_with(serving=True)
    assert result['planned_at'] == dict(candidate=653, original=523)[result['role']], result


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1]), indent=2))
