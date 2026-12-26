"""Offline comparison with the original registration and selection results."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
reference = read('../native-managed-selection-20261226/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'arch', 'model', 'direct', 'registration_changed', 'model_starts', 'published', 'runtime'):
    assert device[key] == reference[key]
assert device['revision'] == device['published']['publication'] == 796
assert device['result']['desired'] == 'STOPPED' and device['unchanged']
assert not device['registration_changed'] and device['model_starts'] == 0
assert device['simulated_guardian'] and device['synthetic_publication']
assert device['earlier_failure'] == 'invalid prepared deployment'
assert device["blocked_reader_reaped"] and re.fullmatch("[0-9a-f]{64}", device["prior_stalled_reader"])
assert device["adapters"]["managed_preflight"] != device["prior_stalled_reader"]
assert re.fullmatch('[0-9a-f]{64}', device['prior_guard_adapter'])
assert device['adapters']['managed_preflight'] != device['prior_guard_adapter']
assert device['withdrawal_regressions'] == ['early', 'withdraw']
assert re.fullmatch('[0-9a-f]{64}', device['prior_order_adapter'])
assert device['adapters']['managed_preflight'] != device['prior_order_adapter']
assert device['rename_blocked']
assert device['runtime'] == 7 and len(device['published']['cases']) == 10
assert set(device['programs']) == set(reference['programs']) | {'q4t-cuda-probe'}
assert set(device['adapters']) == {'managed_selection', 'managed_preflight', 'profile_runtime_contracts'}
for digest in [*device['programs'].values(), *device['adapters'].values()]:
    assert re.fullmatch('[0-9a-f]{64}', digest)

attempts = read('attempts.json')
assert [r['mode'] for r in attempts] == [
    'primary', 'light', 'pressure', 'stale', 'insufficient', 'blocked', 'alter', 'stop',
    'barrier', 'early', 'withdraw', 'rename', 'host']
for row in attempts:
    mode = row['mode']
    assert row['locks_released'] == 5 and row['model_starts'] == 0
    assert row['barrier_revoked'] is (mode in ('barrier', 'withdraw', 'rename'))
    assert row['memory_wait'] is (mode == 'host')
    assert row['grants'] == int(not row['memory_wait'])
    assert row['selection'] == ('light' if mode in ('light', 'pressure') else 'primary')
print('PASS isolated launch preflight, profile recovery, publication locks and pre-exec revocation')
