"""Recheck the two real launch sequences without opening a device or model."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


def check(lease, switches, business):
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['worker_returncode'] == 0
    assert monitor['worker_reaped'] and monitor['queries'] == monitor['completed_queries'] > 0
    original, active, restored = [switches[k + '_status'] for k in ('original', 'active', 'restored')]
    assert len({s['selection'] for s in (original, active, restored)}) == 3
    assert original['service_id'] == active['service_id'] == restored['service_id']
    assert original['previous'] is restored['previous'] is None
    assert original['active'] == active['previous'] == restored['active']
    assert original['active'] == dict(
        engine_sha256='848f00fcb685762939118f162b1ee9073315b4fd9189bed789a8ff1c23a20e6f',
        guardian_sha256='1b5a4b6dfca2dfeb57d76d6d239c51d694361766dd09989cb6760bd0ca41851d')
    assert switches['original'] == switches['restored']
    assert switches['ledger_before'] != switches['ledger_after_first_stop']
    assert switches['ledger_after_rollback'] == switches['ledger_after_first_stop']
    assert not switches['startup_when_switching'] and switches['old_check_refused']
    assert switches['stale_refused'] and switches['live_switch_refused']
    assert len(business) == 2
    for i, run in enumerate(business, 1):
        pair = (active, restored)[i-1]['active']
        assert (run['binary'], run['guardian']) == (pair['engine_sha256'], pair['guardian_sha256'])
        assert run['state'] == run['desired'] == 'STOPPED'
        assert run['passed'] and run['stop_durable'] and run['cleanup_confirmed']
        assert run['port_closed'] and run['roles_exited'] and run['duplicate_refused']
        assert run['exit_code'] == 0 and run['generations'] == {'controller': i, 'model': i}
        assert run['native_roles'] == ['guardian', 'journal', 'controller', 'model']
        assert run['python_mapped'] == dict(ready=False, chat=False)
        for name in ('ready', 'chat'):
            sample = run['ple'][name]
            assert not sample['liburing_mapped'] and sample['kernel_rings'] and sample['sidecar_open']
        calls = run['calls']
        assert [r['name'] for r in run['requests']] == ['ready', 'models', 'chat']
        for row in run['requests']:
            wire = calls[row['name']]['body'].encode()
            assert row['code'] == 200 and hashlib.sha256(wire).hexdigest() == row['body_sha256']
        assert json.loads(calls['ready']['body'])['ready']
        ids = [m['id'] for m in json.loads(calls['models']['body'])['data']]
        assert calls['chat']['request']['model'] in ids == run['models']
        assert calls['chat']['request']['messages'][0]['content'] == 'What is 19 + 23? Return only the number.'
        chat = json.loads(calls['chat']['body'])['choices'][0]
        assert chat['finish_reason'] == 'stop' and chat['message']['content'].strip() == '42'


failed = read('initial.json')
assert failed['lease']['status'] == 'COMMAND_FAILED' and failed['lease']['child_returncode'] == 1
assert 'TypeError' in failed['reason'] and failed['first']['cleanup_confirmed']
before = read('before-hardening.json')
check(**before)
runs = read('business.json')
check(read('lease.json'), read('switches.json'), runs)
cases = read('checks.json')
assert len(set(cases['native'])) == 14
assert 'native version switch, pins, stale replay and rollback' in cases['native']
assert cases['interpreter_trap_hits'] == 0 and cases['legacy_build'] is False
assert cases['init']['state'] == cases['init']['desired'] == 'STOPPED'
assert cases['init']['generations'] == {'controller': 0, 'model': 0}
assert cases['engine_sha256'] == runs[0]['binary'] != before['business'][0]['binary']
assert cases['guardian_sha256'] == runs[0]['guardian'] != before['business'][0]['guardian']
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED',
    binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
assert set(cases['guardian']) == {'libc.so.6', 'libgcc_s.so.1', 'libstdc++.so.6',
                                  'ld-linux-aarch64.so.1'}
review = read('review.json')
assert review['cases'] == cases['native']
assert review['original'] == review['restored'] and review['ledger_before'] == review['ledger_after']
assert review['engine'] != cases['engine_sha256'] and review['guardian'] != cases['guardian_sha256']
assert [m[0] for m in review['multi']] == ['Release', 'Debug', 'Release']
assert review['multi'][0][1] == review['multi'][2][1] != review['multi'][1][1]
for field in ('same_file_bytes', 'original_selection_readable'):
    assert not review['prior'][field] and review['fixed'][field]
assert review['prior']['init_created'] and not review['fixed']['init_created']
assert review['fixed']['init']['code'] == review['fixed']['switch']['code'] == 1
assert review['prior']['same_ledger'] and review['fixed']['same_ledger']
print('PASS native upgrade and rollback, two generations, actual Chat, registered service preserved')
