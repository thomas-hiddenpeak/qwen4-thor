"""Check the sanitized device evidence and the unchanged supervisor pair."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
base = Path(__file__).resolve().parent


def load(name):
    return json.loads((base/name).read_bytes())


r = load('device.json')
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert not r['registration_changed'] and not r['model_starts']
assert r['kernel'] == 'cgroup-v2' and r['installation'] == 'disposable'
assert r['limits'] == dict(high_mib=128, max_mib=256, tasks=32)
assert r['test_cli_search_path'] == '/nonexistent' and r['direct_elf_checks'] == 3
assert len(r['tests']) == 4 and len(r['programs']) == 3
for digest in [*r['tests'].values(), *r['programs'].values()]:
    assert re.fullmatch('[0-9a-f]{64}', digest)
prior = load('../native-profile-health-20261225/device.json')
assert [p for p, v in prior['programs'].items() if r['programs'][p] != v] == ['q4t']
assert r['health'] == prior['health']
old = load('../native-profile-io-20261225/cases.json')
assert r['host'] == old['host'] and r['runtime'] == old['runtime']
keys = ['empty leaves', 'outside sample', 'service membership',
        'traversal without listing', 'two bound observations', 'changed limit',
        'owned hierarchy removed', 'revoked installation']
assert len(keys) == len(r['device'])
assert all(x in y for x, y in zip(keys, r['device']))
assert len(r['contracts']) == 4 and r['contracts'][-1] == 'comparisons 8 rejections 84'
assert r['contracts'] == load('../native-resource-20261225/device.json')['contracts']
assert len(r['observer']) == 4
for item, expected in zip(r['observer'], ['100 polls', 'expiry without polling',
                                          'incomplete, empty', 'bounded CLI wait']):
    assert expected in item
print('PASS bounded collector, two live samples, reference readers and cleanup')
