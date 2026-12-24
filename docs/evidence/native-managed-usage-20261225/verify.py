"""Review recorded usage contracts without contacting an installation."""
import hashlib
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent


def read(name):
    return json.loads((d / name).read_bytes())


r = read('device.json')
prior = read('../native-managed-control-20261225/device.json')
for field in ('revision', 'result', 'operation', 'arch', 'model', 'direct',
              'test_path', 'outer', 'custody', 'deployment'):
    assert r[field] == prior[field], field
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['files'] == prior['files'] + 3 == 36 and r['unchanged']
assert not r['registration_changed'] and not r['model_starts']
assert r['revision'] == 796 and r['result']['desired'] == 'STOPPED'
assert r['cases'] == ['valid', 'foreign', 'missing', 'duplicate', 'write option']
assert r['control'] == 'read only'
empty = dict(version=1, revision=0, phase='empty', generation=0, owner=None,
             started_ns='0', source=None, snapshot=None)
encoded = json.dumps(empty, sort_keys=True, separators=(',', ':')).encode()
assert r['usage'] == dict(format='q4t-managed-usage-v1', revision=0, phase='empty',
                          generation=0, sealed=False, model_actions=False,
                          sha256=hashlib.sha256(encoded).hexdigest())
assert r['selection'] == [482, 175] and r['profile_runtime'] == 7
assert r['profile_health'] == 1596 and r['outer'] == [448, 69]
assert set(r['programs']) == set(prior['programs'])
for digest in [r['fixture'], *r['programs'].values()]:
    assert re.fullmatch('[a-f0-9]{64}', digest)
cases = read('cases.json')
assert cases['counts'] == dict(fixtures=10, matches=260, refusals=92, writes=155)
assert cases['signals'] == 'pidfd on owned helper'
assert cases['original_harness'] == 'proc children list unavailable'
assert cases['before_review_fix'] == dict(supplied_id='rejected', future='no plan at deadline')
assert len(cases['groups']) == 10 and set(cases['groups']) == {
    'alternating writers, v1/v2, 128 receipts, 64 clients, gap and crash',
    'exact and cross-boot payloads, counter, timestamp and owner limits',
    'two-way pending reconciliation, lost replies and conflicting histories',
    'writer contention, invalid files, missing state and root substitution',
    'bounded child, durable seal replay, generation guard and exact restoration',
    'unavailable claim, conservative deadline and immutable late reply',
    'cross-boot lifetime totals and two cleared minute windows after barrier',
    'stopped writer timed out and reaped without an early restore',
    'original caller-supplied UUID retained across pending recovery',
    'future activation falls back after timeout and full guard'}
print('PASS managed usage, compatible writes and protected recovery')
