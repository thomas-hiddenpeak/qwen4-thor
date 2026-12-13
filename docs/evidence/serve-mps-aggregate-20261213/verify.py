"""Verify the recorded host, private driver, shared GPU storage and HTTP observations."""
import hashlib
import json
from pathlib import Path
import re
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MIB = 1 << 20
SUMMARY = json.loads((HERE / 'summary.json').read_bytes())
with tarfile.open(HERE / 'runs.tar.gz') as archive:
    RAW = {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(name):
    return json.loads(RAW[name])


def callback(case, pid):
    lines = RAW[f'{case}/callbacks/{pid}.txt'].decode().splitlines()
    assert lines[:2] == ['subscribe 0', f'coverage {pid} 127 0']
    counts = {(scope, name): (int(ok), int(error))
              for scope, name, ok, error in (line.split() for line in lines[2:])}
    assert len(counts) == 127
    return counts


def check_http(case, streamed):
    raw = read(case + '/chat.json')
    choice, = raw['choices']
    assert raw['usage']['completion_tokens'] > 0 and choice['finish_reason'] == 'stop'
    assert choice['message']['content'].strip() == '42'
    if streamed:
        lines = [s[6:] for s in RAW[case + '/sse.txt'].decode().splitlines() if s.startswith('data: ')]
        assert lines[-1] == '[DONE]'
        choices = [c for line in lines[:-1] for c in json.loads(line)['choices']]
        assert ''.join(c['delta'].get('content') or '' for c in choices).strip() == '42'
        assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']


assert SUMMARY['receipts'] == {k: sha(v) for k, v in RAW.items()}
assert not SUMMARY['device_publication'] and not SUMMARY['physical_service_ram_limit_proven']
cases = ['policy-01', 'calibration-01', 'business-01', 'business-02', 'business-final']
assert SUMMARY['completed_leases'] == cases
for case in cases:
    prefix = 'lease-' + case + '/'
    lease = read(prefix + 'exit.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
    assert not lease['performance_acceptance']
    session = lease['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped'] and session['completed_queries'] > 0
    events = [json.loads(line)['event'] for line in RAW[prefix + 'events.jsonl'].splitlines()]
    assert events[0] == 'lease_acquired' and events[-1] == 'lease_released'
    assert set(events) == {'lease_acquired', 'cleanup_capabilities', 'preflight', 'child_started',
                           'monitor', 'lease_released'}
    assert RAW[prefix + 'nvml-queries.jsonl'].strip()
assert (HERE / 'lease.json').read_bytes() == RAW['lease-business-final/exit.json']

policy = read('policy-01/result.json')
assert policy['status'] == 'OBSERVED' and policy['driver_reaped']['kernel_echild']
assert policy['protected_unchanged'] and not policy['remaining_mps']
clients = {c['name']: c for c in policy['clients']}
for explicit in (False, True):
    assert clients[f'next-1-{explicit}']['start']['init'] == 2
    zero = clients[f'next-0-{explicit}']
    assert zero['start']['init'] == 0 and zero['commands'][-1]['mib'] == 64
    assert zero['commands'][-1]['checked'] == zero['commands'][-1]['allocated'] == 0
for cmd in clients['primary']['commands']:
    assert cmd['allocated'] == cmd['checked'] == cmd['released'] == 0 and cmd['first'] == cmd['last'] == 90
assert [x['mib'] for x in clients['primary']['commands']] == [16, 128, 128, 128, 128]
assert [c['reply'] for c in policy['controls'] if c['line'].startswith('get_device_pinned_mem_limit')] == [
    '512M', '1M', '', '256M']

cal = read('calibration-01/result.json')
assert cal['status'] == 'OBSERVED' and cal['drained']['kernel_echild'] and not cal['remaining_mps']
for role, token in [('owner', 82), ('importer', 49)]:
    row = cal['sharing_results'][role]
    assert row['code'] == 0 and row['lines'][0] == f"attributes {row['pid']} 1 1 1"
    kind, size, before, mapped, after, other_byte = row['lines'][1].split()
    assert kind == 'shared' and int(size) == int(before) - int(mapped) == 16 * MIB
    assert before == after and int(other_byte) == token
    counts = callback('calibration-01', row['pid'])
    assert counts['driver', 'cuMemMap'] == (1, 0)
    if role == 'owner':
        assert counts['driver', 'cuMemCreate'] == counts['driver', 'cuMemExportToShareableHandle'] == (1, 0)
    else:
        assert counts['driver', 'cuMemCreate'] == (0, 0)
        assert counts['driver', 'cuMemImportFromShareableHandle'] == (1, 0)
assert callback('calibration-01', cal['clients'][0]['pid'])['runtime', 'cudaMalloc_v3020'] == (1, 0)

post = read('host/post-check.json')
issued = json.loads((HERE.parent / 'serve-assistants-terminal-release-20261213/issued.json').read_bytes())['publication']
assert post['revision'] == issued['publication_revision'] == SUMMARY['registered_revision'] == 774
assert post['desired'] == issued['desired'] == 'STOPPED' and len(post['protected']) == issued['protected_files'] == 13
assert post['lease_reacquired'] and not (post['remaining_mps'] or post['kernel_domains_remaining'] or post['cupti_needed'])
assert post['protected'] == policy['protected']
assert all(post['management_inputs'][path] == sha((ROOT / path).read_bytes())
           for path in post['management_inputs'])

for case in cases[2:]:
    result, biz = read(case + '/result.json'), read(case + '/business.json')
    final = case == 'business-final'
    assert result['status'] == biz['status'] == 'PASS' and result['setup_exit'] == biz['exit'] == 0
    engine = SUMMARY['final_model_build'] if final else SUMMARY['traced_model_build']
    assert result['engine'] == biz['engine'] == engine and (not final or engine == post['engine'])
    assert result['protected'] == post['protected'] and result['protected_unchanged']
    assert result['domain_removed'] and not (result['remaining_mps'] or biz['remaining_mps'])
    assert biz['ports_free'] and biz['drain']['kernel_echild'] and biz['automatic_cleanup']
    assert biz['execution_identity']['pid'] == biz['pid'] and biz['model_starts'] == 1
    assert biz['domain'] == read(case + '/domain.json') and biz['domain']['domain_id'] == result['domain']
    domain = biz['domain']['policy']
    assert domain['swap_max_bytes'] == 0 and domain['oom_group'] and not domain['physical_ram_limit']
    config = read(case + '/config.json')
    later = 256 if case == 'business-02' else 1
    assert config['owned_cuda_mps_next_client_limit_mib'] == biz['later_mib'] == later
    assert config['owned_cuda_mps_limit_mib'] == biz['limit_mib'] == 98304
    assert config['require_cuda_mps'] and config['runtime']['mtp_enabled']
    assert biz['business']['protocol'] == config['protocol_source_sha256']
    assert biz['admin'][:4] == [['get_server_list', str(biz['server'])],
        [f"get_client_list {biz['server']}", str(biz['pid'])],
        [f"get_device_pinned_mem_limit {biz['server']} 0", f'{later}M'],
        ['get_default_device_pinned_mem_limit 0', f'{later}M']]
    obs = biz['observations']
    members = {biz[key] for key in ('pid', 'watcher', 'control', 'server')}
    assert members <= set(obs['ready']['service']['processes'])
    assert set(biz['nvml_pids']) == {biz['pid'], biz['server']}
    assert not any(biz['ownership'].values())
    for sample in obs.values():
        service = sample['service']
        assert service['memory.high'] == 20480 * MIB and service['memory.max'] == 24576 * MIB
        assert service['pids.max'] == 512 and service['events']['oom_kill'] == 0
    assert not obs['stopped']['service']['processes']
    run = SUMMARY['runs'][case]
    assert run['service_memcg_peak_bytes'] == obs['stopped']['service']['memory.peak']
    assert run['cuda_peak_requested_bytes'] == biz['linked_cuda']['after_generation']['q4t_cuda_quota_peak_bytes']
    assert run['answers'] == biz['business']['answers'] == (['42'] if final else ['42', '42'])
    if later == 1:
        assert biz['late_client']['code'] == 0 and biz['late_client']['reply']['init'] == 2
    else:
        peer = biz['concurrent_client']
        assert peer['pid'] in obs['two_clients']['service']['processes']
        assert [f"get_client_list {biz['server']}", f"{biz['pid']}\n{peer['pid']}"] in biz['admin']
        assert peer['mps'] == 1 and peer['bytes'] == peer['before'] - peer['free'] == 64 * MIB
        assert peer['refused'] == 2 and peer['subsequent_mib'] == 1
        assert biz['peer_readback'] == {'first': 113, 'last': 113}
    if final:
        assert not (biz['diagnostic_library_loaded'] or biz['cupti_loaded'])
    else:
        counters = callback(case, biz['pid'])
        for name, n in [('cuMemAlloc_v2', 1626), ('cuMemFree_v2', 1620), ('cuMemAllocAsync', 1124),
                        ('cuMemFreeAsync', 1124), ('cuMemHostAlloc', 3)]:
            assert counters['driver', name] == (n, 0)
        imports = [v for (_, name), v in counters.items() if 'Import' in name or name == 'cuMemCreate']
        assert imports and all(v == (0, 0) for v in imports)
    mem = [line for line in RAW[case + '/model.log'].splitlines() if line.startswith(b'[q4t][mem]')]
    assert len(mem) == len(run['answers'])
    for line in mem:
        assert b'dev_used_gb=' not in line and b'cuda_memory_scope=mps_client' in line
        fields = re.search(rb'cuda_free_bytes=(\d+) cuda_total_bytes=(\d+)', line)
        assert fields and 0 < int(fields[1]) < int(fields[2])
    check_http(case, not final)
assert SUMMARY['models_started'] == len(SUMMARY['runs']) == 3
assert SUMMARY['generation_requests'] == sum(len(r['answers']) for r in SUMMARY['runs'].values()) == 5
assert b'dev_used_gb=114.648' in RAW['prior/model-memory-lines.log']
prior_archive = HERE.parent / 'serve-owned-mps-20261213/runs.tar.gz'
assert sha(prior_archive.read_bytes()) == SUMMARY['prior_archive_sha256']
with tarfile.open(prior_archive) as archive:
    old_log = archive.extractfile('owned-03/killed/model.log').read()
    assert sha(old_log) == SUMMARY['prior_model_log_sha256']
    assert RAW['prior/model-memory-lines.log'] == b''.join(
        line for line in old_log.splitlines(keepends=True) if line.startswith(b'[q4t][mem] '))
    assert archive.extractfile('owned-03/killed/config.json').read() == RAW['prior/config.json']
schema = read('host/schema.json')
assert all(schema[name] == 'valid' for name in [*cases[2:], 'prior-config'])
assert 'managed_handoff' in schema['prior-failure'] and schema['invalid-handoff']['keyword'] == 'const'
assert schema['boolean']['keyword'] == 'type' and schema['zero']['keyword'] == 'minimum'
assert schema['too-large']['keyword'] == 'maximum'
assert all(schema[key]['keyword'] == 'dependentRequired' for key in ('model-limit-absent', 'observation-absent'))
assert read('host/inventory.log')['errors'] == []
assert b'12 tests, 12 passed, 0 failed, 0 skipped' in RAW['host/native-release.log']
for log, count in [('cpu-mps-release', 9), ('cpu-capacity', 12), ('cpu-profile', 10)]:
    text = RAW['host/' + log + '.log'].decode().rstrip()
    assert f'Ran {count} tests' in text and text.endswith('OK')
print('Verified 5 completed leases, 3 model starts, 5 generations, shared backing, cleanup and 43 CPU contracts.')
