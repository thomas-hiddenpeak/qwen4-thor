"""Reconstruct every comparison from the input and its native observation."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import identity, bodies
from compare import variants
from replay import previous, real, discovery


def verify():
    data = json.load(gzip.open(here/'observations.json.gz'))
    prior = json.load(gzip.open(discovery/'observations.json.gz'))
    assert data['native_probe'] == prior['link']['probe_sha256']
    assert data['validator'] == sha256((here.parents[2]/'tools/serve_protocol/response_tools.py').read_bytes()).hexdigest()
    base, replayed, saved = bodies(), dict(real()), dict(previous())
    assert [len(base),len(replayed),len(saved)] == [152,9,160]
    rows = base | replayed | saved
    assert len(rows) == len({identity(r) for r in rows.values()}) == 321
    tasks = dict(variants(lambda: rows))
    assert len(tasks) == 1284 and tasks.keys() == data['decisions'].keys()
    assert data['native'].keys() == data['before'].keys() == dict(variants()).keys()
    assert data['previous']['native'].keys() == dict(variants(lambda: replayed)).keys()
    assert data['previous']['current'].keys() == tasks.keys() - data['native'].keys()
    assert set(data['extra']) == {k for k in tasks if k.split('/',2)[2] in
                                  ('orphan','wrong-space','wrong-id','wrong-name')}
    changes, actual, early = Counter(), Counter(), set()
    for k,row in tasks.items():
        _,mode,label = k.split('/',2)
        key = identity(row)
        if label in base:
            check = data['before'][k]
            target = data['native'][k]
            assert target['request'] == key == check['request']
            changes[target['accepted'],check['accepted']] += 1
        elif label in replayed:
            target = data['previous']['native'][k]
            assert target['request'] == key
            assert target['accepted'] == (label in ('tls-complete','tls-corrected','tls-id-inferred'))
        else:
            table, name = label.split('/')
            target = prior[table][('responses' if mode == 'create' else 'input_tokens')+'/'+name]
            assert target['request'] == identity(row['body'])
        assert target['accepted'] is (target['status']==200)
        if label not in base:
            initial = data['previous']['current'][k]
            assert initial['request'] == key
            if initial['accepted'] != target['accepted']:
                early.add(k)
        selected = data['decisions'][k]
        assert selected['request'] == key and selected['accepted'] is target['accepted'], k
        actual[selected['accepted']] += 1
    assert early == {k for k in tasks if k.endswith('/edges-native/null-status')} and len(early)==4
    assert changes == {(False, True):288, (False, False):36, (True, True):284}
    assert actual == {True:588, False:696}
    assert 'FAILED (failures=1)' in data['unit_initial'] and 'not found in [[]]' in data['unit_initial']
    assert 'Ran 25 tests' in data['unit_final'] and data['unit_final'].strip().endswith('OK')
    assert 'Ran 12 tests' in data['documents'] and data['documents'].strip().endswith('OK')
    print('L1 pairing: 321 bodies, 644 new and 640 reused native decisions, 25 contract tests, 12 documentation tests')


if __name__ == '__main__':
    verify()
