"""Check both mutation paths, the actual TLS readback and all paired readers."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-file-list-memory-20261217'
BUNDLE = HERE.parent/'serve-chat-page-recovery-20261217'
sys.path.insert(0, str(HERE))
from cases import cases
def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==794
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==38
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==3
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] | {'libq4t_server.a':old['server']} == new['retained']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    changed = {'include/q4t/server/'+s+'.h' for s in ('chat_storage','http_framing','stored_write')}
    changed.update('src/server/'+s+'.cpp' for s in ('chat_http','chat_storage','http_response','object_worker','stored_write'))
    assert len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}==changed
    assert new['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(new['objects'])==80 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest()==after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    ingress = read('ingress.json.gz')
    assert live['ingress']==ingress['binary']!=ingress['prior']
    assert len(ingress['objects'])==22
    files={k:v for r in ingress['objects'].values() for k,v in r['inputs'].items()}
    assert len(files)==91 and 'src/service/ingress_transport.cpp' in files
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in files.items())
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = read('unit.json.gz',PRIOR)['units-link']['linked']
    for mode,pins,log in [('baseline',old,'old-link2'),('candidate',new,'after-link'),('units',new,'link-units')]:
        link=unit[mode+'-link']
        assert link['engine']==pins['engine'] and link['manifest']==pins['source_manifest']
        assert link['linked']==linked|{'libq4t_server.a':pins['server']}
        assert mode+' '+link['binary'] in logs[log+'.log']
        for name,pin in link['inputs'].items():
            assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==pin
    assert unit['baseline-link']['inputs']==unit['candidate-link']['inputs']
    assert len(set(unit['tests']))==49 and '49 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert unit['duplex_source']==sha256((ROOT/'tests/ingress_duplex_test.cpp').read_bytes()).hexdigest()
    check='ingress_requires_one_unambiguous_chat_history_field'
    assert '[FAIL] '+check in logs['duplex.log'] and '[PASS] '+check in logs['duplex2.log']
    assert '16 passed, 0 failed, 0 skipped' in logs['duplex2.log']
    assert unit['contracts']['status']=='COMMAND_FAILED' and unit['contracts']['child_returncode']==1
    assert 'clients 0' in logs['contracts.log'] and 'unit 0' in logs['contracts.log']
    assert unit['retry']['status']=='COMPLETED' and unit['retry']['child_returncode']==0
    assert all(unit[n]['nvml_session']['status']=='OK' and unit[n]['nvml_session']['worker_reaped']
               for n in ('contracts','retry'))
    assert 'ready '+new['engine'] in logs['compile.log'] and ingress['binary'] in logs['ingress.log']
    assert all('warning:' not in logs[k+'.log'] for k in ('compile','ingress','link-units','hostfix2'))
    for name,source in read('drivers.json.gz').items():
        if name.endswith('.py'):
            compile(source,name,'exec')
    for key in ('before','after'):
        assert [r[0] for r in unit[key]]==['single','batch']
        for r in unit[key]:
            a,stable,b,final=(json.loads(r[j]) for j in (1,2,3,8))
            assert [v['data'][0]['content'] for v in (a,stable,b)]==['first-A','last-A','last-B']
            assert stable['first_id']==b['first_id'] and stable!=b
            if key=='before':
                assert r[4:8]==['200','','200',''] and final==stable
            else:
                assert r[4:8]==['409','stored_write_outcome_unknown','409','object_revision_conflict'] and final==b


def business(live):
    proof=live['business']
    requests=read('requests.json.gz')
    assert proof['status']=='PASS' and requests==proof['requests'] and len(requests)==18
    wire=read('wire.json.gz')
    assert 'cancel_token' not in str(wire) and 'Bearer ' not in str(wire)
    assert len(wire)==18+sum(r['method']=='POST' for r in requests)
    def get(name, suffix='.wire'):
        return json.loads(wire[name+suffix])
    assert [r['name'] for r in requests]==[
        'create-a','first-a','edit','lookup','last-a','foreign-a','erase-a','missing','create-b',
        'first-b','last-b','old-lookup','old-edit','kept','foreign-b','online','erase-b','gone']
    cells={r['name']:r for r in requests}
    for name,r in cells.items():
        assert r['tenant']==('beta' if name.startswith('foreign') or name=='online' else 'alpha')
        assert r['keyed']==(name in ('edit','lookup','old-edit','old-lookup'))
        if name.startswith(('first-','last-')):
            assert len(r['history'])==1 and re.fullmatch('[0-9a-f]{32}',r['history'][0])
        else:
            assert not r['history']
        if name.startswith('old-'):
            assert r['status']==409 and get(name)['error']['code']=='stored_write_outcome_unknown'
            assert r['retry']==['false']
        elif name in ('foreign-a','foreign-b','missing','gone'):
            assert r['status']==404 and get(name)['error']['code']=='object_not_found'
        else:
            assert r['status']==200
    for suffix in ('a','b'):
        creation='create-'+suffix
        result=get(creation)
        assert get(creation,'.request')['request_id']==result['id']=='chatcmpl-history-thor'
        assert result['metadata']=={'test':suffix.upper()}
        pages=['first-'+suffix,'last-'+suffix]
        assert cells[pages[0]]['history']==cells[pages[1]]['history']
        msgs=get(creation,'.request')['messages']
        for i,page in enumerate(pages):
            value=get(page)
            assert cells[page]['path']==cells[page[:-1]+'a']['path']
            assert len(value['data'])==1 and value['has_more']==(i==0)
            assert value['first_id']==value['data'][0]['id']==value['last_id']==get(page[:-1]+'a')['last_id']
            assert {k:value['data'][0][k] for k in msgs[i]}==msgs[i]
        assert get('erase-'+suffix)['deleted']
    assert cells['first-a']['history']!=cells['first-b']['history']
    assert get('edit')==get('lookup')==dict(get('create-a'),metadata={'test':'edited'})
    assert get('old-lookup','.request')==get('lookup','.request')==dict(get('old-edit','.request'),q4t_replay_only=True)
    assert get('kept')==get('create-b')
    assert proof['answers']=={'create-a':'42','create-b':'43','online':'42'}
    for name,answer in proof['answers'].items():
        choice=get(name)['choices'][0]
        assert choice['finish_reason']=='stop' and choice['message']['content'].strip()==answer


def clients():
    prior,now=read('readback.json',BUNDLE),read('readback.json')
    assert prior['final_archive_sha256']==now['previous_archive_sha256']
    assert now['final_archive_sha256']=='5197bf4287eba066332bce42c439c2496348057fea3211b2f01a1dc72de87cd5'
    assert now['files'].keys()==prior['files'].keys() and len(now['files'])==8
    assert all(sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in now['files'].items())
    assert {p for p,h in now['files'].items() if prior['files'][p]!=h}==set(now['changed'])=={
        'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs'}
    data=read('clients.json.gz')
    assert data['old_helper']==read('change-validation.json',BUNDLE)['inputs']['tools/serve_chat_storage/python_client.py']
    logs=data['logs']
    assert len(logs)==len(data['commands'])==10 and not logs['check----check-semantics.log']
    audit=json.loads(logs['check----self-check.log'])
    assert not audit['errors'] and audit['inventory_current'] and audit['mutation_checks']==41
    counts={'examples-test_chat_client.py':129,'serve_chat_storage-test_contract.py':32,
            'serve_protocol-test_stored_history.py':19,'serve_protocol-test_file_inputs.py':4,
            'serve_protocol-test_client_receipts.py':23,'serve_protocol-test_bridge.py':16,
            'serve_protocol-test_chat_audio.py':9}
    for suite,n in counts.items():
        assert re.search(r'Ran '+str(n)+r' tests in .*?s\s+OK\s*$',logs['check-'+suite+'.log'])
    js=logs['check-js-test_chat_client.mjs.log']
    assert '# tests 133' in js and '# pass 133' in js and '# skipped 0' in js
    assert sum(counts.values())+133==365
    py=['2.8.1','2.33.0','3.42.1','3.55.1']
    assert set(data['current'])==set(data['previous'])=={'python-'+v for v in py}|{'python','node-6.34.0','node-7.47.0'}
    tests=cases()
    assert len(tests)==19
    totals=Counter()
    for sdk,reports in data['current'].items():
        modes={'stdlib'} if sdk=='python' else {'node'} if sdk.startswith('node-') else {'sync','async'}
        assert set(reports)==set(data['previous'][sdk])==modes
        for mode,report in reports.items():
            old=data['previous'][sdk][mode]
            assert set(old)=={'a','b','a-b'} and set(report)==set(tests)
            for key,case in tests.items():
                row=report[key]
                assert row['outcome']==case['outcome']
                assert row['requests']==[['GET',s['query']] for s in case['steps']]
                totals[row['outcome']]+=1
                totals['gets']+=len(row['requests'])
                if key in old:
                    assert old[key]['requests']==row['requests'] and old[key]['outcome']=='ok'
            assert report['a-b']['outcome']=='invalid'
    assert totals==dict(gets=440,ok=55,invalid=154)


if __name__=='__main__':
    data=read('observation.json.gz')
    service(data)
    build(data['after'])
    business(data['after'])
    clients()
    print('49 storage + 16 transport + 365 client/contract tests, 209 new and 33 old reader cases, 18 TLS requests, rev794 unchanged')
