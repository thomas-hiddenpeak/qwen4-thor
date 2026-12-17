"""Bind the browser writes to the real TLS responses and six SDKs."""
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
    assert len(queries)==lease['nvml_session']['completed_queries']==73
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
    prior = HERE.parent/matrix.SESSION_WRITES
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {'include/q4t/server/chatkit.h','include/q4t/server/files_http.h',
               'src/server/chat_http.cpp','src/server/files_http.cpp',
               'src/server/chatkit_client.cpp','src/server/chat_capabilities.cpp'}
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==25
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
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+read('ingress.json.gz')['binary'])
    assert logs['units-build.log'].strip()=='units '+read('units-link.json')['binary']
    assert logs['units.log'].endswith('6 tests, 6 passed, 0 failed, 0 skipped\n')
    assert {'[PASS] '+name for name in logs['targets.txt'].splitlines()}=={line for line in logs['units.log'].splitlines() if line.startswith('[PASS]')}
    assert len(report['commands'])==8
    total=0
    for cmd in report['commands']:
        if 'tools/ci/selected_unit.py' not in cmd:
            continue
        log=logs[cmd[-1]]
        total+=int(re.search(r'Ran (\d+) tests',log)[1])
        assert log.rstrip().endswith('OK')
    assert total==133 and not logs['--check']
    audit=json.loads(logs['--self-check'])
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks']==41
    assert 'SetWebpWorkerEntryForTesting' in report['initial_link']
    assert logs['peer.log'].splitlines()==list('123456')


def http(observed):
    business = observed['observation']['after']['business']
    assert len(business['requests'])==13 and business['sdk_requests']==40
    rows = {r['name']:r for r in business['requests']}
    wire = observed['wire']
    def reply(name):
        return json.loads(wire[name+'.wire'])
    for token in ('Bearer ', 'cksec_', 'ckup_', 'ckpv_'):
        assert token not in str(wire) and token not in str(observed['clients'])
    cfg = reply('capabilities')['chatkit']['write_retry']
    assert cfg['direct_upload'] and cfg['positive_count']==matrix.UNKNOWN
    assert set(cfg['except'])=={'threads.list','threads.get_by_id','items.list','input.transcribe'}
    assert rows['agent']['status']==201 and reply('agent')['id'].startswith('agent_')
    assert reply('archive')['id']==reply('agent')['id'] and reply('archive')['deleted']
    session = reply('session')
    assert session['workflow']['id']==reply('agent')['id'] and session['status']=='active'
    assert session['chatkit_configuration']['file_upload']['max_files']==10
    assert wire['create.request']==wire['duplicate-create.request']
    assert rows['create']['count']==['0'] and rows['create']['status']==200
    for key, count in [('duplicate-create','1'),('stale','2')]:
        r=rows[key]
        assert r['path']=='/v1/chatkit' and r['count']==[count] and r['retry']==['false']
        assert r['status']==409 and reply(key)['error']['code']==matrix.UNKNOWN
    assert rows['bad-shape']['status']==400 and reply('bad-shape')['error']['code']=='invalid_request'
    assert rows['revoked']['status']==401 and reply('revoked')['error']['code']=='invalid_client_secret'
    assert wire['stale.request']==wire['revoked.request']
    thread=business['answers']['thread']
    assert json.loads(wire['stale.request'])==dict(type='threads.update', params=dict(
        thread_id=thread,title='node-6.34.0-async'))
    assert rows['cancel']['path']=='/v1/chatkit/sessions/'+session['id']+'/cancel'
    assert reply('cancel')['status']=='cancelled'
    for name in ['current','listing','items']:
        assert rows[name]['count']==['1'] and rows[name]['status']==200
    events=reply('create')
    assert [e['thread']['id'] for e in events if e['type']=='thread.created']==[thread]
    assert all(e['type']!='error' for e in events)
    streamed=[e['item'] for e in events if e['type']=='thread.item.done' and
              e['item']['type']=='assistant_message']
    page=[i for i in reply('items')['data'] if i['type']=='assistant_message']
    assert len(streamed)==len(page)==1 and streamed[0]['id']==page[0]['id']
    for item in (streamed[0],page[0]):
        assert ''.join(part.get('text','') for part in item['content']).strip()==business['answers']['revision']=='794'


if __name__=='__main__':
    obs = {k:read(k+'.json.gz') for k in ('observation','clients','wire')}
    check_device(obs['observation'])
    build(obs['observation']['after'])
    host()
    http(obs)
    table=matrix.with_browser(observed=obs)
    assert table.encode()==(HERE/'matrix.csv').read_bytes()
    rows=list(csv.DictReader(io.StringIO(table)))
    assert len(rows)==2297 and len({(r['path'],r['method'],r['sdk']) for r in rows
                                    if r['method']!='GET'})==110*6
    print('Verified 53 TLS requests, 20 SDK losses, one ChatKit generation and clean shutdown.')
