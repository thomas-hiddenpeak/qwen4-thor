"""Reconcile the host validator, application handler and offline SDK evidence."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(here))
from samples import cases


def read(key, parent=here):
    raw = (parent/key).read_bytes()
    return json.loads(gzip.decompress(raw) if key.endswith('.gz') else raw)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_build():
    host = read('thor.json')
    assert host['arch']=='aarch64' and 'Thor' in host['model']
    assert host['gpu_requests']==host['model_starts']==0
    prior = here.parent/'serve-conversation-delete-retry-20261218'
    parent = read('native.json', prior)
    old, new = host['before'], host['after']
    assert old['binary']!=new['binary']
    assert old['engine']==new['prior_engine']==parent['engine']
    assert old['linked']==new['linked']==read('unit.json.gz',prior)['candidate-link']['linked']
    assert old['linked']['libq4t_server.a']==parent['server']
    assert old['manifest']==parent['source_manifest']
    assert new['manifest']==hashlib.sha256(gzip.decompress((here/'sources.json.gz').read_bytes())).hexdigest()
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    source = 'src/server/responses_item_shape.cpp'
    assert len(before)==len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}=={source}
    assert digest(root/source)==after[source]
    assert old['inputs']=={'probe.cpp':digest(here/'probe.cpp')}
    assert new['inputs']=={**old['inputs'], source:after[source]}
    client = read('readback.json',here.parent/'serve-response-control-targets-20261218')
    assert host['client']['sha256']==client['final_archive_sha256']
    assert host['client']['commit']==(here/'base.txt').read_text().strip()
    assert len(client['files'])==8 and all(digest(root/p)==h for p,h in client['files'].items())
    anchors = read('anchors.json')
    assert anchors['inventory_current'] and anchors['mutation_checks']==41 and not anchors['errors']


def check_contract():
    log = (here/'contract.log').read_text()
    assert '5 tests, 5 passed, 0 failed, 0 skipped' in log
    assert '[PASS] responses_item_errors_prefer_the_declared_type' in log
    assert '679 matched, 0 differed, 3 HTTP-only' in log
    vectors = read('tests/fixtures/responses_items/sdk_vectors.json', root)['vectors']
    lines = gzip.decompress((here/'vectors.log.gz').read_bytes()).decode().splitlines()
    assert len(lines)==679
    for vector, line in zip(vectors, lines, strict=True):
        expected = vector.get('http_accepted', vector['accepted'])
        assert line.split()[:4]==[vector['name'], '1', str(int(expected)), str(int(expected))]


def public(page):
    data = page['data']
    assert page['object']=='list' and not page['has_more']
    assert page['first_id']==data[0]['id'] and page['last_id']==data[-1]['id']
    assert len({row['id'] for row in data})==len(data)
    assert all(re.fullmatch('item_[0-9a-f]{32}', item['id']) for item in data)
    return [dict(item, id=i) for i,item in enumerate(data)]


def check_native():
    data = read('native-results.json.gz')
    raw = read('raw.json.gz')
    changes = {'call-null-id': ('items[0].type','items[0].id')}
    for role in ('user','developer','system','assistant'):
        changes[role+'-null'] = 'items[0].content','items[0].type'
        changes[role+'-null-status'] = 'items[0].content','items[0].status'
    actual, rejected, accepted = {}, {}, {}
    for case, old, new, old_raw, new_raw in zip(json.loads(json.dumps(cases())),data['before'],data['after'],
                                                raw['before'],raw['after'],strict=True):
        for row,line in ((old,old_raw),(new,new_raw)):
            status, code, value = line.split('\t')
            assert row==dict(case,status=int(status),code=code,data=json.loads(value))
        assert (old['status'],old['code'])==(new['status'],new['code'])
        key = case['case']
        if old['status']==400:
            assert old['code']=='invalid_request'
            left,right = old['data']['param'],new['data']['param']
            if left!=right:
                actual[key] = left,right
            rejected[key]=right
        else:
            assert old['status']==200 and not old['code']
            assert public(old['data'])==public(new['data'])
            accepted[key] = public(new['data'])
    assert len(accepted)==29 and len(rejected)==22 and actual==changes
    assert rejected['ambiguous']==rejected['consumed']=='items[2].call_id'
    assert rejected['wrong-program']=='items[1].call_id'
    assert [r['call_id'] for r in accepted['scope']]==['one','two','one','two']
    for flavor in ('absent','caller-null','direct','program'):
        call,out = accepted[flavor+'-selectors-null']
        assert call['call_id']==out['call_id']=='one' and call.get('caller')==out.get('caller')
        assert 'name' not in out and 'namespace' not in out
    assert accepted['image-False'][0]['content'][0]['image_url'] is None
    assert accepted['image-True'][0]['content'][0]['image_url']=='https://public.invalid/1.png'
    return data['after']


def check_sdks(rows):
    clients = read('clients.json.gz')
    assert set(clients)=={'python-2.8.1','python-2.33.0','python-3.42.1',
                         'python-3.55.1','node-6.34.0','node-7.47.0'}
    assert sorted((here/'replay.log').read_text().splitlines())==sorted(k+' 0' for k in clients)
    for name, observations in clients.items():
        modes = ('sync','async') if name.startswith('python') else ('async',)
        assert observations==[[r['case'],m,r['status'],r['data'].get('param'),['0']]
                              for m in modes for r in rows]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Verification requires the normal Python interpreter')
    check_build()
    check_contract()
    check_sdks(check_native())
    print('679 contract vectors, 51 native pairs, 9 corrected paths and 510 SDK observations verified.')
