"""Replay the isolated importer, native answers and original cancellation streams offline."""
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
DRIVER = 'build/serve-mps-client-lifetime-20261214/'
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.examples import chat_client
from tools.serve_cuda_quota_integration.vmm_service import validate


def load(path):
    return json.loads((HERE / path).read_bytes())


def read_inputs(audit):
    with tarfile.open(HERE / 'runs.tar.gz') as tar:
        raw = {entry.name: tar.extractfile(entry).read() for entry in tar if entry.isfile()}
        assert len(raw) == len(tar.getmembers())
    assert {k: sha256(v).hexdigest() for k, v in raw.items()} == audit['artifact_sha256']
    assert raw[DRIVER + 'base.txt'].decode().strip() == audit['source_base']
    assert raw['lease/exit.json'] == (HERE / 'lease.json').read_bytes()
    receipt = load('lease.json')
    assert receipt['status'] == 'COMPLETED' and receipt['child_returncode'] == 0
    assert receipt['compute_backend'] == 'nvml' and receipt['lease_inherited_by_child']
    events = [json.loads(line) for line in raw['lease/events.jsonl'].splitlines()]
    samples = [json.loads(line) for line in raw['lease/nvml-queries.jsonl'].splitlines()]
    verify_lease_samples(receipt, samples)
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] <= 360
    polls = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(samples) == len(polls) == 53 and not samples[0]['pids']
    assert not any(e['conflicts'] or e.get('unreadable_processes') for e in polls)
    return raw, [(e['monotonic'], s) for e, s in zip(polls, samples, strict=True)]


def measure(case, service, samples, previous):
    plan, clients = case['plan'], case['clients']
    model, server = service['pid'], service['server']
    owner, importer = clients['owner'], clients['consumer']
    consumer = importer['pid']
    assert case['before'] == case['after'] == [str(model)]
    assert sorted(case['joined']) == sorted(map(str, [model, consumer]))
    assert case['business'] == service['calls'][plan]
    for mode, participant in enumerate([owner, importer]):
        assert participant['exit'] == 0
        assert participant['ready'].split()[:3] == ['ready', str(participant['pid']), str(mode)]
    validate(plan, importer['ready'], owner['reply'], importer['reply'])
    base = {server, model, owner['pid']}
    assert len(base | {consumer}) == 4
    amounts = {}
    for step, cp in zip(('baseline', 'held', 'reaped'), case['checkpoints'], strict=True):
        assert cp['label'] == step and cp['health'] == service['final']
        assert previous < cp['begin'] < cp['end']
        previous = cp['end']
        rows = [{p['pid']: p['used_bytes'] for p in sample['process_memory']}
                for at, sample in samples if cp['begin'] < at - sample['seconds'] <= at < cp['end']]
        assert rows and all(set(row) == (base if step == 'reaped' else base | {consumer})
                            for row in rows)
        if step != 'reaped':
            values = {row[consumer] for row in rows}
            assert len(values) == 1
            amounts[step] = values.pop()
    delta = amounts['held'] - amounts['baseline']
    assert delta == (128 << 20 if plan == 'refuse' else 0)
    return previous, delta


def verify_control(raw, row, language):
    assert row['language'] == language
    control = row['control']
    if language == 'node':
        assert control['version'] == '7.47.0'
    assert control['rejected'] == {'status': 404, 'code': 'request_not_found'}
    assert control['ack'] == {'cancel_requested': True} and control['ack']['cancel_requested'] is True
    wire = raw['attempt/' + language + '.sse']
    assert b'cancel_token' not in wire
    frames = [line.removeprefix(b'data: ') for line in wire.splitlines() if line]
    assert frames.pop() == b'[DONE]' and len(frames) == row['events'] >= 2
    events = [json.loads(frame) for frame in frames]
    assert events[-1]['error']['code'] == 'explicit_cancel'
    assert all(not e.get('usage') and not any(c.get('finish_reason') for c in e.get('choices', []))
               for e in events)
    assert all(e['id'] == row['request_id'] and 'error' not in e for e in events[:-1])
    assert any(c['delta'].get('content') for e in events[:-1] for c in e['choices'])


def verify_business(raw, service):
    calls = service['calls']
    assert set(calls) == {'refuse', 'guard', 'small', 'final'}
    for label, key, read in [('held', 'refuse', chat_client.read_json),
                             ('final', 'final', chat_client.read_sse)]:
        completion = read(io.BytesIO(raw['attempt/' + label + '.wire']))
        assert completion.id == calls[key]['id'] and completion.finish_reason == 'stop'
        assert calls[key]['answer'] == completion.message['content'].strip() == '42'
    verify_control(raw, calls['guard'], 'python')
    verify_control(raw, calls['small'], 'node')
    assert len({row.get('request_id', row.get('id')) for row in calls.values()}) == 4

def main():
    audit = load('audit.json')
    raw, samples = read_inputs(audit)
    result, service, config, domain = [
        json.loads(raw[f'attempt/{name}.json'])
        for name in ('result', 'business', 'config', 'domain')]
    assert result['driver_sha256'] == sha256(raw[DRIVER + 'accept.py']).hexdigest()
    assert result['status'] == service['status'] == 'PASS'
    assert result['setup_exit'] == service['exit'] == 0 and service['model_starts'] == 1
    assert audit['registered_revision'] == load(ISSUED / 'issued.json')['publication']['publication_revision'] == 782
    assert result['engine'] == service['engine'] == load(ISSUED / 'registration/packages.json')['primary']['binary']
    assert result['protected_unchanged'] and audit['lease_reacquired'] and not audit['controller_pids']
    assert result['protected'] == audit['protected_sha256'] and len(result['protected']) == 13
    assert result['domain_removed'] and not result['remaining_mps'] and not service['remaining_mps']
    assert service['automatic_cleanup'] and service['ports_free'] and service['drain']['kernel_echild']
    assert service['drain']['root'] == service['execution_identity']
    assert service['execution_identity']['pid'] == service['pid']
    assert not any(service['ownership'].values()) and service['drain']['root_exit_code'] == 0
    assert service['final'] == dict(model_pid=service['pid'], server=service['server'], status=200)
    assert domain == service['domain'] and result['domain'] == domain['domain_id']
    policy = domain['policy']
    assert not policy['physical_ram_limit'] and policy['swap_max_bytes'] == 0
    assert policy['service'] == dict(memory_high_bytes=20 << 30, memory_max_bytes=24 << 30, pids_max=512)
    assert config['require_cuda_mps'] and config['runtime']['mtp_enabled']
    assert service['limit_mib'] == config['owned_cuda_mps_limit_mib'] == 98304
    assert service['later_mib'] == config['owned_cuda_mps_next_client_limit_mib'] == 256
    assert [f"get_device_pinned_mem_limit {service['server']} 0", '256M'] in service['admin']
    for path, digest in service['management'].items():
        assert sha256((ROOT / path).read_bytes()).hexdigest() == digest
    for key, snap in service['observations'].items():
        group = snap['service']
        assert not any(group['events'].values()) and not group['memory.swap.current']
        if key in ('idle', 'stopped'):
            assert not group['processes']
        else:
            assert {service['pid'], service['server'], service['control']} <= set(group['processes'])
    prior, pids, usage = 0, set(), {}
    for plan in ('refuse', 'guard', 'small'):
        case = json.loads(raw['attempt/' + plan + '.json'])
        assert case['plan'] == plan
        for role, client in case['clients'].items():
            assert client['pid'] not in pids and not raw[f'attempt/{plan}-{role}.stderr']
            pids.add(client['pid'])
        prior, usage[plan] = measure(case, service, samples, prior)
    verify_business(raw, service)
    print('Thor rev782. Isolated importer NVML deltas in bytes', usage)
    print('Four native requests, two credential pairs, original streams and cleanup verified.')


if __name__ == '__main__':
    main()
