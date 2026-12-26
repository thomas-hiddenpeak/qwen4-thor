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
assert device['prior_missed_seal'] == 'ple' and device['incident_hashes'] == 6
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
               device['input_adapter'], device['ledger_adapter']]:
    assert re.fullmatch('[0-9a-f]{64}', digest)
for run in (baseline, observer, budget, prior['cpu'], prior['observer']):
    assert not run['real_engine'] and run['real_guardian'] and run['native_journal']
    assert run['test_launcher'] and not run['registered_service_changed']
    assert 0 < run.pop('elapsed_seconds') < 100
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
for name in ('repeat-ple', 'probe-required', 'fault-stop'):
    row = budget[name]
    repeat = name == 'repeat-ple'
    assert row['generations'] == baseline['normal']['generations'][:2 if repeat else 1]
    assert row['stopped'] and row['retired'] and row['sealed'] and row['preserved_client_totals']
    if name == 'fault-stop':
        assert row['stop_during_fault'] and row['incidents'] in (0, 1)
    else:
        assert row['denied'] and row['incidents'] == (2 if repeat else 1)
        assert row['quarantine'] == ('repeated_model_fault' if repeat else None)
print('PASS original incident identities, persistent quarantine, CUDA gate and usage settlement')
