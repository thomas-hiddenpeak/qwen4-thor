"""Verify reviewed observations without probing the device or issuing approval."""
from pathlib import Path
import json
import re

if not __debug__:
    raise SystemExit('Assertions required')
here = Path(__file__).resolve().parent
data = json.loads((here/'host.json').read_bytes())
assert data['arch'] == 'aarch64' and 'Thor' in data['model']
assert data['model_starts'] == 0
for key in ('administrative_files_installed', 'native_publication', 'managed_business_accepted'):
    assert data[key] is False
inputs = json.loads((here.parent/'native-live-proof-20261228/candidates.json').read_bytes())
assert data['manifests'] == [
    'a067ba62d03157c2649dfba91b924dbe25cf7481c45100da048cea62fd7597e2',
    '2dc70533945ec807d8ee7cc9b8dd19832aa54971b815cb093571656c9cc7450a',
    *(inputs['receipt'][role]['manifest_sha256'] for role in ('primary', 'fallback'))]
assert data['control_kit'] == 'PASS 129 7 26'
assert set(data['control_build']) == set(data['prior_control_build'])
expected = {'q4t', 'q4t-guardian', 'q4t-ingress', 'q4t-cuda-probe',
            'q4t-device-control', 'q4t-resource-control', 'q4t-resource-enter'}
assert set(data['control_build']) == expected
assert all(re.fullmatch('[a-f0-9]{64}', v) for v in data['control_build'].values())
old = data['legacy']
assert old['pair_sha256'] == '6438c6aa86874afba7414bbd1838404cab684096866f70e324bcadf703766ea5'
assert old['swapped'] and old['changed_origin'] and old['model_starts'] == 0
assert len(set(old['denied'])) == 9 and old['unchanged'] == 472
assert data['contracts'] == [
    'PASS comparisons 363 rejections 149', 'PASS comparisons 153 rejections 56',
    'PASS versions {"matches": 26, "rejections": 55, "interrupted": 3}',
    'PASS counts {"comparisons": 32, "fixtures": 15, "rejections": 132, "starts": 2}']
events = []
for approved in (False, True):
    events.append('publication refusals ' + ('6' if approved else '5'))
    for i in range(4):
        for j in range(4):
            if i == j:
                continue
            allowed = max(i, j) < 2 or (approved and min(i, j) >= 2)
            events.append(f'{i}->{j} state roundtrip, authority ' +
                          ('compatible' if allowed else 'refused'))
    events.append('successful roundtrips 12 refusals ' + ('8' if approved else '10'))
    if approved:
        events.append('2 directional registry checks, 26 refusals')
    events.append('negative cases 84')
    events.append('PASS 20 isolated approval refusals' if approved else
                  'PASS proposals and 6 CLI refusals')
assert events == data['transition']
assert data['postflight'] == ['PASS: 2 roles, 22 files, 20 protected, SDK, rev796 STOPPED',
                              'PASS real 42 STOPPED 5']
print('PASS offline transition evidence, no device approval or publication')
