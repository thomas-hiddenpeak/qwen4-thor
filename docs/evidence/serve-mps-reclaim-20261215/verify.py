"""Check the live observers, fail-closed cases, exactly one refund and model continuity."""
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-runtime-safety-release-20261215'
DRIVER = 'build/serve-mps-reclaim-20261215/'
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


def main():
    audit = load('audit.json')
    raw, samples = read_inputs(audit)
    result, service, config, domain = [
        json.loads(raw[f'attempt/{name}.json'])
        for name in ('result', 'business', 'config', 'domain')]
    assert result['driver_sha256'] == sha256(raw[DRIVER + 'accept.py']).hexdigest()
    assert result['status'] == service['status'] == 'PASS'
    assert result['setup_exit'] == service['exit'] == 0 and service['model_starts'] == 1
    assert audit['registered_revision'] == load(ISSUED / 'issued.json')['publication']['publication_revision'] == 784
    assert result['engine'] == service['engine'] == load(ISSUED / 'registration/packages.json')['primary']['binary']
    managed = load(ISSUED / 'registration/managed.json')
    assert managed['plan_sha256'] == audit['plan_sha256']
    assert len(audit['remaining_markers']) == 1 and audit['remaining_markers'][0].startswith('policy-')
    assert audit['remaining_markers'][0].endswith('-67108864')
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
    initial = json.loads(raw['initial/exit.json'])
    assert initial['status'] == 'COMMAND_FAILED' and initial['child_returncode'] == 1
    assert not initial.get('lease_inherited_by_child')
    assert b"KeyError: 'Q4T_MANAGED_LEASE_FD'" in raw[DRIVER + 'launch-error.log']
    events = [json.loads(line) for line in raw['initial/events.jsonl'].splitlines()]
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert all(not json.loads(line)['pids'] for line in raw['initial/nvml-queries.jsonl'].splitlines())
    main_events = [json.loads(line) for line in raw['lease/events.jsonl'].splitlines()]
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 6
    assert main_events[-1]['monotonic'] - main_events[0]['monotonic'] <= 354
    assert main_events[0]['monotonic'] > events[-1]['monotonic']
    before = raw[DRIVER + 'before.log'].decode().splitlines()
    after = raw[DRIVER + 'after.log'].decode().splitlines()
    assert before[:3] == after[:3] == ['live 33554432', 'unreaped 33554432', 'last pending 33554432']
    assert before[3:5] == ['reclaimed False duplicate False residual 33554432', 'replacement denied']
    assert before[-1] == 'AssertionError'
    assert after[3:] == ['reclaimed True duplicate False residual 0', 'replacement admitted']
    prior = load(HERE.parent / 'serve-mps-lease-admission-20261215/audit.json')
    assert audit['probe_binary_sha256'] == prior['probe_binary_sha256']
    postcheck = raw[DRIVER + 'postcheck.log'].decode().splitlines()
    frozen = raw[DRIVER + 'frozen'].decode().splitlines()
    assert postcheck == [line.split()[1] + ': OK' for line in frozen]
    assert not raw[DRIVER + 'gpu.log'] and not raw['attempt/setup.log']
    for line in raw[DRIVER + 'frozen'].decode().splitlines():
        expected, path = line.split()
        source = raw[path] if path.startswith(DRIVER) else (ROOT / path).read_bytes()
        assert sha256(source).hexdigest() == expected, path
    for name, cases in [('unit.log', 22), ('legacy.log', 3)]:
        log = raw[DRIVER + name].decode()
        assert f'Ran {cases} tests in ' in log and log.endswith('\nOK\n')
    run = service['mapping_admission']
    assert run['limit'] == 2 * CHARGE == 64 << 20
    assert run['over_limit'] == run['over_limit_after'] == 'insufficient mapping budget'
    primary, peer = run['supervisors']
    assert primary == service['drain']['supervisor']['pid'] and primary != peer
    assert run['peer_refusal'] == dict(refusal=run['over_limit'], held=2 * CHARGE, pid=peer)
    assert run['peer_reaped'] and set(run['ownership']) == {'one', 'two', 'replacement'}
    command = run['peer_command']
    assert command[1] == '-IB' and command[2].endswith('/' + DRIVER + 'peer.py')
    assert service['peer_preflight'] not in (primary, peer)
    owned = run['ownership']
    assert owned['one']['counter'] == owned['replacement']['counter'] != owned['two']['counter']
    assert peer not in service['observations']['stopped']['outer']['processes']
    assert run['binary'] == audit['probe_binary_sha256'] == raw[DRIVER + 'import.sha256'].decode().strip()
    assert not any('over_limit' in k for k in raw)
    pairs = run['pairs']
    assert set(pairs) == {'one', 'two', 'replacement'}
    pids = set()
    for key, row in pairs.items():
        assert row['id'] == key and row['reserved'] == (CHARGE if key == 'one' else 2 * CHARGE)
        if key == 'two':
            assert 'after_reap' not in row
        else:
            assert row['after_reap'] == (0 if key == 'one' else CHARGE)
        owner = run['ownership'][key]
        assert owner['supervisor'] == (peer if key == 'two' else primary)
        assert set(owner['endpoints']) == {'owner', 'consumer'}
        for item in owner['endpoints'].values():
            assert item['parent'] == owner['supervisor'] and owner['counter'] not in item['eventfds']
        clients = row['clients']
        assert set(clients) == {'owner', 'consumer'}
        for role, client in clients.items():
            assert client['pid'] not in pids
            pids.add(client['pid'])
            errors = raw[f'attempt/{key}-{role}.stderr']
            if key == 'two':
                assert errors == b'supervisor release\n' and 'reply' not in client
            else:
                assert not errors and client['exit'] == 0
            check_mapping(role, client['pid'], client['ready'], client['mapped'])
        if key != 'two':
            validate('small', clients['consumer']['ready'], clients['owner']['reply'], clients['consumer']['reply'])
    nonces = {row['reservation'] for row in pairs.values()}
    assert len(nonces) == 3 and all(len(n) == 32 and bytes.fromhex(n) for n in nonces)
    recovery = run['recovery']
    assert recovery['exit'] == -9
    for stage in ('live', 'zombie', 'partial'):
        assert recovery[stage] == dict(refund=False, held=2 * CHARGE, health=service['final'])
        assert run['over_limit_' + stage] == 'insufficient mapping budget'
    assert recovery['reaped'] == [dict(pid=pairs['two']['clients'][role]['pid'], code=1)
                                   for role in ('consumer', 'owner')]
    assert recovery['clients_before_refund'] == [service['pid'], pairs['one']['clients']['consumer']['pid']]
    assert recovery['prior'] == 2 * CHARGE and recovery['result'] == CHARGE
    assert recovery['returned'] is True and recovery['again'] is False
    baseline = set(service['observations']['ready']['service']['processes'])
    assert len(pids) == 6 and not baseline & pids
    expected = {'full':['one','two'], 'refused':['one','two'], 'reclaimed':['one'],
                'reused':['one','replacement'], 'survivor':['one'], 'drained':[]}
    assert [v['tag'] for v in run['observations']] == list(expected)
    seen = set()
    previous = 0
    for row in run['observations']:
        key = row['tag']
        active = expected[key]
        controllers = set(service['observations'][key]['outer']['processes'])
        assert primary in controllers and (peer in controllers) == ('two' in active)
        assert previous < row['begin'] < row['end']
        previous = row['end']
        assert row['active'] == active and row['budget'] == CHARGE * len(active)
        assert row['local'] == CHARGE * len(set(active) - {'two'})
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
    verify_business(raw, service)
    model = raw['attempt/model.log'].decode()
    assert model.count(' event=registered ') == model.count(' outcome=success reason=completed ') == 2
    for claim in service['calls'].values():
        assert model.count('id=' + claim['id'] + ' event=registered ') == 1
    assert 'shutdown complete (0 in-flight remaining)' in model
    print('rev784, 1 supervisor lost, no early refund, 1 replacement, 2 replies of 42, cleanup OK')


if __name__ == '__main__':
    main()
