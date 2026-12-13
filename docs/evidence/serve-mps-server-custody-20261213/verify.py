"""Replay the targeted receipts without access to a GPU, package or credentials."""
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
MIB = 1 << 20
summary = json.loads((HERE / 'summary.json').read_bytes())
with tarfile.open(HERE / 'runs.tar.gz') as archive:
    raw = {item.name: archive.extractfile(item).read() for item in archive if item.isfile()}


def read(name):
    return json.loads(raw[name])


def completion(name, *, stream=False):
    if not stream:
        row = read(name)
        choice, = row['choices']
        assert row['usage']['completion_tokens'] > 0 and choice['finish_reason'] == 'stop'
        return choice['message']['content'].strip()
    frames = [line[6:] for line in raw[name].decode().splitlines() if line.startswith('data: ')]
    assert frames[-1] == '[DONE]'
    choices = [choice for frame in frames[:-1] for choice in json.loads(frame)['choices']]
    assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']
    return ''.join(c['delta'].get('content') or '' for c in choices).strip()


def observed(run):
    return read(run + '/result.json')


def event(row, name):
    entry, = [e for e in row['events'] if e['name'] == name]
    return entry


assert summary['archive_sha256'] == hashlib.sha256((HERE/'runs.tar.gz').read_bytes()).hexdigest()
assert summary['observer_source'] == hashlib.sha256(raw['drivers/observer.cpp']).hexdigest()
final = summary['state']
assert final['desired'] == 'STOPPED' and final['revision'] == 774
assert len(final['protected']) == 13 and final['lock_available'] and final['remaining_mps'] == []
assert not summary['whole_service_physical_limit']
setup_errors = {'samples-01', 'samples-02'}
successful = {'samples-03', 'loss-01', 'loss-02', 'managed-01', 'combined', 'recovery-01'}
for case in sorted(successful | setup_errors):
    lease = read('lease-' + case + '/exit.json')
    assert lease['status'] == ('COMMAND_FAILED' if case in setup_errors else 'COMPLETED')
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    nvml = lease['nvml_session']
    assert nvml['status'] == 'OK' and nvml['worker_reaped']
    assert nvml['completed_queries'] == nvml['queries'] >= 1
    stage = observed(case)
    assert stage['protected_unchanged'] and stage['protected'] == final['protected']
    assert stage['remaining_mps'] == []
    if case in setup_errors:
        assert 'BrokenPipeError' in raw[f'{case}/pair/setup.log'].decode()
assert json.loads((HERE/'lease.json').read_bytes()) == read('lease-recovery-01/exit.json')

platform = read('platform.json')
assert platform['sdk'] == '13.3.0' and platform['kernel'].endswith('-tegra')
assert not any(platform['nvml_symbols'][f'nvmlDevice{action}MemoryLimits_v1'] for action in ('Get', 'Set'))
samples = read('samples-03/pair/samples.json')
assert samples['status'] == 'OBSERVED' and samples['drain']['kernel_echild']
observer = samples['observer']['pid']
assert samples['observer']['mps'] == 0
stages = samples['stages']


def used(sample, pid):
    assert sample['compute']['rc'] == 0
    row, = [v for v in sample['compute']['entries'] if v['pid'] == pid]
    assert type(row['used']) is int and row['used'] >= 0
    return row['used']


assert samples['admin'][0] == ['get_server_list', '']
assert [s['limit_mib'] for s in samples['servers']] == [1, 512]
for server in samples['servers']:
    pid, limit = server['pid'], server['limit_mib']
    assert samples['admin'].count([f'get_client_list {pid}', '']) == 2
    assert [f'get_device_pinned_mem_limit {pid} 0', f'{limit}M'] in samples['admin']
    for row in stages['idle_'+str(limit)]:
        assert len(stages['idle_'+str(limit)]) == 3 and pid in row['cgroups']['service']['procs']
        assert observer in row['cgroups']['outer']['procs'] and row['mps_processes'] == {'rc': 0, 'entries': []}
        assert used(row, pid) == 47984640 and row['nvml_mem_rc'] == 3
    assert all(pid not in [p['pid'] for p in row['compute']['entries']] for row in stages['stopped_'+str(limit)])
reference = used(stages['control_only'][1], observer)
for row in stages['gpu_held']:
    assert row['gpu_bytes'] == 128*MIB and used(row, observer) - reference == 128*MIB
for row in stages['cpu_held']:
    assert row['cpu_bytes'] == 128*MIB and used(row, observer) == reference
    assert row['cgroups']['outer']['memory.current'] > stages['control_only'][1]['cgroups']['outer']['memory.current'] + 120*MIB
for name in ('gpu_released', 'cpu_released'):
    assert all(used(row, observer) == reference for row in stages[name])
assert summary['private_server_process_bytes'] == [47984640]*6

assert len(read('baseline-capacity.json')) == 8
assert all(v['error'] == 'invalid capacity configuration' for v in read('baseline-capacity.json'))
small, large = (observed('managed-01/'+str(n)) for n in (8192, 98304))
for n, row in [(8192, small), (98304, large)]:
    command = row['command']
    assert row['selected']['cuda_allocation_limit_mib'] == n and command.count('--cuda-allocation-limit-mib') == 1
    assert command[command.index('--cuda-allocation-limit-mib')+1] == str(n)
    assert '--owned-cuda-mps-limit-mib' not in command and row['ports_free'] and row['drain']['kernel_echild']
assert not small['ready'] and small['exit'] == 1 and len(small['business']) == 0
assert any('cuda_allocation_limit_exceeded plan_bytes=85541278088' in text for text in small['error'])
assert all(q['peak_bytes'] == 0 for q in small['quota']) and small['startup'][0]['allocated'] == 0
assert large['ready'] and large['exit'] == 0 and large['business'] == ['42', '42']
quota = read('managed-01/98304/config.json')['cuda_allocation_quota']
assert quota['effective_limit_bytes'] == 98304*MIB and quota['requested_mib'] == 98304 and quota['enabled']
assert quota['physical_ram_limit'] is False and quota['source'] == 'cli'
assert read('managed-01/98304/capacity.json')['cuda_allocation_limit_mib'] == 98304

base, fixed = observed('loss-01'), observed('loss-02')
assert base['engine'] == summary['primary_engine_before'] and fixed['engine'] == summary['primary_engine_after']
assert base['engine'] != fixed['engine']
for stage in (base, fixed):
    assert stage['private_removed'] and stage['ports_free'] and stage['drain']['kernel_echild']
    assert stage['server']['ppid'] == stage['control']['pid'] and stage['control']['ppid'] == stage['owner']['pid']
assert [e['status'] for e in base['events'] if e['name'] == 'readiness_after_death'] == [200]*4
assert event(base, 'after')['error'] == 'RemoteDisconnected' and base['exit'] == 1
assert [e['status'] for e in fixed['events'] if e['name'] == 'readiness_after_death'] == [503]*3
health = event(fixed, 'health_after_death')
assert health['health'] == 503 and health['live'] == 200 and health['kind'] == 'CUDA_CONTEXT'
assert set(health['metrics']) == {'q4t_ready 0', 'q4t_gpu_healthy 0'}
assert event(fixed, 'after')['status'] == 503 and read('loss-02/after.json')['error']['code'] == 'gpu_unhealthy'
assert event(fixed, 'before_harness_stop')['model_exit'] is None
assert read('combined/config.json')['owned_cuda_mps_limit_mib'] == 98304
assert read('combined/config.json')['cuda_allocation_quota']['effective_limit_bytes'] == 98304*MIB
assert observed('combined')['engine'] == fixed['engine'] and observed('combined')['exit'] == 0

rec, probe, sealed = observed('recovery-01'), read('recovery-01/probe-witness.json'), read('local-bundle.json')
assert rec['status'] == 'OBSERVED' and rec['qualification'] == sealed and sealed['verified']
assert sealed['engine'] == fixed['engine'] and sealed['mode'] == 'local-single-profile'
on, off = rec['ledger_ready'], rec['ledger_stopped']
assert rec['first_reclaimed'] and rec['first']['model']['pid'] != rec['second']['model']['pid']
assert rec['first']['server']['pid'] != rec['second']['server']['pid'] and rec['first']['private'] != rec['second']['private']
assert on['generations'] == off['generations'] == {'controller': 1, 'gateway': 1, 'model': 2}
assert on['desired'] == 'RUNNING' and off['desired'] == 'STOPPED' and not any(off['active'].values())
assert len(on['attempts']['model']) == len(off['attempts']['model']) == 1 and len(on['failures']) == 1
assert on['quarantine'] is None and off['quarantine'] is None
assert probe['model_generation'] == 2 and probe['probe_used_for_generation'] == 1 and not probe['cold_probe_used']
assert probe['model_pid'] == rec['second']['model']['pid'] and not probe['business_ready']
ready = [v['status'] for v in rec['transitions'] if v['status'].get('business_ready')]
assert {v['model_generation'] for v in ready} == {1, 2}
for role in ('guardian_pid', 'controller_pid', 'gateway_pid'):
    assert len({v[role] for v in ready}) == 1 and ready[-1][role] == probe[role]
assert rec['drain']['kernel_echild'] and rec['ports_free'] and rec['exit'] == 0
assert 0 < summary['model_recovery_seconds'] == rec['ready_recovery_seconds'] < 240

chats = [('managed-01/98304/chat.json', False), ('managed-01/98304/sse.txt', True),
         ('loss-01/before.json', False), ('loss-02/before.json', False), ('loss-02/control_paused.json', False),
         ('combined/chat.json', False), ('combined/sse.txt', True), ('recovery-01/before.json', False),
         ('recovery-01/recovered_json.json', False), ('recovery-01/recovered_sse.txt', True)]
assert len(chats) == summary['successful_chats'] == 10
assert all(completion(name, stream=sse) == '42' for name, sse in chats)
assert summary['model_attempts'] == len(observed('managed-01')['runs']) + 3 + on['generations']['model']
assert summary['ready_instances'] == summary['model_attempts'] - 1
assert b'Ran 40 tests' in raw['cpu/cpu-current.log'] and raw['cpu/cpu-current.log'].rstrip().endswith(b'OK')
assert b'3 tests, 3 passed, 0 failed, 0 skipped' in raw['cpu/binding-cpu.log']
print('Verified source-bound quotas, 6 completed leases, server attribution, exact pidfd fault isolation, 1 native Guardian recovery and 10 Chat completions.')
