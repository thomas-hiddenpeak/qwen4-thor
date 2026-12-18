"""Verify bound native observations, the published contract oracle and both SDK deliveries."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(here))
sys.path.insert(0, str(root))
from cases import fixtures, native, previous, vectors
from tools.serve_responses import receipt_shapes


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def identity():
    meta = read(here/'readback.json')
    prior = read(previous/'readback.json')
    assert prior['final_archive_sha256'] == meta['previous_archive_sha256'] != meta['final_archive_sha256']
    assert len(meta['files']) == 8 and prior['files'].keys() == meta['files'].keys()
    changed = {k for k, v in meta['files'].items() if prior['files'][k] != v}
    assert changed == set(meta['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    assert all(sha256((root/k).read_bytes()).hexdigest() == v for k, v in meta['files'].items())
    assert receipt_shapes.generate(check=True) == (29, 466)
    probe = read(previous/'probe.json')
    bound = here.parent/'serve-audio-source-routing-20261218'
    assert probe['libraries'] == read(bound/'after-link.json')['linked']
    assert probe['source'] == sha256((previous/'probe.cpp').read_bytes()).hexdigest()
    sources = gzip.decompress((bound/'sources.json.gz').read_bytes())
    assert sha256(sources).hexdigest() == probe['manifest']
    for name in ('conversation_state', 'conversation_api', 'responses_state',
                 'responses_item_shape', 'responses_tool_catalog_history'):
        path = 'src/server/'+name+'.cpp'
        assert sha256((root/path).read_bytes()).hexdigest() == json.loads(sources)[path]


def archives():
    runs = read(here/'native.json.gz')
    assert {k:len(v) for k,v in runs.items()} == {'native':178,'corrected':42,'answer':5}
    again = None
    for group in ('native', 'corrected', 'answer'):
        current = runs[group]
        suites = {r['label'].split('/')[0] for r in current}
        assert len({r['label'] for r in current}) == len(current)
        assert len(suites) == 41 if again is None else suites == again
        errors = [r for r in current if r['status'] != 200]
        assert all(r['status']==400 and r['label'].endswith('/item') for r in errors)
        assert Counter(r['reply']['param'] for r in errors) == {
            'native':{'items[0].id':7,'items[0].role':2},
            'corrected':{'items[0].status':1}, 'answer':{}}[group]
        again = {r['label'].split('/')[0] for r in errors}
    actual = native()
    roots, _ = receipt_shapes.graph(read(receipt_shapes.SCHEMA)['$defs'])
    assert len(actual) == 41
    assert {r['reply']['data'][0]['type'] for r in actual.values()} == roots.keys()
    for source in actual.values():
        item = source['reply']['data'][0]
        assert source['body'] == {'items':[{'id':item['id'],'type':'item_reference'}]}
    sdk = [v for v in read(vectors)['vectors'] if v['shape'] == 'conversation_item']
    assert len(sdk) == 225 and sum(v['accepted'] for v in sdk) == 30
    assert all(v['name'] in actual for v in sdk if v['accepted'])


def decisions():
    data = read(here/'results.json.gz')
    assert len(data['commands']) == len(data['logs']) == 4
    for path, count in [('serve_responses/test_receipt_shapes',4),
                        ('serve_protocol/test_generation_schema',38),('serve_responses/test_stream_client',231)]:
        log = data['logs']['tools/'+path+'.py']
        assert log.rstrip().endswith('OK') and f'Ran {count} tests' in log
    log = data['logs']['tools/serve_responses/test_stream_client.mjs']
    assert all('# '+line+'\n' in log for line in ('tests 221','pass 221','fail 0','skipped 0'))
    rows = fixtures()['rows']
    expected = {r['name']:r['expected'] for r in rows}
    assert len(expected) == len(rows) == 620 and sum(expected.values()) == 110
    oracle = data['contract']
    assert {k:v for k,v in expected.items() if k.startswith(('archive/','shape/','sdk/'))} == oracle
    assert Counter((k.partition('/')[0],v) for k,v in oracle.items()) == {
        ('archive',True):41, ('shape',True):3, ('shape',False):229, ('sdk',False):195}
    sdk = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert data['before'].keys() == data['after'].keys() == sdk
    counts, fixed = Counter(), set()
    for name in sdk:
        modes = ('sync','async') if name.startswith('python-') else ('async',)
        pending = {(mode,key) for mode in modes for key in expected}
        for old,new in zip(data['before'][name],data['after'][name],strict=True):
            assert old[:2] == new[:2] and old[3] == new[3] == 1
            mode,key = new[:2]
            pending.remove((mode,key))
            assert new[2] is expected[key]
            if old[2] != new[2]:
                assert old[2] is True and oracle[key] is False
                fixed.add(key)
            counts[(old[2],new[2])] += 1
        assert not pending
    assert counts == {(True,False):2110,(True,True):1100,(False,False):2990}
    assert Counter(k.partition('/')[0] for k in fixed) == {'shape':187,'sdk':24}


if __name__ == '__main__':
    identity()
    archives()
    decisions()
    print('PASS 29 public types, 41 native replays, 6200 SDK pairs, 2110 false accepts fixed, 494 tests')
