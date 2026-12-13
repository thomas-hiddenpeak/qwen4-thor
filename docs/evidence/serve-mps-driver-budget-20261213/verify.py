"""Replay the actual MPS, kernel, eager reservation and public Chat observations."""
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
MIB = 1 << 20
summary = json.loads((HERE / 'summary.json').read_bytes())
with tarfile.open(HERE / 'runs.tar.gz') as archive:
    raw = {f.name: archive.extractfile(f).read() for f in archive if f.isfile()}


def read(name):
    return json.loads(raw[name])


def sha(data):
    return hashlib.sha256(data).hexdigest()


assert summary['receipts'] == {k: sha(v) for k, v in raw.items()}
assert not summary['service_physical_ram_limit'] and not summary['device_publication']
post = read('host/post-check.json')
issued = json.loads((HERE.parent / 'serve-assistants-terminal-release-20261213/issued.json').read_bytes())['publication']
assert post['revision'] == issued['publication_revision'] == summary['registered_revision'] == 774
assert post['desired'] == issued['desired'] == 'STOPPED' and post['lock_reacquired'] and not post['remaining_mps']
assert len(post['protected']) == issued['protected_files'] == summary['protected_files'] == 13
cases = ['domains-01', 'domains-02', 'baseline', 'candidate', 'modules']
assert summary['completed_leases'] == cases
for case in cases:
    prefix = 'lease-' + case + '/'
    lease = read(prefix + 'exit.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    nvml = lease['nvml_session']
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and nvml['completed_queries'] > 0
    events = [json.loads(line)['event'] for line in raw[prefix + 'events.jsonl'].splitlines()]
    assert events[0] == 'lease_acquired' and events[-1] == 'lease_released'
    assert set(events) == {'preflight', 'lease_acquired', 'child_started', 'cleanup_capabilities', 'monitor', 'lease_released'}
    assert raw[prefix + 'nvml-queries.jsonl'].strip()
    row = read(case + '/result.json')
    assert row['registered'] == 774 and row['status'] == 'OBSERVED'
    assert row['protected_unchanged'] and row['protected'] == post['protected'] and not row['remaining_mps']
assert (HERE / 'lease.json').read_bytes() == raw['lease-candidate/exit.json']

removed = []
for base, modes, probe, driver in [
        ('domains-01', ('separate', 'tight'), 'contexts288.cpp', 'domain01.py'),
        ('domains-02', ('pair', 'pressure'), 'contexts.cpp', 'domain.py')]:
    top = read(base + '/result.json')
    assert top['source'] == sha(raw['driver/' + probe]) and top['driver'] == sha(raw['driver/' + driver])
    assert [r['mode'] for r in top['runs']] == list(modes)
    for run in top['runs']:
        mode = run['mode']
        desc = read(f'{base}/{mode}/domain.json')
        obs = read(f'{base}/{mode}/observation.json')
        assert run['code'] == 0 and run['domain_removed'] and desc == obs['domain']
        assert desc['domain_id'] == run['domain'] and not desc['policy']['physical_ram_limit']
        removed.append(desc['root'])
        snapshots = obs['observations']
        end = snapshots['stopped']
        assert obs['drain']['kernel_echild'] and not obs['remaining_mps'] and not end['service']['procs']
        assert end['outer']['events']['oom_kill'] == 0
        ctrl = obs['control']['pid']
        assert ctrl in snapshots['control_only']['service']['procs']
        if mode == 'pressure':
            assert obs['outcome'] == 'driver_host_oom' and end['service']['memory.max'] == 32 * MIB
            assert obs['ballast']['size'] == 20 * MIB and obs['ballast_exit'] == -9
            assert {ctrl, obs['ballast']['pid']} <= set(snapshots['driver_with_ballast']['service']['procs'])
            assert snapshots['driver_with_ballast']['service']['events']['oom_kill'] == 0
            assert end['service']['events']['oom_kill'] >= 2 and end['service']['events']['oom_group_kill'] == 1
            assert obs['drain']['root_exit_code'] == -9 and obs['drain']['reaped']
            assert all(p['exit_code'] == -9 for p in obs['drain']['reaped'])
            assert ['start_server -uid ' + str(desc['runtime_uid']), ''] in obs['admin']
            continue
        server = obs['server']
        assert {ctrl, server} <= set(snapshots['server_idle']['service']['procs'])
        assert obs['server_host']['exe'].endswith('/nvidia-cuda-mps-server')
        assert obs['server_host']['group'].endswith('/service') and end['service']['events']['oom_kill'] == 0
        assert ['get_client_list ' + str(server), ''] in obs['admin']
        idle = snapshots['server_idle']['service']
        assert idle['stats']['anon'] > 10 * MIB and idle['stats']['shmem'] > 10 * MIB
        assert 27 * MIB < idle['memory.current'] <= 32 * MIB
        if mode == 'tight':
            assert obs['outcome'] == 'idle_server_started' and idle['memory.max'] == 32 * MIB
            continue
        assert obs['outcome'] == 'observed_contexts' and idle['memory.max'] == 512 * MIB
        assert [c['case'] for c in obs['clients']] == ['open', 'sealed']
        for cli in obs['clients']:
            name, pid = cli['case'], cli['pid']
            assert cli['exit'] == 0 and cli['members'] == cli['members_with_second'] == [str(pid)]
            assert pid in snapshots[name + '_primary']['outer']['procs'] and cli['host']['group'].endswith('/outer')
            later = 512 if name == 'open' else 1
            assert [f'get_device_pinned_mem_limit {server} 0', f'{later}M'] in obs['admin']
            create, first, second, *rest = cli['commands']
            assert create['op'] == 'create' and create['rc'] == 0 and create['context'] != cli['start']['context']
            assert cli['start']['free'] - create['free'] == summary['context_debit_bytes'] == 156572624
            assert first['context'] == cli['start']['context'] and second['context'] == create['context']
            assert second['op'] == 'second' and second['rc'] == 2
            if mode == 'pair':
                assert first['rc'] == 0 and first['first_bytes'] == 128 * MIB
                assert create['free'] - first['free'] == 128 * MIB and second['free'] == first['free']
                assert [r['op'] for r in rest[:3]] == ['check_first', 'free_first', 'second']
                assert rest[1]['free'] == create['free'] and rest[2]['rc'] == 0 and rest[2]['second_bytes'] == 128 * MIB
            else:
                assert first['rc'] == 2 and first['free'] == create['free']
            assert [r['op'] for r in rest[-4:]] == ['destroy', 'small', 'check_first', 'free_first']
            assert rest[-4]['free'] == rest[-1]['free'] == cli['start']['free']
            assert all(r['rc'] == 0 for r in rest[-4:]) and rest[-3]['first_bytes'] == 16 * MIB
assert sorted(removed) == sorted(post['removed_domains'])

modules = read('modules/result.json')
assert modules['model_starts'] == 0 and modules['drain']['kernel_echild']
for name, digest in modules['inputs'].items():
    if 'driver/' + name in raw:
        assert sha(raw['driver/' + name]) == digest
assert {(r['limit_mib'], r['mode']) for r in modules['cases']} == {
    (limit, mode) for limit in (256, 512) for mode in ('EAGER', 'LAZY')}
for case in modules['cases']:
    limit, mode = case['limit_mib'], case['mode']
    assert case['readback'] == f'{limit}M' and case['exit'] == 0
    start, *loads = [json.loads(line) for line in raw[f'modules/{limit}-{mode}.out'].splitlines()]
    assert start == dict(pid=case['pid'], mps=1, mode=mode)
    assert [v['expected'] for v in loads] == [32 * MIB, 288 * MIB, 32 * MIB]
    for load in loads:
        assert load['before'] == load['after_unload']
        if limit == 256 and load['expected'] == 288 * MIB:
            assert load['phase'] == 'load' and load['rc'] == load['load'] == 2 and load['kernel'] == -1
        else:
            assert load['phase'] == 'complete' and load['rc'] == load['load'] == load['kernel'] == load['unload'] == 0
            assert load['before'] - load['after_compute'] == load['expected'] == load['bytes']
            assert [load[k] for k in ('first', 'middle', 'last')] == [49, 82, 113]

runs = ['baseline/reject-8192', 'candidate/reject-mps-8192', 'candidate/reject-quota-98304', 'candidate/ready-98304']
prior = json.loads((HERE.parent / 'serve-mps-aggregate-20261213/summary.json').read_bytes())
assert summary['baseline_engine'] == prior['final_model_build']
assert summary['tested_engine'] == post['final_engine'] != summary['baseline_engine']
plan_ids, ready, chats = set(), 0, 0
for idx, run in enumerate(runs):
    native = read(run + '/result.json')
    assert native['status'] == 'OBSERVED' and native['ports_free'] and not native['remaining_mps'] and native['drain']['kernel_echild']
    assert native['engine'] == summary['baseline_engine' if idx == 0 else 'tested_engine']
    joined_log = raw[run + '/model.log'].decode().splitlines()
    reserve = [json.loads(l.split('] ', 1)[1]) for l in joined_log if l.startswith('[startup-reservation] {')]
    quota = [json.loads(l.split('] ', 1)[1]) for l in joined_log if l.startswith('[q4t][cuda-quota] {')]
    assert reserve == native['events'] and quota == native['quotas']
    assert all(e['count'] == 1606 and e['device_bytes'] == summary['model_plan_bytes'] for e in reserve)
    plan_ids.update(e['plan_sha256'] for e in reserve)
    assert reserve[-1]['event'] == 'finalized'
    reasons = [l for l in joined_log if l.startswith('serve start failed:')]
    assert reasons == native['reason']
    ready += int(native['ready'])
    chats += native['chat_generations']
    if idx < 3:
        error = ['allocation_failed', 'mps_client_limit_exceeded', 'cuda_allocation_limit_exceeded'][idx]
        assert not native['ready'] and native['exit'] == 1 and error in reasons[0]
        assert [e['event'] for e in reserve] == ['prepare_failed', 'finalized']
        assert all(e['error'] == error and e['allocated'] == e['freed'] == (4 if idx == 0 else 0) for e in reserve)
        assert quota[-1]['peak_bytes'] == (summary['baseline_peak_bytes'] if idx == 0 else 0)
        assert quota[-1]['charged_bytes'] == 0
        if idx > 0:
            assert not any(e['active'] for e in reserve)
            assert 'plan_bytes=85541278088' in reasons[0]
            key = 'mps_client_limit_bytes' if idx == 1 else 'cuda_allocation_limit_bytes'
            assert f'{key}=8589934592' in reasons[0]
    else:
        assert native['ready'] and native['exit'] == 0 and not reasons
        assert all(e['error'] == 'none' for e in reserve) and reserve[-1]['allocated'] == reserve[-1]['freed'] == 1606
        config = read(run + '/config.json')
        assert config['owned_cuda_mps_limit_mib'] == 98304 and config['owned_cuda_mps_next_client_limit_mib'] == 1
        assert config['require_cuda_mps'] and native['business']['protocol'] == config['protocol_source_sha256']
        single = read(run + '/chat.json')
        assert single['usage']['completion_tokens'] > 0
        choice, = single['choices']
        assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
        frames = [l[6:] for l in raw[run + '/sse.txt'].decode().splitlines() if l.startswith('data: ')]
        assert frames[-1] == '[DONE]'
        choices = [c for line in frames[:-1] for c in json.loads(line)['choices']]
        assert ''.join(c['delta'].get('content') or '' for c in choices).strip() == '42'
        assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']
assert len(plan_ids) == 1 and len(runs) == summary['actual_model_start_attempts'] == 4
assert ready == summary['ready_model_processes'] == 1 and chats == summary['public_generations'] == 2
assert summary['baseline_peak_bytes'] == 8502069248 and summary['candidate_rejected_peak_bytes'] == 0
assert sum(l.startswith(b'PASS ') for l in raw['host/cpu-ledger.log'].splitlines()) == summary['cpu_contracts'] == 26
assert b'PASS startup_owner' in raw['host/cpu-ledger.log'] and read('host/inventory.log')['errors'] == []
print('Verified 5 strict leases, 4 real startup attempts, both early refusals, JSON/SSE, per-PID context and module limits, and isolated host OOM.')
