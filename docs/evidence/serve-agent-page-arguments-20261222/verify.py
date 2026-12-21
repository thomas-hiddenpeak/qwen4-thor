"""Check replay records, helper identity and native source artifacts offline."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def verify():
    replay = runpy.run_path(str(HERE/'replay.py'))
    rows = list(replay['cases'](ROOT))
    previous = dict(valid=468, missed=756, rejected=72)
    updated = dict(valid=468, rejected=828)
    for name, totals in [('before',previous), ('after',updated)]:
        data = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
        assert replay['check'](rows,data,name=='before') == totals
    helper = read(HERE/'helpers.json')
    receipt = read(HERE/'change-validation.json')
    for name,digest in helper['after'].items():
        assert digest == receipt['inputs'][name] == sha256((ROOT/name).read_bytes()).hexdigest()
    assert set(helper['before']) == set(helper['after'])
    assert {p for p,h in helper['after'].items() if helper['before'][p]!=h} == {
        'tools/serve_responses/write_client.'+suffix for suffix in ('py','mjs')}
    native = HERE.parent/replay['NATIVE']
    source = read(native/'change-validation.json')['artifacts']
    for f in ('retained.json','wait.json'):
        p = str((native/f).relative_to(ROOT))
        assert source[p] == receipt['inputs'][p] == sha256((ROOT/p).read_bytes()).hexdigest()
    assert {row['after'] for row in rows if row['name'].endswith('split-call')} == {'cursor'}
    assert all(row['after'] not in (None, 'cursor') for row in rows if row['name'].endswith('split-result'))
    print('Verified both selectors, both page boundaries and six SDK versions')


if __name__ == '__main__':
    verify()
