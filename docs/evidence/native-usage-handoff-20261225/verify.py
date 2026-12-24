"""Review the CPU administrator and journal handoff records offline."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent


def read(name):
    return json.loads((d / name).read_bytes())


r = read('device.json')
prior = read('../native-managed-usage-20261225/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'usage',
            'cases', 'programs', 'arch', 'model', 'direct', 'test_path'):
    assert r[key] == prior[key], key
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['revision'] == 796 and r['result']['desired'] == 'STOPPED'
assert r['unchanged'] and r['files'] == 36
assert not r['model_starts'] and not r['registration_changed']
assert not r['registered_controller_switched'] and r['library'] == 'q4t_native_state'
assert r['original_tests'] == 11
assert r['usage_contract'] == read('../native-managed-usage-20261225/cases.json')['counts']
for key in ('reference', 'fixture'):
    assert re.fullmatch('[a-f0-9]{64}', r[key])
tests = read('cases.json')
assert tests['counts'] == dict(backends=20, faults=8, fixtures=9, unchanged_owners=9)
assert len(tests['groups']) == 9 and set(tests['groups']) == {
    '64 clients, multi-frame transfer, busy drain, both quotas and isolated successor',
    'interrupted predecessor waits for guard, journal loss leaves live quota intact',
    'missing ledger never reset or reported sealed',
    'unchanged restore receipt and one durable seal after lost',
    'unchanged restore receipt and one durable seal after truncated',
    'unchanged restore receipt and one durable seal after digest',
    'unchanged restore receipt and one durable seal after silent',
    'explicit policy refusal reaches conservative restore after guard',
    'unchanged journal on identity errors, same-generation recovery, admin loss and death'}
print('PASS native managed usage IPC, freeze and successor admission')
