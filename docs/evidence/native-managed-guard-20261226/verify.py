"""Verify redacted Thor receipts without starting a worker or a model."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
prior = read('../native-managed-preflight-20261226/device.json')
for field in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
              'arch', 'model', 'direct', 'programs', 'registration_changed', 'model_starts'):
    assert device[field] == prior[field]
assert device['revision'] == 796 and device['result']['desired'] == 'STOPPED'
assert device['files'] == 42 and device['unchanged'] and not device['registration_changed']
assert device['model_starts'] == 0 and len(device['direct']) == 5
assert device['synthetic_publication'] and device['simulated_guardian'] and device['synthetic_headroom']
assert device['initial_failure'] == 'invalid managed model permit'
assert device['peer_mode'] == ['0775', '0755']
assert device['preflight_cases'] == len(read('../native-managed-preflight-20261226/attempts.json')) == 13
prior_probe = read('../native-managed-probe-20261226/review.json')['cpu']
probe = device['cpu_probe']
assert probe['package_manifest'] is None and 0 < probe['elapsed_seconds'] < 160
assert re.fullmatch('[0-9a-f]{64}', probe['helper'])
assert probe['helper'] != prior_probe['helper']
assert device['device_source'] == 'b0d8866aae2a47d8dd5df9b409c0ae072b2eecf3'
assert device['reproduced'] == ['probe-slow', 'probe-permit', 'probe-read-before',
                                'probe-read-after']
assert device['prior'] != device['cpu_adapter']
for key in ('q4t-ingress', 'peer'):
    assert probe['programs'][key] == prior_probe['programs'][key]
assert read('probe.json') == prior_probe['results']
assert device['probe_cases'] == len(prior_probe['results']) == 17
for digest in (device['prior_resume'], device['prior'], *probe['programs'].values(), device['cpu_adapter'], device['device_adapter'],
               *device['earlier_fixture'].values()):
    assert re.fullmatch('[a-f0-9]{64}', digest)
lease = device['lease']
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['released'] and lease['lease_inherited_by_child'] and not lease['performance_acceptance']
monitor = lease['nvml_session']
assert lease['compute_backend'] == 'nvml' and monitor['status'] == 'OK'
assert monitor['worker_reaped'] and monitor['worker_returncode'] == 0
assert monitor['queries'] == monitor['completed_queries'] > 0

guards = read('guards.json')
assert [g['mode'] for g in guards] == [
    'idle', 'busy', 'unknown', 'error', 'hang', 'cancel', 'late', 'late-fault',
    'fault', 'after', 'restore', 'backend', 'operations', 'withdrawn', 'recovery',
    'resource', 'foreign', 'barrier', 'probe-slow', 'probe-permit', 'probe-revoke',
    'probe-gap', 'probe-change', 'probe-read-before', 'probe-read-after', 'real']
for row in guards:
    name = row['mode']
    assert row['locks_released'] == 5 and row['model_starts'] == 0
    assert row['barrier_revoked'] is (name == 'barrier')
    assert row['quarantines'] == int(name in {'late-fault', 'fault', 'after', 'probe-change'})
    expected = name in {'idle', 'after', 'restore', 'backend', 'operations', 'withdrawn',
                        'recovery', 'barrier', 'probe-slow', 'probe-permit', 'probe-gap',
                        'probe-read-before', 'probe-read-after', 'real'}
    assert row['grants'] == int(expected)
    assert row['memory_checks'] == (1 if name == 'after' else 2 * int(expected))
print('PASS 25 isolated guard cases, leased NVML, 13 preflight and 17 probe regressions')
