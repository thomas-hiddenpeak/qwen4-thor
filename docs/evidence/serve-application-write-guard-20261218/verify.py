"""Bind the 40 guarded operations to the real TLS responses and six SDKs."""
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
sys.path.insert(0,str(ROOT))
from tools.serve_audit import stored_write_matrix as matrix
from tools.serve_gateway import gateway


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def check_device(data):
    lease, thor = read('lease.json'), read('thor.json')
    events, queries, live = data['events'], data['queries'], data['after']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert thor['registered_state']==pub['desired']=='STOPPED'
    assert thor['revision']==live['registered_revision']==pub['publication_revision']==794
    assert live['registered_engine']==pub['engine'] and live['manifest']==pub['primary']
    assert len(live['protected'])==pub['protected_files']==13 and live['protected_unchanged']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['worker_returncode']==0
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==43
    assert all(q['status']=='OK' and q['pids'] in ([],[live['pid']]) for q in queries)
    assert thor['lease_released'] and thor['credentials_removed'] and thor['policy_removed']
    assert not thor['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==1
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    prior = HERE.parent/matrix.WORKSPACE
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {'include/q4t/server/application_routes.h','src/server/chat_capabilities.cpp',
               'src/server/chat_http.cpp','src/server/http_request.cpp'}
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==385
    for k in changed:
        assert sha256((ROOT/k).read_bytes()).hexdigest()==after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in native['objects']
    link = read('units-link.json')
    assert link['engine']==native['engine'] and link['linked']['libq4t_server.a']==native['server']
    for name, value in link['inputs'].items():
        assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==value
    ingress = read('ingress.json.gz')
    assert ingress['binary']==live['ingress']!=read('ingress.json.gz',prior)['binary']
    assert len(ingress['objects'])==22
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for obj in ingress['objects'].values()
               for k,v in obj['inputs'].items())


def host():
    report=read('reports.json.gz')
    logs=report['logs']
    assert not any('warning:' in v for v in logs.values())
    assert logs['native.log'].rstrip().endswith('ready '+read('native.json')['engine'])
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+read('ingress.json.gz')['binary'])
    assert logs['units-build.log'].strip()=='units '+read('units-link.json')['binary']
    assert logs['units.log'].endswith('6 tests, 6 passed, 0 failed, 0 skipped\n')
    assert len(report['commands'])==8
    total=0
    for c in report['commands']:
        if 'tools/ci/selected_unit.py' not in c:
            continue
        log=logs[c[-1]]
        total+=int(re.search(r'Ran (\d+) tests',log)[1])
        if c[-1].endswith('test_gateway.py'):
            assert log.rstrip().endswith('FAILED (failures=1)')
            assert '/v1/threads/thread_a/runs/evalrun_one' in log
            only='test_stored_write_and_agent_headers_are_scoped_in_both_configs'
            assert 'FAIL: '+only in log and only in logs['header-selection.log']
            assert logs['header-selection.log'].rstrip().endswith('OK')
        else:
            assert log.rstrip().endswith('OK')
        assert 'skipped' not in log
    assert total==119 and not logs['--check']
    assert json.loads(logs['--self-check'])['mutation_checks']==41
    assert not json.loads(logs['--self-check'])['errors']


def http(observed):
    live = observed['observation']['after']
    business = live['business']
    rows = {r['name']:r for r in business['requests']}
    assert business['model_pid']==live['pid'] and len(rows)==51
    wires = read('wire.json.gz')
    assert {key+'.wire' for key in rows} | {k+'.request' for k,v in rows.items()
                                            if v['method']=='POST'} == set(wires)
    def reply(name):
        return json.loads(wires[name+'.wire'])
    expected = {(method,path) for method in ('POST','DELETE') for path in gateway.registry_writes(method)}
    assert len(expected)==40 and expected=={(r['method'],r['template']) for r in observed['routes']}
    for i,case in enumerate(observed['routes']):
        key='guard-'+str(i)
        assert reply(key)['error']['code']==matrix.UNKNOWN
        if case['method']=='POST':
            assert wires[key+'.request']=='{}'
    assert reply('capabilities')['application_write_retry']['code']==matrix.UNKNOWN
    assert rows['missing-beta']['status']==400 and reply('missing-beta')['error']['code']=='beta_required'
    thread = reply('create')['id']
    assert thread.startswith('thread_') and rows['create']['count']==['0']
    assert reply('create')['metadata']==dict(stage='created')
    for name in ('updated','late-edit','late-delete','current','foreign','delete','gone'):
        assert rows[name]['path']=='/v1/threads/'+thread
    assert json.loads(wires['late-edit.request'])['metadata']==dict(stage='stale')
    for name in ('late-edit','late-delete'):
        assert rows[name]['count']==['2'] and rows[name]['retry']==['false']
        assert rows[name]['status']==409 and reply(name)['error']['code']==matrix.UNKNOWN
    assert reply('current')==reply('updated') and reply('current')['metadata']==dict(stage='newer')
    assert rows['current']['count']==['1'] and rows['foreign']['tenant']=='beta'
    assert rows['foreign']['status']==rows['gone']['status']==404
    assert reply('delete')['deleted'] and reply('delete')['id']==thread
    assert rows['chat']['status']==200 and business['answers']==dict(revision='794')
    choice,=reply('chat')['choices']
    assert choice['finish_reason']=='stop' and choice['message']['content'].strip()=='794'


if __name__=='__main__':
    observed = dict(observation=read('observation.json.gz'), routes=read('routes.json'),
                    clients=read('clients.json.gz'))
    check_device(observed['observation'])
    build(observed['observation']['after'])
    host()
    http(observed)
    content=matrix.with_registries(observed=observed)
    assert content.encode()==(HERE/'matrix.csv').read_bytes()
    rows=list(csv.DictReader(io.StringIO(content)))
    assert len(rows)==1580 and len({(r['path'],r['method'],r['sdk']) for r in rows
                                    if r['method']!='GET'})==63*6
    print('Verified 40 guarded writes, 51 TLS requests, 400 SDK replays, one Chat and clean shutdown.')
