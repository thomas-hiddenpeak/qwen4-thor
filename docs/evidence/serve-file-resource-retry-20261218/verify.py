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

PRIOR = HERE.parent / matrix.VECTORS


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
    assert thor['model_starts'] == 0 and thor['tls_servers'] == 5 and thor['reaped']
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
        'files_http', 'chat_capabilities', 'http_request')}
    changed.add('include/q4t/server/application_routes.h')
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
    assert sum(int(re.search(r'Ran (\d+) tests',s)[1]) for s in suites) == 127
    assert all(s.rstrip().endswith('OK') and '... skipped' not in s for s in suites)
    assert json.loads(logs['--self-check'])['mutation_checks'] == 41
    assert json.loads(logs['--self-check'])['errors'] == [] and not logs['--check']
    tests = (HERE/'units.log').read_text()
    assert set(logs['targets.txt'].splitlines()) == set(re.findall(r'^\[PASS\] (\w+)$',tests,re.M))
    assert tests.rstrip().endswith('5 tests, 5 passed, 0 failed, 0 skipped')


def first_runs(data):
    initial = read('initial.json.gz')
    old, new = json.loads(initial['pilot/units-link.json']), read('units-link.json')
    assert old['linked'] == new['linked'] and old['engine'] == new['engine']
    assert old['inputs'].keys() == new['inputs'].keys()
    assert [k for k in old['inputs'] if old['inputs'][k]!=new['inputs'][k]] == ['entry.cpp']
    assert sha256(initial['pilot/entry.cpp'].encode()).hexdigest() == old['inputs']['entry.cpp']
    assert 'MaybeRunSkillWorker' not in initial['pilot/entry.cpp']
    for path in (HERE/'entry.cpp', ROOT/'src/main.cpp', ROOT/'tests/test_main.cpp'):
        assert 'MaybeRunSkillWorker' in path.read_text()
    assert initial['pilot/stack/backend.log'].count('status=503 error=skill_worker_failed') == 3
    assert initial['sdk-b/stack/backend.log'].count('status=400 error=invalid_request') == 1
    assert 'Expected a base64 ZIP' in initial['sdk-b/python-2.33.0.err']
    assert data['pilot']['status']=='PENDING' and len(data['pilot']['clients']) == 3
    assert all(v is None for v in data['pilot']['clients'].values())
    assert all(r['closed'] for r in data.values())


def business(data):
    control = data['control']
    assert control['status']=='PASS'
    records = control['records']
    labels = ['no-orphans']*2+['retained']+['late-file','intact','isolated','intentional']*2+[
        'paused-skill','create','paused-version','new-version','late-default','late-removal',
        'survived','skill-isolated','remove-skill','workspace','paused-copy','no-copy','close',
        'create-file','replay-file','clean-file']+['empty']*3
    assert labels == [r['label'] for r in records]
    body = [json.loads(r['wire']) for r in records]
    for i,(r,b) in enumerate(zip(records,body)):
        assert r['paused'] == (i in (11,13,21))
        assert r['other'] == (i in (5,9,18))
        if i in (3,7,11,13,15,16,21):
            assert r['count']==1 and r['status']==409 and r['stop']==['false']
            assert b['error']['code']==matrix.UNKNOWN
        elif r['other']:
            assert r['status']==404 and b['error']['code']=='object_not_found'
        else:
            assert r['status']==200 and not r['stop']
        if i in (0,1,22,27,28,29):
            assert b['data']==[] and not b['has_more']
        if i in (6,10,19,23,26):
            assert b['deleted'] and r['path'].endswith('/'+b['id'])
    pending = {d['file'] for d in data['sdk-b']['inputs']['python-2.33.0'].values()}
    assert pending == {r['id'] for r in body[2]['data']} == {body[4]['id'],body[8]['id']}
    for i in (3,7):
        assert {r['path'] for r in records[i:i+4]} == {'/v1/files/'+body[i+1]['id']}
        assert records[i+3]['count']==0
    assert body[12]['id']==body[14]['skill_id']==body[17]['id']==body[19]['id']
    assert body[12]['default_version']=='1'
    assert body[14]['version']==body[17]['latest_version']==body[17]['default_version']=='2'
    assert {r['path'] for r in records[15:20]}=={'/v1/skills/'+body[12]['id']}
    assert [records[i]['method'] for i in (15,16)]==['POST','DELETE']
    assert body[20]['id']==body[23]['id']
    assert records[21]['path']==records[22]['path']=='/v1/containers/'+body[20]['id']+'/files'
    assert records[24]['key']==records[25]['key']=='q4t-fixture'
    assert records[24]['count']==0 and records[25]['count']==1
    assert body[24]==body[25] and body[25]['id']==body[26]['id']
    for run,absent,empty in [('sdk-a',15,3),('sdk-b',9,0),('sdk-c',6,3)]:
        items = data[run]['records']
        removed = {r['path'] for r in items if r['status']==404 and r['method']=='GET'}
        assert len(removed)==absent
        assert sum(r['label']=='empty' and r['status']==200 and not json.loads(r['wire'])['data']
                   for r in items)==empty


if __name__ == '__main__':
    checks(check_build())
    observed = read('tls.json.gz')
    first_runs(observed)
    business(observed)
    table = matrix.with_file_resources(observed=observed)
    assert table.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 1995 and len({(r['method'],r['path'],r['sdk']) for r in rows
                                      if r['method']!='GET'}) == 80*6
    assert len({r['sdk'] for r in rows[1895:]}) == 6
    assert all(r['evidence']==HERE.name and r['source']=='cpu_tls_sdk' for r in rows[1895:])
    print('Verified 100 TLS SDK retries, 30 control requests, 5 native and 127 host tests.')
