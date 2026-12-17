"""Reuse the paired input trace and add independent transport and cancellation faults."""
from copy import deepcopy
import gzip
import importlib.util
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
PROOF = ROOT / 'docs/evidence'


def cases():
    spec = importlib.util.spec_from_file_location('paired', PROOF/'serve-stored-turn-inputs-20261217/cases.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tests = module.cases()
    with gzip.open(PROOF/'serve-chat-history-guard-20261217/wire.json.gz') as source:
        stale = json.load(source)
    with gzip.open(PROOF/'serve-dense-chat-page-20261217/wire.json.gz') as source:
        denied = json.load(source)['denied.wire']
    # The recording used limit=2 then limit=4. Preserve the first raw page,
    # split the four remaining rows to match the fixed SDK limit of two.
    tests['short-first'] = dict(deepcopy(tests['tool-dialogue']),outcome='mismatch')
    for name,item in tests.items():
        if name != 'short-first' and item['size'] == 4:
            rows = json.loads(item['wire'].pop())['data']
            assert len(rows)==4
            item['size'] = 2
            for start in (0,2):
                data = rows[start:start+2]
                item['wire'].append(json.dumps(dict(object='list',data=data,first_id=data[0]['id'],
                                                    last_id=data[-1]['id'],has_more=start==0)))
        item['statuses'] = [200]*len(item['wire'])
        item['tags'] = [item['tag']]*len(item['wire'])
    for name in ('condition', 'stale-detail', 'stale-page', 'missing-detail', 'wrong-detail',
                 'wrong-first', 'wrong-last', 'duplicate-tag', 'wrong-length', 'wrong-answer-id',
                 'cancel-detail', 'cancel-page', 'shrink', 'detail-503','extra-response'):
        item = tests[name] = deepcopy(tests['a'])
        item['outcome'] = 'mismatch'
    for name in ('condition','stale-detail','wrong-detail'):
        tests[name]['condition'] = tests['a']['tag']
    tests['condition']['outcome'] = 'ok'
    tests['missing-detail']['tags'][0] = None
    tests['duplicate-tag']['tags'][0] = tests['a']['tag'] + ', ' + tests['a']['tag']
    for n,key in enumerate(('wrong-detail','wrong-first','wrong-last')):
        tests[key]['tags'][n] = tests['b']['tag']
    for i, key in enumerate(('stale-detail','stale-page')):
        tests[key]['wire'][i] = stale['stale-detail.wire' if i == 0 else 'stale-messages.wire']
        tests[key]['statuses'][i] = 409
        tests[key]['outcome'] = '409'
    tests['wrong-answer-id']['wire'][0] = json.dumps(dict(json.loads(tests['a']['wire'][0]),id='other'))
    tests['extra-response']['wire'][0] += '{}'
    for n, key in enumerate(('cancel-detail','cancel-page')):
        tests[key]['cancel'] = n
        tests[key]['outcome'] = 'cancel'
    denied_case = tests['detail-503']
    denied_case['statuses'][0] = 503
    denied_case['wire'][0] = denied
    denied_case['outcome'] = '503'
    shrink = tests['shrink']
    shrink.update(size=2,outcome='ok')
    shrink['tags'].insert(1,None)
    shrink['wire'].insert(1,denied)
    shrink['statuses'].insert(1,503)
    return tests
