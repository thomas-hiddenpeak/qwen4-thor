"""Bind the 28 guarded operations to the real TLS responses and six SDKs."""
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
    assert len(queries)==lease['nvml_session']['completed_queries']==49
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
    prior = HERE.parent/matrix.FILE_RESOURCES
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
    report = read('reports.json.gz')
    logs = report['logs']
    assert not any('warning:' in v for v in logs.values())
    assert logs['native.log'].rstrip().endswith('ready '+read('native.json')['engine'])
    assert logs['ingress2.log'].rstrip().endswith('ingress 22 '+read('ingress.json.gz')['binary'])
    assert logs['units-build.log'].strip()=='units '+read('units-link.json')['binary']
    assert logs['units.log'].endswith('7 tests, 7 passed, 0 failed, 0 skipped\n')
    assert {'[PASS] '+name for name in logs['targets.txt'].splitlines()}==set(logs['units.log'].splitlines()[:-1])
    assert len(report['commands'])==10
    total=0
    for cmd in report['commands']:
        if 'tools/ci/selected_unit.py' not in cmd:
            continue
        log=logs[cmd[-1]]
        total+=int(re.search(r'Ran (\d+) tests',log)[1])
        assert log.rstrip().endswith('OK')
    assert total==144 and not logs['--check']
    audit=json.loads(logs['--self-check'])
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks']==41
    assert '429 != 200' in report['initial']['initial-gateway.log']
    assert 'NameError' in report['initial']['gateway-fixture-import.log']


def http(observed):
    business=observed['observation']['after']['business']
    assert len(business['requests'])==41 and not business['errors'] and business['status']=='PASS'
    rows={r['name']:r for r in business['requests']}
    wire=observed['wire']
    def reply(name):
        return json.loads(wire[name+'.wire'])
    expected={(verb,path) for verb in ('POST','DELETE') for path in gateway.session_writes(verb)}
    assert len(expected)==28 and expected=={(r['method'],r['template']) for r in observed['routes']}
    assert not any(token in value for value in wire.values() for token in ('Bearer ','cksec_','ek_'))
    assert reply('capabilities')['session_resource_retry']['positive_count']==matrix.UNKNOWN
    for name,status,code in [('missing-beta',400,'beta_required'),('unauthorized',401,'gateway_unauthorized')]:
        assert rows[name]['status']==status and rows[name]['count']==['1']
        assert reply(name)['error']['code']==code
    assert rows['agent']['status']==201 and reply('agent')['id'].startswith('agent_')
    assert reply('archive')['id']==reply('agent')['id'] and reply('archive')['deleted']
    session=reply('lost-session-0')['id']
    assert reply('cancel')==reply('recancel') and reply('cancel')['id']==session
    assert reply('recancel')['status']=='cancelled'
    for name,count in [('cancel',[]),('recancel',['2'])]:
        r=rows[name]
        assert r['path']=='/v1/chatkit/sessions/'+session+'/cancel' and r['status']==200 and r['count']==count
    assert rows['threads']['status']==200 and rows['threads']['count']==['2']
    assert reply('threads')['data']==[]
    assert rows['chat']['tenant']=='beta' and rows['chat']['status']==200
    choice,=reply('chat')['choices']
    assert business['answers']==dict(revision='794') and choice['finish_reason']=='stop'
    assert choice['message']['content'].strip()=='794'


if __name__=='__main__':
    observed = dict(observation=read('observation.json.gz'), routes=read('routes.json'),
                    clients=read('clients.json.gz'), wire=read('wire.json.gz'))
    check_device(observed['observation'])
    build(observed['observation']['after'])
    host()
    http(observed)
    content=matrix.with_sessions(observed=observed)
    assert content.encode()==(HERE/'matrix.csv').read_bytes()
    rows=list(csv.DictReader(io.StringIO(content)))
    assert len(rows)==2277 and len({(r['path'],r['method'],r['sdk']) for r in rows
                                    if r['method']!='GET'})==108*6
    print('Verified 28 guard routes, 41 TLS requests, two lost replies, 280 SDK replays and cleanup.')
