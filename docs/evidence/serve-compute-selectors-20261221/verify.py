"""Validate the published selectors, client identities, guide and examples."""
import argparse
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit import single_attempt_guide as guide


def verify(sdk=None):
    replay = runpy.run_path(str(HERE/'replay.py'))
    before, observed = (json.load(gzip.open(HERE/(name+'.json.gz'))) for name in ('before', 'observed'))
    assert replay['check'](before, True) == 64
    assert replay['check'](observed) == 2520
    if sdk:
        assert replay['collect'](json.loads(sdk.read_bytes())) == observed
    manifest = json.loads((HERE/'change-validation.json').read_bytes())
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    assert helpers['after'].keys() - helpers['before'].keys() == {
        'tools/serve_responses/compact_client.mjs', 'tools/serve_responses/compact_client.d.mts'}
    for name, digest in helpers['after'].items():
        assert digest == manifest['inputs'][name] == sha256((ROOT/name).read_bytes()).hexdigest()

    prior = HERE.parent/guide.sdk.recovery.beta_delete.TABLE
    rows = guide.current()
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    assert stream.getvalue().encode() == (HERE/'guide.csv').read_bytes()
    expected = {('/v1/responses/'+op+suffix, tag) for tag in replay['TAGS']
                for op in ('compact', 'input_tokens') for suffix in ('', '?beta=true')}
    previous = csv.DictReader(io.StringIO((prior/'guide.csv').read_text()))
    current = csv.DictReader(io.StringIO(stream.getvalue()))
    for old, row in zip(previous, current, strict=True):
        if old == row:
            continue
        expected.remove((row['target'], row['sdk']))
        assert row.keys() == old.keys()
        assert {key for key in old if old[key] != row[key]} <= {
            'direct_first_send', 'direct_phase', 'direct_checks', 'direct_source'}
        assert int(row['direct_checks']) == 2*int(old['direct_checks'])
        assert row['direct_source'] == HERE.name and row['direct_phase'] == 'send_and_check_once'
        assert row['original_result_receipt'] == row['automatic_retry'] == 'no'
    assert not expected and len(rows) == 120 and sum(r['direct_checks'] for r in rows) == 1296

    text = (ROOT/'docs/SERVE_ACCESS.md').read_text().split('#### 按原选择器计数和压缩')[1]
    section = text.split('#### Node 读取压缩窗口')[0]
    assert (HERE/'types.mts').read_text().startswith(section.split('```typescript\n')[1].split('```')[0])
    compile(section.split('```python\n')[1].split('```')[0], 'fit_history', 'exec')
    print('Verified 64 pre-change controls, 2520 SDK calls and 24 updated guide rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    verify(parser.parse_args().sdk)
