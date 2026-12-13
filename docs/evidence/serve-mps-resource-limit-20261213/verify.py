"""Replay the recorded Thor observations without starting CUDA or a service."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_startup_memory.hard_charge import kernel_oom

MIB = 1 << 20
DRIVER_APIS = {'runtime', 'driver', 'async', 'managed'}
ALL_APIS = DRIVER_APIS | {'pinned', 'anonymous'}
summary = json.loads((HERE/'summary.json').read_bytes())
issued = json.loads((HERE.parent/'serve-assistants-terminal-release-20261213/issued.json').read_bytes())['publication']
with tarfile.open(HERE/'runs.tar.gz') as archive:
    raw = {f.name: archive.extractfile(f).read() for f in archive if f.isfile()}


def record(path):
    return json.loads(raw[path])


def lines(path):
    return [json.loads(line) for line in raw[path].splitlines()]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def result(n):
    return record(f'observation-{n:02d}/result.json')


def allocation(row, api, mib, *, denied=False):
    expected = dict(api=api, mib=mib, allocation_error=2 if denied else 0)
    if not denied:
        expected.update(touched_bytes=mib*MIB, released=True)
    assert row == expected, (api, mib, row)


def matrix(number, name, server_limit, restricted):
    run = result(number)['client_runs'][name]
    identity = run['identity']
    assert run['exit'] == 0 and identity['device'] == 'NVIDIA Thor'
    assert (identity['major'], identity['minor'], identity['runtime'], identity['driver']) == (11, 0, 13030, 13020)
    assert lines(f'observation-{number:02d}/{name}.jsonl') == [identity, *run['output']]
    assert identity['mps'] == int(server_limit is not None)
    if server_limit:
        assert identity['pid'] in run['clients'] and len(run['servers']) == 1
        assert run['reported_limit'] == server_limit
    assert len(run['output']) == 18 and {r['api'] for r in run['output']} == ALL_APIS
    for api in ALL_APIS:
        small, large, recovered = [r for r in run['output'] if r['api'] == api]
        allocation(small, api, 32)
        allocation(large, api, 768, denied=restricted and api in DRIVER_APIS)
        allocation(recovered, api, 32)


assert issued['publication_revision'] == summary['registered_revision'] == 774
assert issued['desired'] == 'STOPPED' and summary['model_starts'] == summary['api_requests'] == 0
assert summary['whole_service_physical_limit'] is False and summary['managed_model_qualification'] is False
assert raw['lease-07/exit.json'] == (HERE/'lease.json').read_bytes()
protected = result(1)['protected']
assert len(protected) == issued['protected_files'] == 13
for i in (1, 2, 3, 4, 5, 7, 8):
    v = result(i)
    assert v['protected'] == protected and v['protected_unchanged'] and v['remaining_mps_pids'] == []
    assert v.get('starts', v.get('model_starts')) == 0 and v['registered_revision'] == 774
    if 'registered_primary' in v:
        assert v['registered_primary'] == issued['primary']
    if i != 5:
        assert v['status'] == 'OBSERVED' and v.get('control_exit', v.get('owner_exit')) == 0

for i, entry in enumerate(summary['leases'], 1):
    prefix = f'lease-{i:02d}'
    lease, events = record(prefix+'/exit.json'), lines(prefix+'/events.jsonl')
    expected = 'COMMAND_FAILED' if i == 5 else 'COMPLETED'
    assert lease['status'] == entry['status'] == expected and entry['id'] == i
    assert lease['compute_backend'] == 'nvml' and lease['child_returncode'] == int(i == 5)
    nw = lease['nvml_session']
    assert nw['status'] == 'OK' and nw['worker_reaped'] and nw['completed_queries'] == entry['completed_nvml_queries'] > 0
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert not any(e.get('conflicts') for e in events)
    assert round(events[-1]['monotonic'] - events[0]['monotonic'], 3) == entry['seconds']
    assert all(row['status'] == 'OK' for row in lines(prefix+'/nvml-queries.jsonl'))
assert len(summary['leases']) == 8 and round(sum(e['seconds'] for e in summary['leases']), 3) == summary['total_lease_seconds']

for i, name, probe in [(1, 'stage', 'probe'), (2, 'composition', 'combined'),
                        (3, 'visibility', 'visible'), (4, 'client_request', 'probe'), (8, 'owned', 'visible')]:
    v, binary = result(i), summary['probe_binaries'][probe]
    assert sha(raw['reproduce/'+probe+'.cpp']) == binary['source']
    assert v['binary_sha256'] == binary['actual'] == binary['rebuilt']
    assert v.get('source_sha256', v.get('runtime_source_sha256')) == sha(raw['reproduce/'+name+'.py'])

for n in (1, 4):
    matrix(n, 'limited', '512M', True)
    matrix(n, 'relaxed', '2G', False)
    matrix(n, 'absent', None, False)
matrix(4, 'client-request', '2G', True)
assert result(4)['client_runs']['client-request']['servers'] == result(4)['client_runs']['relaxed']['servers']
pair = result(1)['client_runs']
simultaneous = set(result(1)['simultaneous_client_pids'])
assert simultaneous == {pair[k]['identity']['pid'] for k in ('parallel-a', 'parallel-b')} and len(simultaneous) == 2
for k in ('parallel-a', 'parallel-b'):
    assert pair[k]['reported_limit'] == '512M' and pair[k]['output'][0] == {'holding_mib': 320}
    allocation(pair[k]['output'][1], 'runtime', 320)
assert pair['parallel-a']['servers'] == pair['parallel-b']['servers']
memory = [result(3)['client_runs'][k]['output'][0] for k in ('limited', 'relaxed', 'absent')]
assert all(r['runtime_total'] == r['driver_total'] == r['properties_total'] == memory[0]['runtime_total'] for r in memory)
assert 0 < memory[0]['free'] < 512*MIB < memory[1]['free'] < 2048*MIB < memory[2]['free']

servers = set()
for cap in (512, 2048):
    folder = f'observation-02/{cap}'
    domain = record(folder+'/cases.json')
    root = result(2)['runs'][str(cap)]
    assert root['removed'] and root['setup_exit'] == 0 and root['cgroup'] == domain['record']['root']
    assert domain['record']['runtime_uid'] > 0
    for name, case in domain['cases'].items():
        servers.add(case['server'])
        assert lines(f'{folder}/{name}.jsonl') == [case['identity'], *case['output']]
        assert case['clients'] == [case['identity']['pid']] and case['identity']['mps'] == 1 and case['mps_limit'] == '512M'
        assert case['limits'] == {'memory.high': cap*MIB, 'memory.max': cap*MIB,
                                  'memory.swap.max': 0, 'memory.oom.group': 1} and case['service_empty']
        before, after = case['baseline']['events'], case['after_events']
        killed = name in ('pinned', 'anonymous') and cap == 512
        assert case['kernel_oom'] is killed and kernel_oom(before, after, case['exit']) is killed
        if not killed:
            assert case['exit'] == 0 and before['oom_kill'] == after['oom_kill']
        output = case['output']
        if name == 'pair':
            assert output[0] == dict(device_bytes=320*MIB, anonymous_bytes=320*MIB, device_edge=90, host_edge=165)
            assert len(case['held']) == 2 and all(0 < s['current_bytes'] < cap*MIB for s in case['held'])
            assert output[1] == {'both_released':True}
            allocation(output[2], 'runtime', 32)
            continue
        api = 'runtime' if name == 'runtime-after' else name
        allocation(output[0], api, 32)
        assert output[1] == {'about_to_allocate_mib':768}
        if killed:
            assert len(output) == 2 and case['exit'] == -9
        else:
            allocation(output[2], api, 768, denied=(api == 'runtime'))
            allocation(output[3], api, 32)
assert len(servers) == 1

gate = result(7)
assert result(5)['binary_sha256'] == summary['first_engine'] != gate['binary_sha256'] == summary['tested_engine']
assert gate['runtime_source_sha256'] == result(5)['runtime_source_sha256'] == sha(raw['reproduce/startup.py'])
trace = raw['observation-06/trace.log']
assert b'__wrap_cudaFree' in trace and b'RequireCleanupSuccess' in trace and b'ChatServer::Start' in trace
assert b'[q4t][cleanup-fatal]' in trace and b'error=100' in trace
assert result(5)['cases']['driver_error']['stderr'] == ''
checked = gate['cases']
assert set(checked) == {'absent_required', 'absent_no_budget', 'unselected_direct', 'driver_error', 'attached_required'}
assert all(c['exit'] == 1 and not c['state_created'] and not c['stdout'] for c in checked.values())
assert '--require-cuda-mps: CUDA started without MPS' in checked['absent_required']['stderr'] == checked['absent_no_budget']['stderr']
assert '--no-budget' in checked['absent_no_budget']['args']
assert 'no CUDA-capable device' in checked['driver_error']['stderr']
assert 'Invalid web search deployment policy' in checked['attached_required']['stderr'] == checked['unselected_direct']['stderr']
assert checked['unselected_direct']['args'] == [] and '--require-cuda-mps' in checked['attached_required']['args']
assert [a[0] for a in gate['admin']] == ['get_server_list', 'get_server_list', 'get_client_list '+str(gate['servers'][0]), 'quit']
assert int(gate['admin'][1][1]) == gate['servers'][0] and not gate['admin'][2][1]

owned = result(8)
owner, sibling = owned['owner'], owned['independent_client']['pid']
core, server = owner['client']['pid'], owner['server']
for name, phase in owned['phases'].items():
    others = {sibling} if name == 'same_uid_sibling' else set()
    assert set(phase['pids']) == {core, server, *others} and set(phase['admin_clients']) == {core, *others}
    assert phase['observed'] == dict(conflicts=sorted(others), unconfirmed_compute=[])
    assert phase['client_as_owner'] == dict(conflicts=sorted({server, *others}), unconfirmed_compute=[])
    actors = phase['actors']
    assert actors[str(server)]['ppid'] == owner['control'] and actors[str(owner['control'])]['ppid'] == owner['root']
    assert actors[str(core)]['ppid'] == owner['root'] and actors[str(owner['root'])]['start_ticks'] == owner['start']
    if others:
        assert actors[str(sibling)]['ppid'] == actors[str(owner['root'])]['ppid']
assert len(owned['phases']) == 3 and owned['owner_exit'] == 0

native = raw['build/chat_protocol_sources.json']
assert sha(native) == summary['program_inputs']
assert len(json.loads(native)) >= 1000
assert b'9 tests, 9 passed, 0 failed, 0 skipped' in raw['build/cpu-native.log']
assert b'Ran 19 tests' in raw['build/cpu-python.log'] and raw['build/cpu-python.log'].strip().endswith(b'OK')
print('PASS: 8 Thor leases, 6 allocation paths, 2 cgroups, 5 final serve startup cases, 3 ownership observations, 28 CPU contracts')
