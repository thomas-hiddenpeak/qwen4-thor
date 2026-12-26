"""Check managed incident, persistence, quota and eligibility receipts offline."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
reference = read('../native-managed-input-20261226/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'arch', 'model', 'direct', 'registration_changed', 'model_starts', 'launch_cases'):
    assert device[key] == reference[key]
assert device['revision'] == 796 and device['files'] == 42 and device['unchanged']
assert device['result']['state'] == device['result']['desired'] == 'STOPPED'
assert device['model_starts'] == 0 and not device['registration_changed']
assert device['prior_missed_seal'] == 'ple' and device['incident_hashes'] == 12
assert device['prior_stop_race'] != device['prior_guardian']
assert device['launch_cases'] == 27 and set(device['programs']) == set(reference['programs'])
assert device['original'] == dict(apply=7, close=12, inspect=5, open=13,
                                  reference_scenarios=25, rejected=167, transition=339,
                                  validate=1, worker=2)
runs = read('sessions.json')
prior = read('../native-managed-health-20261226/review.json')
baseline, observer, budget = runs['baseline'], runs['watch'], runs['budgets']
programs = baseline['programs']
assert programs['q4t-guardian'] != device['prior_guardian']
assert programs['q4t-ingress'] == device['programs']['q4t-ingress']
for digest in [*device['programs'].values(), *programs.values(), device['prior_guardian'],
               device['prior_stop_race'],
               device['input_adapter'], device['ledger_adapter']]:
    assert re.fullmatch('[0-9a-f]{64}', digest)
for run in (baseline, observer, budget, prior['cpu'], prior['observer']):
    assert not run['real_engine'] and run['real_guardian'] and run['native_journal']
    assert run['test_launcher'] and not run['registered_service_changed']
    elapsed = run.pop('elapsed_seconds')
    if run is budget:
        assert 120 <= elapsed < 200  # Two independent one-minute quota windows.
    else:
        assert 0 < elapsed < 100
    binaries = run.pop('programs')
    if run is baseline or run is observer or run is budget:
        assert binaries == programs
for row in (baseline, prior['cpu']):
    assert 0 < row['normal'].pop('recovery_seconds') < 60
assert baseline == prior['cpu']
for name in ('ple', 'cuda'):
    assert observer[name].pop('incidents') == 1
    assert observer[name].pop('probe_required') == (name == 'cuda')
assert observer == prior['observer']
for name in ('repeat-ple', 'probe-required', 'fault-stop', 'reply-stop'):
    row = budget[name]
    repeat = name == 'repeat-ple'
    assert row['generations'] == baseline['normal']['generations'][:2 if repeat else 1]
    assert row['stopped'] and row['retired'] and row['sealed'] and row['preserved_client_totals']
    if name in ('fault-stop', 'reply-stop'):
        assert row['stop_during_fault'] and row['incidents'] in (0, 1)
        assert row['reply_before_signal'] is (name == 'reply-stop')
        if name == 'reply-stop':
            assert row['incidents'] == 0
    else:
        assert row['denied'] and row['incidents'] == (2 if repeat else 1)
        assert row['quarantine'] == ('repeated_model_fault' if repeat else None)
for name, number, reason, count in [('unknown-history', 3, 'unknown_exit_repeated', 3),
                                    ('full-history', 17, 'failure_history_full', 16)]:
    row = budget[name]
    assert row['generations'] == [dict(baseline['normal']['generations'][0], generation=number)]
    assert row['denied'] and row['frozen'] and row['quarantine'] == reason
    assert row['incidents'] == count and row['stopped'] and row['retired']
    assert row['sealed'] and row['preserved_client_totals']
print('PASS profile-specific incident identities, persistent quarantine, CUDA gate and stop ordering')
