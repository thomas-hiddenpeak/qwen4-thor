"""Recheck published launch, handoff and cleanup receipts without a GPU."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
prior = read('../native-generation-20261225/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'elf_checks', 'cpu', 'passed'):
    assert device[key] == prior[key]
assert not device['registration_changed'] and device['unchanged']
assert device['revision'] == 796 and device['files'] == 42
assert device['result']['desired'] == device['result']['state'] == 'STOPPED'
assert device['optimized_refusals'] == 3
assert device['pre_spawn_conflicts'] == ['host', 'port', 'max_len', 'capacity', 'policy']
assert device['cpu']['cases'] == 29 and len(device['passed']) == 29
programs = device['programs']
assert set(programs) == set(prior['programs'])
cpu = read('cpu.json')
real = read('business.json')
for value in [*programs.values(), *real['programs'].values(), *cpu['programs'].values()]:
    assert re.fullmatch('[a-f0-9]{64}', value)
for report in (cpu, real):
    assert report['real_engine'] == (report is real)
    assert report['test_launcher'] and report['real_guardian'] and report['native_journal']
    assert not report['registered_service_changed'] and 0 < report['elapsed_seconds'] < 720
    assert report['programs']['q4t-ingress'] == programs['q4t-ingress']
    guardian = report['programs']['q4t-guardian']
    assert guardian != programs['q4t-guardian']
    normal = report['normal']
    assert normal['same_roles'] and normal['sealed'] and normal['preserved_client_totals']
    assert normal['retired'] and normal['stopped'] and normal['invalid_key'] == 401
    assert 0 < normal['recovery_seconds'] < 60
    assert len(normal['generations']) == 2
    prompt, completion, total = (209, 6, 87) if report is real else (3, 2, 5)
    for index, item in enumerate(normal['generations'], 1):
        assert item['generation'] == index and item['verified_model']
        assert item['private_prompt'] == prompt and item['private_completion'] == completion
        assert item['quota_wait_ms'] == 0 and item['no_libpython_observed']
        assert item['chat'] == dict(http=200, text='42', finish='stop', tokens=total)
assert real['programs']['q4t'] == programs['q4t']
for name in ('stop', 'policy', 'lease'):
    assert cpu[name] == dict(at_spawned='barrier', generation=1, fault=name,
                             execs=0, stopped=True, retired=True)
stop = read('stop.json')
assert stop['before'] == '79ef15b9cb478266fc5dd291986f34c7cb504421'
assert stop['missed_seal'] == ['stop-tick', 'stop-close', 'stop-drain']
one = stop['run']
assert one['real_engine'] and one['test_launcher'] and one['real_guardian'] and one['native_journal']
assert not one['registered_service_changed'] and 0 < one['elapsed_seconds'] < 720
assert one['programs']['q4t-guardian'] == cpu['programs']['q4t-guardian']
assert one['programs']['q4t-guardian'] != real['programs']['q4t-guardian']
for name in ('q4t-ingress', 'q4t'):
    assert one['programs'][name] == programs[name]
for item in [*(cpu[name] for name in stop['missed_seal']), one['stop-tick']]:
    assert item['stopped'] and item['retired'] and item['stop_during_check']
    assert item['sealed'] and item['preserved_client_totals']
    source = real if item is one['stop-tick'] else cpu
    assert item['generations'] == source['normal']['generations'][:1]
for lease in [read('lease.json'), stop['lease']]:
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['released']
    assert not lease['performance_acceptance'] and lease['compute_backend'] == 'nvml'
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['worker_returncode'] == 0
    assert monitor['queries'] == monitor['completed_queries'] > 0
cleanup = read('cleanup.json')
assert len(cleanup['reservations']) == len(cleanup['cuda']) == cleanup['clean_shutdowns'] == 2
assert stop['inflight'] == 0
for reservation, cuda in zip([*cleanup['reservations'], stop['reservation']],
                             [*cleanup['cuda'], stop['cuda']], strict=True):
    assert reservation['status'] == 'PASS' and reservation['finalized']
    assert reservation['allocated'] == reservation['consumed'] == reservation['freed'] == 1606
    for field in ('unhanded_remaining', 'handed_live', 'release_unknown'):
        assert reservation[field] == 0
    assert cuda['event'] == 'server_destroyed' and not cuda['poisoned']
    for field in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
                  'entries', 'contract_failures', 'backend_failures'):
        assert cuda[field] == 0
print('PASS managed grants, exec barrier, two model generations, client totals and cleanup')
