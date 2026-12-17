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

PRIOR = HERE.parent / matrix.AGENTS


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
    assert thor['model_starts'] == 0 and thor['tls_servers'] == 2 and thor['reaped']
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
        'agent_environment', 'agent_session_http', 'chat_capabilities', 'chat_http', 'http_request')}
    changed.add('include/q4t/server/agent_environment.h')
    assert {k for k in before if before[k]!=after[k]} == changed
    assert native['changed'] == {k:[before[k],after[k]] for k in changed}
    assert len(native['objects']) == 75
    for name in changed:
        assert digest(ROOT/name) == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in native['objects']
    ingress = read('ingress.json.gz')
    old_objects = read('ingress.json.gz', PRIOR)['objects']
    assert ingress['binary'] == thor['native'] and len(ingress['objects']) == 22
    assert {k for k,v in ingress['objects'].items() if old_objects[k]!=v} == {
        'CMakeFiles/q4t_ingress.dir/src/server/http_request.cpp.o',
        'CMakeFiles/q4t_ingress.dir/src/service/ingress_main.cpp.o'}
    assert all(digest(ROOT/k)==v for obj in ingress['objects'].values() for k,v in obj['inputs'].items())
    drivers = read('drivers.json.gz')
    fixture = (ROOT/'tools/serve_responses/test_files_transport.py').read_bytes()
    selection = b'if history_objects is not None and not vector_fixture else'
    assert fixture.count(selection) == 1
    seeded = fixture.replace(selection, selection[:-5]+b' and not environment_fixture else')
    assert sha256(seeded).hexdigest() == drivers['seeded-stack.sha256'].strip()
    assert len([r for r in drivers['seeded-stack.diff'].splitlines() if r.startswith('+ ')]) == 1
    return thor


def checks(thor):
    reports = read('reports.json.gz')
    logs = reports['logs']
    assert all('warning:' not in x for x in logs.values())
    assert logs['native.log'].rstrip().endswith('ready '+thor['engine'])
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+thor['native'])
    assert logs['units-build.log'].strip() == 'units '+thor['cpu_fixture']
    assert len(reports['commands']) == 9
    suites = [logs[c[-1]] for c in reports['commands'] if 'tools/ci/selected_unit.py' in c]
    assert all(s.rstrip().endswith('OK') and 'skipped' not in s for s in suites)
    assert sum(int(re.search(r'Ran (\d+) tests',s)[1]) for s in suites) == 157
    assert json.loads(logs['--self-check'])['mutation_checks'] == 41
    assert json.loads(logs['--self-check'])['errors'] == [] and not logs['--check']
    tests = (HERE/'units.log').read_text()
    assert set(logs['targets.txt'].splitlines()) == set(re.findall(r'^\[PASS\] (\w+)$', tests, re.M))
    assert tests.rstrip().endswith('14 tests, 14 passed, 0 failed, 0 skipped')


def verify_state(thor, observed):
    c = observed['control']
    assert c['binary'] == thor['cpu_fixture'] and c['ingress'] == thor['native']
    assert c['stopped'] == [dict(core=0,entry=0,error='None')]*2
    seed, rows, paths = c['seed'], c['checks'], c['paths']
    assert [r['status'] for r in rows] == [200]*7 + [404,200,404,200,404,201,200] + [409]*4
    assert [r['method'] for r in rows] == ['GET']*7 + [
        'DELETE','DELETE','GET','DELETE','GET','POST','GET'] + ['POST']*4
    assert rows[:3] == rows[3:6]
    assert [r['path'] for r in rows[:3]] == [paths['session'],paths['artifact']+'/content',paths['file']]
    assert rows[1]['wire'] == 'q4t'
    assert json.loads(rows[0]['wire'])['id'] == seed['session_id']
    assert json.loads(rows[2]['wire'])['data'][0]['path'] == seed['path']
    assert [r['path'] for r in rows[7:14]] == [paths['artifact']]*3+[paths['session']]*2+[paths['file']]*2
    assert rows[7]['peer'] and rows[8]['retry'] == rows[12]['retry'] == 0
    for n,key in [(8,'id'),(10,'session_id')]:
        result = json.loads(rows[n]['wire'])
        assert result['deleted'] and result['id'] == seed[key]
    file = json.loads(rows[12]['wire'])
    assert file['path'] == '/workspace/change' and file in json.loads(rows[13]['wire'])['data']
    assert [r['peer'] for r in rows[14:]] == [False,False,True,False]
    assert all(r['retry'] == 1 and r['path'] == paths['prewarm'] for r in rows[14:])
    assert [r['key'] for r in rows[14:]] == [None,'unused']+['node-6.34.0-async']*2
    assert [json.loads(r['wire'])['error']['code'] for r in rows[14:]] == [
        matrix.UNKNOWN]*3+['idempotency_key_conflict']


if __name__ == '__main__':
    device = check_build()
    checks(device)
    observations = read('tls.json.gz')
    verify_state(device, observations)
    text = matrix.with_workspaces(observed=observations)
    assert text.encode() == (HERE/'matrix.csv').read_bytes()
    entries = list(csv.DictReader(io.StringIO(text)))
    assert len(entries) == 1180
    assert len({(r['method'],r['path'],r['sdk']) for r in entries if r['method']!='GET'}) == 138
    print('Verified 14 native cases, 157 host tests, 41 mutations, 40 SDK retries and 18 TLS controls.')
