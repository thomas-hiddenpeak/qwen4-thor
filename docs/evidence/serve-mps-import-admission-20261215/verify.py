"""Verify concurrent VMM mappings, failed-bootstrap custody and real Chat continuity offline."""
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
DRIVER = 'build/serve-mps-import-admission-20261215/'
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.examples import chat_client
from tools.serve_cuda_quota_integration.vmm_service import validate
from tools.serve_cuda_quota_integration.vmm_admission import check_mapping, CHARGE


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
    assert len(samples) == len(polls) == audit["samples"] and not samples[0]['pids']
    assert not any(e['conflicts'] or e.get('unreadable_processes') for e in polls)
    return raw, [(e['monotonic'], s) for e, s in zip(polls, samples, strict=True)]


def verify_business(raw, service):
    calls = service['calls']
    assert set(calls) == {'held', 'final'}
    for label, key, read in [('held', 'held', chat_client.read_json),
                             ('final', 'final', chat_client.read_sse)]:
        completion = read(io.BytesIO(raw['attempt/' + label + '.wire']))
        assert completion.id == calls[key]['id'] and completion.finish_reason == 'stop'
        assert calls[key]['answer'] == completion.message['content'].strip() == '42'
    assert calls['held']['id'] != calls['final']['id']
    assert not calls['held']['stream'] and calls['final']['stream']


def check_bootstrap(raw, result):
    receipt = json.loads(raw['first/lease/exit.json'])
    assert receipt['status'] == 'COMMAND_FAILED' and receipt['child_returncode'] == 1
    assert receipt['nvml_session']['worker_reaped'] and receipt['nvml_session']['status'] == 'OK'
    assert receipt['nvml_session']['completed_queries'] == 37
    original = json.loads(raw['first/attempt/result.json'])
    service = json.loads(raw['first/attempt/business.json'])
    assert original['protected'] == result['protected'] and original['protected_unchanged']
    assert original['domain_removed'] and not original['remaining_mps'] and original['setup_exit'] == 1
    assert service['drain']['kernel_echild'] and service['exit'] == 0 and service['model_starts'] == 1
    assert not service.get('calls') and b'event=registered' not in raw['first/attempt/model.log']
    assert b'unexpected service membership' in raw['first/attempt/setup.log']
    assert raw['first/build/accept.py'] == raw[DRIVER + 'accept.py']
    assert b'13 state files and MPS teardown OK' in raw[DRIVER + 'bootstrap.log']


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
    check_bootstrap(raw, result)
    assert not raw[DRIVER + 'compile.log']
    for name, cases in [('unit.log', 8), ('legacy.log', 3)]:
        log = raw[DRIVER + name].decode()
        assert f'Ran {cases} tests in ' in log and log.endswith('\nOK\n')
    run = service['mapping_admission']
    assert run['limit'] == 2 * CHARGE == 64 << 20
    assert run['refusal'] == 'insufficient mapping budget'
    assert run['binary'] == audit['probe_binary_sha256'] == raw[DRIVER + 'import.sha256'].decode().strip()
    assert not any('over_limit' in k for k in raw)
    pairs = run['pairs']
    assert set(pairs) == {'one', 'two', 'replacement'}
    pids = set()
    for key, row in pairs.items():
        assert row['id'] == key and row['reserved'] == (CHARGE if key == 'one' else 2 * CHARGE)
        assert row['after_reap'] == (0 if key == 'replacement' else CHARGE)
        clients = row['clients']
        assert set(clients) == {'owner', 'consumer'}
        for role, client in clients.items():
            assert client['pid'] not in pids and client['exit'] == 0
            pids.add(client['pid'])
            assert not raw[f'attempt/{key}-{role}.stderr']
            check_mapping(role, client['pid'], client['ready'], client['mapped'])
        validate('small', clients['consumer']['ready'], clients['owner']['reply'], clients['consumer']['reply'])
    baseline = set(service['observations']['ready']['service']['processes'])
    assert len(pids) == 6 and not baseline & pids
    expected = {'full':['one','two'], 'refused':['one','two'], 'one_reaped':['two'],
                'reused':['two','replacement'], 'two_reaped':['replacement'], 'drained':[]}
    assert [v['tag'] for v in run['observations']] == list(expected)
    seen = set()
    previous = 0
    for row in run['observations']:
        key = row['tag']
        active = expected[key]
        assert previous < row['begin'] < row['end']
        previous = row['end']
        assert row['active'] == active and row['budget'] == CHARGE * len(active)
        assert row['health'] == service['final']
        readers = [pairs[item]['clients']['consumer']['pid'] for item in active]
        assert row['clients'] == [service['pid'], *readers]
        live = {c['pid'] for k in active for c in pairs[k]['clients'].values()}
        assert set(service['observations'][key]['service']['processes']) == baseline | live
        if key in ('full', 'reused', 'drained'):
            matching = [sample for stamp, sample in samples
                        if row['begin'] < stamp - sample['seconds'] <= stamp < row['end']]
            assert matching, key
            for sample in matching:
                measured = {p['pid']: p['used_bytes'] for p in sample['process_memory']}
                assert set(measured) == live | {service['pid'], service['server']}
                assert set(sample['pids']) == set(measured)
                assert all(measured[pid] > 0 for pid in live)
                seen.update(measured)
    assert seen == {service['pid'], service['server']} | pids
    assert {pid for _, r in samples for pid in r['pids']} == seen
    assert len(samples) == 44
    verify_business(raw, service)
    model = raw['attempt/model.log'].decode()
    assert model.count(' event=registered ') == model.count(' outcome=success reason=completed ') == 2
    for claim in service['calls'].values():
        assert model.count('id=' + claim['id'] + ' event=registered ') == 1
    assert 'shutdown complete (0 in-flight remaining)' in model
    print('rev782, 3 private pairs, denial before launch, two overlapping windows, JSON/SSE 42, cleanup OK')


if __name__ == '__main__':
    main()
