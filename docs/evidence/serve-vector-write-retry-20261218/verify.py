"""Verify the local Thor observations without a model, network or SDK."""
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit import stored_write_matrix as matrix

PRIOR = HERE.parent / matrix.REGISTRIES


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def check_build():
    thor = read('thor.json')
    issued = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert thor['revision'] == issued['publication_revision'] == 794
    assert thor['desired'] == issued['desired'] == 'STOPPED'
    assert thor['protected_files'] == issued['protected_files'] == 13
    assert thor['model_starts'] == 0 and thor['tls_servers'] == 1 and thor['reaped']
    assert thor['optional'] == read('thor.json', HERE.parent/'serve-gateway-write-headers-20261218')['optional']
    native, old = read('native.json'), read('native.json', PRIOR)
    build = read('units-link.json')
    assert native['engine'] == thor['engine'] == build['engine']
    assert build['binary'] == thor['cpu_fixture']
    assert build['linked']['libq4t_server.a'] == native['server']
    assert native['prior'] == old['engine'] and native['prior_server'] == old['server']
    assert native['prior_protocol'] == old['protocol'] != native['protocol']
    assert all(digest((ROOT if '/' in k else HERE)/k) == v for k,v in build['inputs'].items())
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    assert len(after) == 1157 and before.keys() == after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == native['source_manifest']
    changed = {'src/server/'+s+'.cpp' for s in (
        'vector_store_api', 'chat_capabilities', 'chat_http', 'http_request')}
    changed.update(['include/q4t/server/application_routes.h','include/q4t/server/vector_store_api.h'])
    assert {k for k in before if before[k]!=after[k]} == changed
    assert native['changed'] == {k:[before[k],after[k]] for k in changed}
    assert len(native['objects']) == 385
    for name in changed:
        assert digest(ROOT/name) == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in native['objects']
    ingress = read('ingress.json.gz')
    assert ingress['binary'] == thor['native'] and len(ingress['objects']) == 22
    assert all(digest(ROOT/k) == v for obj in ingress['objects'].values()
               for k,v in obj['inputs'].items())
    return thor


def checks(thor):
    reports = read('reports.json.gz')
    logs = reports['logs']
    assert all('warning:' not in text for text in logs.values())
    assert logs['native.log'].rstrip().endswith('ready '+thor['engine'])
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+thor['native'])
    assert logs['units-build.log'].strip() == 'units '+thor['cpu_fixture']
    assert len(reports['commands']) == 8
    suites = [logs[c[-1]] for c in reports['commands'] if 'tools/ci/selected_unit.py' in c]
    assert sum(int(re.search(r'Ran (\d+) tests',s)[1]) for s in suites) == 124
    gateway = logs['tools/serve_gateway/test_gateway.py']
    assert all(s.rstrip().endswith('OK') and '... skipped' not in s for s in suites if s != gateway)
    assert gateway.rstrip().endswith('OK (skipped=5)')
    missing = re.findall(r'^(test_\w+) .*? \.\.\. skipped',gateway,re.M)
    peers = (HERE/'peers.log').read_text()
    passed = re.findall(r'^(test_\w+) .*? \.\.\. ok$',peers,re.M)
    assert len(missing)==len(passed)==5 and set(missing)==set(passed) and peers.rstrip().endswith('OK')
    assert json.loads(logs['--self-check'])['mutation_checks'] == 41
    assert json.loads(logs['--self-check'])['errors'] == [] and not logs['--check']
    tests = (HERE/'units.log').read_text()
    assert set(logs['targets.txt'].splitlines()) == set(re.findall(r'^\[PASS\] (\w+)$',tests,re.M))
    assert tests.rstrip().endswith('4 tests, 4 passed, 0 failed, 0 skipped')


def business(data):
    checks = data['records']
    labels = ['source','create','attach','initial-0','detach','missing','reattach','new-0',
              'rename','delayed-delete','survived','check-file','check-store','list',
              'isolated','search','fresh','remove','removed','erase','absent','source-retained','clean']
    assert labels == [r['name'] for r in checks]
    raw = {r['name']:r for r in checks}
    body = {name:json.loads(r['wire']) for name,r in raw.items()}
    missing = {'missing','isolated','removed','absent'}
    for name, record in raw.items():
        expected = 404 if name in missing else 409 if name=='delayed-delete' else 200
        assert record['status']==expected
    store, file = data['store'], data['file']
    path = '/v1/vector_stores/'+store
    assert body['source']['id']==body['source-retained']['id']==file and body['create']['id']==store
    assert body['initial-0']['attributes']=={'stage':'old'}
    assert raw['reattach']['path']==raw['attach']['path']==path+'/files'
    assert raw['reattach']['body']['file_id']==raw['attach']['body']['file_id']==file
    assert body['new-0']==body['check-file'] and body['fresh']['attributes']=={'stage':'fresh'}
    assert body['check-store']['name']=='current' and [r['id'] for r in body['list']['data']]==[store]
    assert raw['search']['path']==path+'/search' and raw['search']['count']==1
    hit, = body['search']['data']
    assert hit['file_id']==file and hit['attributes']=={'stage':'new'}
    assert data['text']=='Project record: q4t registered release 794.\n'
    assert hit['content']==[{'type':'text','text':data['text']}]
    for key, target in [('detach',file), ('remove',file), ('erase',store), ('clean',file)]:
        assert body[key]['id']==target and body[key]['deleted'] is True


if __name__=='__main__':
    checks(check_build())
    observed = read('tls.json.gz')
    business(observed)
    table = matrix.with_vectors(observed=observed)
    assert table.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 1895 and len({(r['method'],r['path'],r['sdk']) for r in rows
                                      if r['method']!='GET'}) == 70*6
    assert len({r['sdk'] for r in rows[1825:]}) == 6
    assert all(r['evidence']==HERE.name and r['source']=='cpu_tls_sdk' for r in rows[1825:])
    print('Verified 70 TLS SDK retries, 23 control requests, 4 native and 124 host tests.')
