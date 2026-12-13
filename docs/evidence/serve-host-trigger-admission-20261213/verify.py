"""Replay the captured Thor admission, cleanup and paired release input observations."""
import hashlib
import json
from pathlib import Path
import re
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
device = json.loads((HERE/'device.json').read_bytes())
stage = json.loads((HERE/'release-inputs.json').read_bytes())
with tarfile.open(HERE/'host-runs.tar.gz') as archive:
    raw = {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}

def read(name):
    return json.loads(raw[name])

def passed(name):
    assert re.search(rb'^Ran [1-9][0-9]* tests? in .*\n\s*OK\s*\Z', raw[name], re.M), name

old_cases = ('disable_with_helper_in_flight',
             'rearm_does_not_authorize_an_older_timer_invocation', 'native_rearm_retires_pending_ensure')
expected = {
    'disable_with_helper_in_flight': [('trigger_disabled', [False])],
    'rearm_does_not_authorize_an_older_timer_invocation': [('trigger_changed', [False, True]),
                                                          ('TEST_RESOURCE_ENTRY', [])],
    'repeating_enable_keeps_the_same_admission': [('TEST_RESOURCE_ENTRY', [True])],
    'native_disable_with_helper_in_flight': [('host_disabled', [False])],
    'native_rearm_retires_pending_ensure': [('host_changed', [False, True])],
    'native_ensure_without_a_trigger': [('TEST_RESOURCE_ENTRY', [])],
}
units = set()
for filename in raw:
    if not (filename.endswith('.json') and
            (filename.startswith(('old-test', 'new-test', 'host-gate-test')) or filename == 'stopped-control.json')):
        continue
    rows = read(filename)
    assert rows[0]['event'] == 'prepared' and rows[0]['model_gpu_starts'] == 0
    assert rows[-1] == {'event': 'cleaned', 'owned_units_absent': True, 'resources_removed': True,
                        'existing_host_services_changed': False}
    assert not units.intersection(rows[0]['units'])
    units.update(rows[0]['units'])

def check_case(prefix, case, expected_rows):
    label = prefix + '-test_' + case
    observations = [r for r in read(label + '.json') if r['event'] == 'admission']
    assert len(observations) == len(expected_rows)
    pids, invocations = set(), set()
    for row, (result, edits) in zip(observations, expected_rows):
        assert row['edits'] == edits and row['native'] == case.startswith('native_')
        assert row['before'] == row['after'] and len(row['before']) == 14
        assert {'ledger.json', 'outer-recovery/policy.json', 'client-access.json'} <= row['before'].keys()
        point = row['checkpoint']
        assert point['bootstrap'] == {'selected': False, 'model_actions': False}
        pid = point['pid']
        assert isinstance(pid, int) and pid > 1 and pid not in pids
        pids.add(pid)
        if row['native']:
            assert point['invocation'] is None
        else:
            invocation = point['invocation']
            assert re.fullmatch('[0-9a-f]{32}', invocation) and invocation not in invocations
            invocations.add(invocation)
        states = [True, *edits]
        assert row['initial_enabled'] is True and row['final_enabled'] == states[-1]
        assert row['final_revision'] - row['initial_revision'] == sum(a != b for a, b in zip(states, states[1:]))
        if result == 'TEST_RESOURCE_ENTRY':
            assert row['reply'] == {'status': result, 'pid': pid}
        else:
            assert row['reply'] == {'status': 'NO_ACTION', 'reason': result, 'model_actions': False}
    if prefix == 'new':
        passed(label + '.log')
    else:
        assert b'FAILED (failures=1)' in raw[label + '.log']

for case in old_cases:
    check_case('old', case, [('TEST_RESOURCE_ENTRY', expected[case][0][1])])
for case, outcomes in expected.items():
    check_case('new', case, outcomes)

control = 'new-test_real_runtime_timer_checks_stopped_service_and_is_fully_removed'
passed(control + '.log')
stopped = {r['event']: r for r in read(control + '.json')}
assert stopped['timer_completed']['execution']['ExecMainStatus'] == '0'
assert stopped['timer_completed']['core_json_unchanged'] and stopped['disabled_trigger_declined']['core_json_unchanged']
assert stopped['removed']['native_intent_unchanged']
passed('native-adopt.log')
passed('gate-tests.log')
for log in HERE.glob('test_*.log'):
    assert log.read_bytes() == raw['host-gate-' + log.name]
    passed('host-gate-' + log.name)
assert b'explicit root CPU validation required' in raw['old-gate.log']
assert read('inventory.log')['errors'] == []
assert device['arch'] == 'aarch64' and 'Thor' in device['model']
assert device['model_starts'] == 0 and device['desired'] == 'STOPPED' and not any(device['active'].values())
assert device['publication'] == stage['baseline'] == 774 and device['protected_matches_issued'] == 13
assert sorted(units) == device['fixture_units_verified_absent']
assert read('guardian-input.json') == {'manifest': device['primary'], 'sha256': device['guardian']}
issued = json.loads((HERE.parent/'serve-assistants-terminal-release-20261213/issued.json').read_bytes())
packages = json.loads((HERE.parent/'serve-assistants-terminal-release-20261213/registration/packages.json').read_bytes())
sha = lambda name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
assert len(stage['changes']) == 28 and len(stage['role_specific_sources']) == 3
assert not stage['changes'].keys() & set(stage['role_specific_sources'])
for role, row in stage['roles'].items():
    assert row['manifest'] == issued['publication'][role] == device[role]
    assert row['engine'] == packages[role]['binary'] and row['native_parent'] == packages[role]['native_source']
    assert row['old_protocol'] == packages[role]['protocol'] != row['planned_protocol']
    assert row['capacity_receipts'] == packages[role]['profile_sha256']
    assert set(row['schemas']) == {'schemas/config.json', 'schemas/openapi.json'} and row['checked_schemas'] == 11
    assert row['registered_inputs'] == 1148 and row['planned_inputs'] == 1151 and len(row['protocol_delta']) == 26
    assert len([k for k, v in row['protocol_delta'].items() if v['registered'] is None]) == 3
    assert len(row['service_delta']) == 8 and row['service_inputs'] == 170 and row['matching_client_readers'] == 13
    entry = 'tools/serve_recovery/host_entry.py'
    assert row['service_delta'][entry]['candidate'] == sha(entry)
    assert row['optional_mps_extra_files'] == ['tools/serve_service/owned_mps.py']
assert stage['roles']['primary']['planned_protocol'] != stage['roles']['fallback']['planned_protocol']
print('Three original stale admissions, seven targeted entry outcomes, STOPPED and native adoption verified.')
