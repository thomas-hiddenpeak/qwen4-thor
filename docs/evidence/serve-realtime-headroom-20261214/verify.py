"""Recompute the admission envelopes and replay the failed and successful trials."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
E = D.parent/'serve-inference-contract-release-20261214'
F = D.parent/'serve-recovery-distribution-20261214'
MIB = 1024**2


def read(name):
    return json.loads((D/name).read_bytes())


def decompress(name):
    return gzip.decompress((D/(name+'.gz')).read_bytes())


def identity(sources):
    return sha256(''.join(f'{p}:{h}\n' for p,h in sorted(sources.items())).encode()).hexdigest()


native = read('native.json')
pair = read('registered.json')
issued = read(E/'issued.json')['publication']
build = decompress('build.log').decode()
raw = decompress('sources.json')
assert sha256(raw).hexdigest() == native['candidate_sources_sha256']
sources = json.loads(raw)
assert len(sources) == native['native_inputs'] == 1152
assert identity(sources) == native['candidate_protocol']
assert len(native['changed']) == 7
assert 'warning:' not in build and 'error:' not in build
assert build.splitlines()[-1] == 'built ' + native['candidate_engine']
objects = [l.split()[1] for l in build.splitlines() if l.startswith('compiled ')]
assert len(objects) == 108 and sorted(objects) == native['recompiled']
prior = sources.copy()
for name,(old,new) in native['changed'].items():
    assert old != new == sources[name] == sha256((ROOT/name).read_bytes()).hexdigest()
    prior[name] = old
assert identity(prior) == native['prior_protocol'] == read(F/'freeze.json')['roles']['primary']['projected_protocol']
for role in ('primary','fallback'):
    before = pair[role]
    original = json.loads(gzip.decompress((F/(role+'-inputs.json.gz')).read_bytes()))
    assert before['manifest'] == issued[role]
    assert identity(original) == before['protocol'] == read(E/'registration/packages.json')[role]['protocol']
    assert len(before['inputs']) == 9 and set(before['inputs']) >= native['changed'].keys()
    for path, pin in before['inputs'].items():
        assert prior[path] == pin == original[path]
        if path.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+path+'.o' in objects
unit = (D/'unit.log').read_text().splitlines()
assert unit[-1] == '195 tests, 195 passed, 0 failed, 0 skipped'
assert len({l for l in unit if l.startswith('[PASS] ')}) == 195
for name in ('dynamic_aggregate_growth_and_release','concurrent_observation_rechecks_new_total'):
    assert '[PASS] http_body_'+name in unit


def trial(prefix):
    first = bool(prefix)
    def capture(name):
        return read(prefix+name)
    result = capture('result.json')
    lease = capture('lease.json')
    worker = lease['nvml_session']
    assert lease['status'] == ('COMMAND_FAILED' if first else 'COMPLETED')
    assert lease['child_returncode'] == int(first) and lease['compute_backend'] == 'nvml'
    assert worker['worker_reaped'] and worker['status'] == 'OK'
    events = [json.loads(l) for l in decompress(prefix+'events.jsonl').splitlines()]
    duration = events[-1]['monotonic'] - events[0]['monotonic']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert 0 < duration < 420 and events[-1]['status'] == lease['status']
    assert not any(row.get('conflicts') or row.get('unreadable_processes') for row in events)
    queries = [json.loads(l) for l in decompress(prefix+'nvml-queries.jsonl').splitlines()]
    assert len(queries) == worker['completed_queries'] == worker['queries']
    assert all(row['status']=='OK' and row['worker_pid']==worker['worker_pid'] for row in queries)
    assert {tuple(row['pids']) for row in queries} == {(),(result['pid'],)}
    assert result['registered_revision'] == 782 and result['registered_engine'] == issued['engine']
    assert result['manifest'] == issued['primary'] and result['starts'] == 1
    assert result['engine'] == native['candidate_engine'] and result['ingress'] == native['ingress']
    assert result['protocol'] == native['candidate_protocol']
    assert len(result['protected']) == issued['protected_files'] == 13
    assert result['ports_free'] and result['protected_unchanged'] and result['model_exit'] == 0
    domain = capture('domain.json')
    assert capture('cleanup.json') == dict(removed=True,child=int(first),domain=domain['domain_id'])
    business = capture('business.json')
    snapshots = {v['label']: v for v in business['observations']}
    assert business['restored'] and not any(business['events'].values())
    assert all(v['pid'] == result['pid'] and v['ready'] == 200 and v['events']==business['events']
               for v in snapshots.values())
    charge = business['charge']
    assert charge == 225*MIB
    one, two = 512*MIB + charge, 512*MIB + 2*charge
    assert snapshots['ready']['reserved'] == 0
    for label in ('below_one','initial_uncharged'):
        assert snapshots[label]['reserved'] == 0 and 512*MIB < snapshots[label]['headroom'] < one
    for label in ('one_only','held','retained'):
        assert one < snapshots[label]['headroom'] < two
        assert snapshots[label]['reserved'] == (0 if label=='one_only' else charge)
    assert snapshots['first_released']['reserved'] == 0
    assert snapshots['one_only']['limit'] == snapshots['held']['limit'] == snapshots['first_released']['limit']
    choices = capture('chat.wire')['choices']
    assert len(choices) == 1 and choices[0]['message']['content'].strip() == '42'
    assert choices[0]['finish_reason'] == 'stop' and business['chat']['status'] == 200
    upgrades = business['upgrades']
    expected = [('alpha',503),('alpha',101),('beta',503)]
    if first:
        assert result['status'] == 'INCOMPLETE' and 'after-chat' in business['pongs']
        assert snapshots['first_released']['headroom'] < one
        assert b"assert enough<observe('first_released',0)<both" in decompress('initial-guard.log')
    else:
        assert business == result['business'] and business['status'] == result['status'] == 'PASS'
        expected += [('beta',101),('alpha',503),('alpha',101)]
        for label in ('first_released','second_held','held_after_reassign'):
            assert snapshots[label]['limit'] == snapshots['one_only']['limit']
            assert one < snapshots[label]['headroom'] < two
        for label in ('second_held','held_after_reassign','after_chat','restored'):
            assert snapshots[label]['reserved'] == charge
        assert snapshots['restored']['limit'] == snapshots['ready']['limit']
        assert snapshots['restored']['headroom'] > two
        assert snapshots['both']['reserved'] == 2*charge and snapshots['drained']['reserved'] == 0
        assert business['pongs'] == ['retained','reassigned','after-chat','both-alpha','both-beta']
    assert [(r['tenant'],r['status']) for r in upgrades] == expected
    for row in upgrades:
        if row['status'] == 101:
            assert row['upgrade_verified']
        else:
            assert row['error'] == capture(row['label']+'.wire')['error']['code'] == 'memory_pressure'
    print(lease['status'], round(duration,1), 'seconds,', len(queries), 'observations')


trial('initial-')
trial('')
assert read('initial-result.json')['protected'] == read('result.json')['protected']
print('195 CPU contracts, both pressure trials accounted for, final WSS and Chat flow passed.')
