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
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
TRACE = HERE / 'kernel.json'
sys.path.insert(0, str(ROOT))
from tools import serve_recovery as recovery
from tools.serve_recovery import ledger, profile_policy, test_profile_integration as integration


def load(role, output):
    # The two signed bundles and the working tree share the journal implementation.
    base = ROOT
    if role in ('primary', 'fallback'):
        receipt = json.loads((ISSUED / 'registration/packages.json').read_bytes())[role]
        bundle = Path(receipt['package'])
        manifest = (bundle / 'manifest.json').read_bytes()
        output['manifest'] = sha256(manifest).hexdigest()
        assert output['manifest'] == receipt['manifest_sha256']
        files = json.loads(manifest)['files']
        base = bundle / 'source'
    sources = output['sources'] = {}
    selected = ('resource_client', 'profile_memory', 'profile_controller', 'controller')
    shared = ('profile_runtime', 'profile_policy', 'profile_io', 'profile_store',
              'access_store', 'access_io')
    for name in (*shared, *selected):
        rel = 'tools/serve_recovery/' + name + '.py'
        path = base / rel
        if role == 'original' and name == 'resource_client':
            path = Path(sys.argv[2])
            assert sha256(path.read_bytes()).hexdigest() == (
                '700131299bb4956195a3dfdf7aaef6ad37a3b07e91e00c380ccac8ffb5c4af66')
        sources[rel] = sha256(path.read_bytes()).hexdigest()
        if role in ('primary', 'fallback'):
            assert sources[rel] == files['source/' + rel]
        if name in shared:
            assert (ROOT / rel).read_bytes() == path.read_bytes()
            continue
        key = 'tools.serve_recovery.' + name
        spec = importlib.util.spec_from_file_location(key, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        setattr(recovery, name, module)
        spec.loader.exec_module(module)
    assert recovery.profile_controller.resource_memory is recovery.resource_client


def run(role):
    assert role in ('primary', 'fallback', 'original', 'candidate')
    result = dict(role=role, arch=platform.machine(), gpu_actions=0, model_starts=0,
                  trace_sha256=sha256(TRACE.read_bytes()).hexdigest())
    load(role, result)
    rows = json.loads(TRACE.read_bytes())['samples']
    assert [row['pids_events']['max'] for row in rows] == [0, 0, 1, 1]
    assert [row['memcg']['pids.current'] for row in rows] == [1, 16, 16, 1]
    assert all(not any(row['memory_events'].values()) for row in rows)
    assert len({row['binding_sha256'] for row in rows}) == 1
    result['indices'] = [0, 3]
    fixture = integration.RuntimeTests()
    try:
        fixture.setUp()
        exercise(fixture, rows, result)
    finally:
        assert fixture.doCleanups()
    assert fixture.runtime.worker.process is None and not fixture.fixture.directory.exists()
    result['cleaned'] = True
    return result


def exercise(f, rows, result):
    actor = SimpleNamespace(base=deepcopy(f.fixture.base),
        manifest=dict(model_assets=f.registry['identity']['model_assets'],
                      recovery_profile_policy=profile_policy.DEFAULTS),
        phase='READY', reason='serving', grant=dict(generation=2),
        stopping=False, frozen=False, quarantined=False, ready=True,
        channel=Mock(), monitor=Mock(), policies=None, usage=None, watchdog=Mock(),
        resource_memory=Mock(), recovery_ready=Mock(return_value=True))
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
        assert t <= 644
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
        # Rebase the two recorded kernel states onto the fixture's controlled
        # monotonic clock. These are simulated seconds, not a timed soak.
        row = deepcopy(rows[result['indices'][int(t >= 522)]])
        row['sampled_monotonic_ns'] = f.now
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
        result.update(planned_at=t, held_polls=t-522)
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
    if result['role'] in ('candidate', 'original'):
        actor.recovery_ready.assert_called_once_with(serving=True)
    else:
        # Registered rev782 predates the optional recovery-marker interlock.
        actor.recovery_ready.assert_not_called()
    assert result['planned_at'] == dict(candidate=643, original=523).get(result['role'], 522), result['planned_at']


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1]), indent=2))
