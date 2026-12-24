"""Verify the redacted v28 argument and on-device qualification receipts."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent


def read(name):
    return json.loads((d / name).read_bytes())


device = read('device.json')
reference = read('../native-deployment-20261225/device.json')
controls = read('../native-managed-control-20261225/control.json')
for key in ('registration', 'desired', 'automatic_start', 'unchanged',
            'selection_revision', 'cases', 'direct'):
    assert device[key] == reference[key]
assert device['arch'] == 'aarch64' and 'Thor' in device['model']
assert device['desired'] == 'STOPPED' and not device['automatic_start']
assert device['registration']['publication_revision'] == 796
assert device['unchanged'] == 28 and len(device['cases']) == 11
assert not device['model_starts'] and not device['registration_changed']
assert device['test_path'] == '/nonexistent'
assert device['control'] == controls['counts']
assert set(device['host']) == {'native_model_contracts', 'native_object_contracts',
                               'native_service_contracts'}
assert set(device['programs']) == {'q4t', 'q4t-guardian', 'q4t-resource-control',
                                   'q4t-resource-enter', 'q4t-ingress'}
for sha in [device['fixture'], *device['programs'].values()]:
    assert re.fullmatch('[a-f0-9]{64}', sha)
before = {'missing policy', 'port', 'operations_port', 'bad address'}
assert device['prior'] == dict.fromkeys(before, 'accepted')
assert device['before_review_fix'] == {
    'v3 startup': 'rejected', 'v4 startup': 'rejected',
    'v3 incomplete': 'accepted', 'v4 incomplete': 'accepted',
    'web override': 'accepted'}
bindings = read('../native-profiles-20261224/bindings.json')
results = read('commands.json')
assert set(results) == set(bindings) == {'primary', 'fallback', 'retained'}
for name, row in results.items():
    assert row['manifest'] == bindings[name]['manifest_sha256']
    expected = {'installed arguments': 'matched both'}
    if name == 'primary':
        expected.update(dict.fromkeys({'optional flags', 'intact copy'}, 'matched both'))
        negatives = before | {
            'public policy', 'linked policy', 'changed policy', 'privileged',
            'too large', 'unknown setting', 'aliases', 'null objects', 'invalid path',
            'orphan SIP pin', 'SIP path', 'client count', 'client pin', 'missing payload',
            'orphan payload', 'web pin', 'web scope', 'public optional policy',
            'changed optional policy'}
        expected.update(dict.fromkeys(('v1 startup', 'v3 startup', 'v4 startup'),
                                      'matched both'))
        negatives.add('web override')
        for version in (3, 4):
            for field in ('mutable', 'snapshot', 'revision', 'content_sha256', 'incomplete'):
                negatives.add(f'v{version} {field}')
        assert len(negatives) == 34
        expected.update(dict.fromkeys(negatives, 'rejected'))
    assert row['cases'] == expected
print('PASS v28 model arguments, private bindings and read-only deployment')
