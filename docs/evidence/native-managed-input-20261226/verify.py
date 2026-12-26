"""Verify private input parity and regressions without opening a package."""
import hashlib
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


report = read('device.json')
prior = read('../native-managed-session-20261226/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases'):
    assert report[key] == prior[key]
assert report['arch'] == 'aarch64' and 'Thor' in report['model']
assert report['revision'] == 796 and report['files'] == 42 and report['unchanged']
assert report['result']['state'] == report['result']['desired'] == 'STOPPED'
assert not report['registration_changed'] and report['model_starts'] == 0
assert report['original_gateway'] and len(report['initial_failures']) == 2
assert set(report['direct']) == set(prior['elf_checks'])
assert set(report['programs']) == set(prior['programs'])
assert report['actor'] == dict(actors=25, gateways=9, groups=8, http=73, models=10, rejected=16)
assert report['project_disk'] == ['primary', 'fallback', 'retained']
commands = '../native-managed-command-20261225/commands.json'
assert hashlib.sha256((root / commands).read_bytes()).hexdigest() == report['original_commands']
packages = read('packages.json')
reference = read(commands)
assert set(packages) == set(reference) == set(report['project_disk'])
assert sum(len(row['cases']) for row in reference.values()) == 42
for key in packages:
    assert packages[key]['manifest'] == reference[key]['manifest']
    assert packages[key]['cases'][0] == 'valid'
assert report['launch_cases'] == sum(len(item['cases']) for item in packages.values()) == 27
assert set(packages['primary']['cases']) == {
    'valid', 'repeat', 'occupied', 'symlink', 'private-root', 'wrong-run', 'wrong-state',
    'wrong-service', 'wrong-digest', 'alter-file', 'bad-pin', 'bad-model', 'stale-input',
    'model-symlink', 'model-collision', 'replace-state', 'replace-run', 'policy-digest',
    'public-policy', 'wrong-upstream', 'missing-quota', 'tls-flag', 'tls-path', 'tls-ca', 'tls'}
session = read('session.json')
for sha in [report['adapter'], report['fixture'], *report['programs'].values(),
            *session['programs'].values()]:
    assert re.fullmatch('[0-9a-f]{64}', sha)
assert session['programs']['q4t-ingress'] == report['programs']['q4t-ingress']
original = read('../native-managed-session-20261226/cpu.json')
for row in (session, original):
    row.pop('programs')
    assert 0 < row.pop('elapsed_seconds') < 100
    assert 0 < row['normal'].pop('recovery_seconds') < 60
assert session == original and not session['real_engine']
print('PASS three package identities, six launch commands, private inputs and stop handling')
