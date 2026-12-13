"""Replay recorded private-MPS business and fault checks without CUDA."""
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
summary = json.loads((HERE/'summary.json').read_bytes())
with tarfile.open(HERE/'runs.tar.gz') as archive:
    raw = {f.name: archive.extractfile(f).read() for f in archive if f.isfile()}


def sha(value):
    return hashlib.sha256(value).hexdigest()


def read(name):
    return json.loads(raw[name])


def business(path):
    single = read(path+'/chat.json')
    assert len(single['choices']) == 1 and single['usage']['completion_tokens'] > 0
    assert single['choices'][0]['finish_reason'] == 'stop'
    assert single['choices'][0]['message']['content'].strip() == '42'
    frames = [s[6:] for s in raw[path+'/sse.txt'].decode().splitlines() if s.startswith('data: ')]
    assert frames[-1] == '[DONE]'
    choices = [c for line in frames[:-1] for c in json.loads(line)['choices']]
    assert ''.join(c['delta'].get('content') or '' for c in choices).strip() == '42'
    assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']
    config = read(path+'/config.json')
    assert config['require_cuda_mps'] is True and config['runtime']['mtp_enabled'] is True
    return config


assert summary['receipts'] == {p: sha(data) for p, data in raw.items()}
complete = {'model-01', 'owned-02', 'precision-01', 'context-01', 'owned-03', 'handoff-02'}
failed = {'owned-01', 'handoff-01'}
assert set(summary['completed_leases']) == complete and set(summary['failed_leases']) == failed
for case in sorted(complete | failed):
    name = 'lease-'+case
    trace = read(name+'/exit.json')
    assert trace['compute_backend'] == 'nvml' and trace['lease_inherited_by_child']
    assert trace['performance_acceptance'] is False
    assert trace['nvml_session']['status'] == 'OK' and trace['nvml_session']['worker_reaped']
    assert trace['nvml_session']['completed_queries'] > 0
    assert trace['status'] == ('COMPLETED' if case in complete else 'COMMAND_FAILED')
    assert (trace['child_returncode'] == 0) == (case in complete)
    assert raw[name+'/events.jsonl'].strip() and raw[name+'/nvml-queries.jsonl'].strip()
assert (HERE/'lease.json').read_bytes() == raw['lease-owned-03/exit.json']
issued = json.loads((HERE.parent/'serve-assistants-terminal-release-20261213/issued.json').read_bytes())['publication']
assert issued['publication_revision'] == summary['registered_revision'] == 774 and issued['desired'] == 'STOPPED'
prior = read('model-01/result.json')
assert prior['status'] == 'PASS' and prior['engine'] == summary['prior_engine']
assert prior['model_exit'] == 0 and prior['clients'] == [prior['pid']]
assert prior['limit_mib'] == 98304 and prior['drained']['kernel_echild']
assert prior['protected_unchanged'] and prior['ports_free'] and not prior['remaining_mps']
assert 'owned_cuda_mps_limit_mib' not in business('model-01')
assert len(prior['protected']) == issued['protected_files'] == summary['protected_files'] == 13
rejected = read('owned-01/result.json')
assert rejected['status'] == 'FAILED' and rejected['scenarios'][0]['model_starts'] == 0
assert rejected['protected_unchanged'] and rejected['scenarios'][0]['drain']['kernel_echild']
diagnostic = b'serve start failed: Invalid web search deployment policy'
assert diagnostic in raw['owned-01/gated/model.log']
assert b'ERROR private MPS default limit differs' in raw['handoff-01/native.log']
original = read('owned-02/result.json')
fixed = read('owned-03/result.json')
assert original['driver_sha256'] == sha(raw['drivers/owned_path_02.py'])
assert fixed['driver_sha256'] == sha(raw['drivers/owned_path.py'])
assert rejected['driver_sha256'] == sha(raw['drivers/owned_path_initial.py'])
assert prior['stage_sha256'] == sha(raw['drivers/model_path.py'])
assert original['engine_sha256'] == fixed['engine_sha256'] == summary['candidate_engine']
models = requests = 0
for name, record, modes in [('owned-02', original, ['gated', 'normal', 'killed']),
                             ('owned-03', fixed, ['killed'])]:
    assert record['status'] == 'PASS' and not record['remaining_mps']
    assert record['protected_unchanged'] and record['initial_state'] == prior['protected']
    assert [r['mode'] for r in record['scenarios']] == modes
    for row in record['scenarios']:
        mode = row['mode']
        assert row['status'] == 'PASS' and row['service_lease_free'] and row['ports_free']
        assert row['drain']['kernel_echild'] and not row['remaining_mps']
        if mode == 'gated':
            assert row['model_starts'] == 0 and row['exit'] == 1
            assert diagnostic in raw[name+'/gated/model.log']
            continue
        models += row['model_starts']
        config = business(name+'/'+mode)
        requests += len(row['business']['answers'])
        want = 98304 if name == 'owned-02' else 98305
        assert config['owned_cuda_mps_limit_mib'] == row['limit'] == want
        assert config['protocol_source_sha256'] == row['business']['protocol']
        assert row['clients'] == str(row['pid']) and row['effective'] == '96G'
        assert {row['pid'], row['server']} <= set(row['nvml_pids'])
        assert len({row['pid'], row['server'], row['owner'], row['ctrl']}) == 4
        assert row['ownership'] == dict(conflicts=[], unconfirmed_compute=[])
        assert row['private_removed'] and row['exit'] == (0 if mode == 'normal' else -9)
        if mode == 'killed':
            assert row['denied_after_model_death']
assert models == summary['candidate_llm_starts'] == 3
assert requests == summary['candidate_generation_requests'] == 6
assert models+prior['model_starts'] == summary['actual_llm_starts'] == 4
assert requests+len(prior['business']['answers']) == summary['generation_requests'] == 8

precision = read('precision-01/result.json')
for n in (512, 1023, 1024, 1025, 1536, 1984, 2047, 2048, 98304):
    assert precision[str(n)] == ['', f'{n}M' if n < 1024 else f'{n//1024}G']
assert precision['drain']['kernel_echild']
clients = read('context-01/result.json')
assert [c['selected'] for c in clients] == [512, 1025, 1536, 2047, 98304]
for c in clients:
    assert c['client'] == str(c['pid']) and c['server'] != c['client']
    assert c['mps'] == precision[str(c['selected'])][1]
    assert c['total'] > c['free'] > 0
    assert c['free']-clients[0]['free'] == (c['selected']-clients[0]['selected'])*(1 << 20)
handoff = read('handoff-02/result.json')
assert handoff['status'] == 'PASS' and handoff['protected_unchanged'] and not handoff['remaining_mps']
assert handoff['receipt']['pid'] == handoff['drained']['root']['pid'] and handoff['drained']['kernel_echild']
assert handoff['model_starts'] == 0 and handoff['limit_mib'] == 1536 and diagnostic in raw['handoff-02/native.log']
post = read('checks/post-check.json')
assert post == summary['postcheck'] and post['shared_gpu_lock_reacquired'] and not post['remaining_mps']
assert post['management_inputs']['tools/serve_service/owned_mps.py'] != sha(raw['drivers/owned_mps_before_precision.py'])
assert b'10 tests, 10 passed' in raw['checks/cpu-native.log'] and b'1 failed' in raw['checks/cpu-native-initial.log']
for name, count in [('mps-final', 6), ('capacity', 12), ('profile', 10), ('bundle', 45)]:
    log = raw['checks/cpu-'+name+'.log']
    assert f'Ran {count} tests'.encode() in log and log.rstrip().endswith(b'OK')
assert not summary['device_publication'] and not summary['physical_service_ram_limit_proven']
print('PASS: 4 real model starts, 8 generations, private limit, lease handoff and preserved registration')
