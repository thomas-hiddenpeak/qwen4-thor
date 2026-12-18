"""Validate vector ingestion admission, lease lifetime, isolated pressure and the TLS exchange."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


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
    assert len(queries)==lease['nvml_session']['completed_queries']>0
    assert all(q['status']=='OK' and q['pids'] in ([],[live['pid']]) for q in queries)
    assert thor['lease_released'] and thor['credentials_removed'] and thor['policy_removed']
    assert not thor['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==2
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    prior = HERE.parent/'serve-vector-search-memory-20261218'
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {'src/server/vector_jobs.cpp'}
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==9
    for k in changed:
        assert sha256((ROOT/k).read_bytes()).hexdigest()==after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in native['objects']
    link = read('units-link.json')
    assert link['engine']==native['engine'] and link['linked']['libq4t_server.a']==native['server']
    for name, value in link['inputs'].items():
        assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==value
    ingress = read('ingress.json.gz')
    assert ingress['binary']==live['ingress']
    assert ingress==read('ingress.json.gz',prior)
    assert len(ingress['objects'])==22
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for obj in ingress['objects'].values()
               for k,v in obj['inputs'].items())


def host():
    logs=read('reports.json.gz')['logs']
    audit=json.loads(logs['--self-check'])
    assert audit['inventory_current'] and audit['mutation_checks']==41 and not audit['errors']
    native=read('native.json')
    assert logs['build.log'].count('\nbuilt ')==9
    assert 'ready '+native['engine'] in logs['build.log']
    before,after=read('baseline-link.json'),read('units-link.json')
    assert before['engine']==native['prior'] and before['linked']['libq4t_server.a']==native['prior_server']
    assert before['inputs'].keys()==after['inputs'].keys()
    changed={'src/server/vector_jobs.cpp'}
    assert {k for k,v in before['inputs'].items() if v!=after['inputs'][k]}==changed
    assert before['inputs']['src/server/vector_jobs.cpp']==native['changed']['src/server/vector_jobs.cpp'][0]
    failed=[r.split()[1] for r in logs['before.log'].splitlines() if r.startswith('[FAIL] ')]
    assert failed==logs['repro.txt'].splitlines() and len(set(failed))==2
    assert logs['before.log'].endswith('2 tests, 0 passed, 2 failed, 0 skipped\n')
    assert logs['before.log'].count('calls == 0 && pressure && reads == 1')==2
    passed=[r.split()[1] for r in logs['units.log'].splitlines() if r.startswith('[PASS] ')]
    assert set(failed)<=set(passed) and len(set(passed))==20
    assert sorted(passed)==sorted(logs['targets.txt'].splitlines())
    assert logs['units.log'].endswith('20 tests, 20 passed, 0 failed, 0 skipped\n')


def tls(live):
    b,wire=live['business'],read('wire.json.gz')
    assert b['model_pid']==live['pid'] and b['status']=='PASS' and b['no_kernel_pressure']
    calls=b['requests']
    assert [r['name'] for r in calls]==['upload','enqueue','pending','online','done','content']
    assert all(r['tenant']=='alpha' and r['status']==200 for r in calls)
    replies={r['name']:json.loads(wire[r['name']+'.wire']) for r in calls}
    id_=replies['upload']['id']
    assert json.loads(wire['enqueue.request'])['file_ids']==[id_]
    path='/v1/vector_stores/'+replies['enqueue']['id']+'/files/'+id_
    assert calls[2]['path']==calls[4]['path']==path and calls[5]['path']==path+'/content'
    assert replies['pending']['status']=='in_progress' and replies['pending']['last_error'] is None
    assert replies['pending']['id']==replies['done']['id']==id_
    assert replies['done']['status']=='completed'
    text=replies['content']['data'][0]['text']
    assert text in wire['upload.request'] and replies['done']['usage_bytes']==len(text.encode())+4096
    pub=read('issued.json',HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert json.loads(text)=={k:pub[k] for k in ('publication_revision','status','engine')}
    first=b['waiting_claim']
    assert first['attempts']==1 and first['state']=='running' and len(first['token_sha256'])==64
    assert b['final_claim']==dict(first,state='terminal')
    rows={r['label']:r for r in b['observations']}
    assert rows['baseline']['embedding']['state']=='configured'
    for name in ['saved','limited','waiting','guarded','online','drained','complete']:
        row=rows[name]
        assert row['ready']==200 and row['optional']==rows['baseline']['optional']
        assert not row['active'] and not row['body'] and row['events']==rows['baseline']['events']
        assert not row['embedding']['load_failures'] and not row['ingestion']['errors']
        assert row['objects']['workers_started']==1 and not row['objects']['controller_failures']
    assert b['cold_admission']==rows['saved']['optional']+(512<<20)+2*1191586416
    assert rows['limited']['headroom']>b['cold_admission']>rows['waiting']['headroom']
    for name in ['waiting','guarded','online']:
        row=rows[name]
        assert row['ingestion']['memory_waiting']==row['ingestion']['owned']==1
        assert row['ingestion']['memory_deferrals']>=1 and not row['ingestion']['active']
        assert row['embedding']['state']=='metadata_ready' and row['embedding']['load_attempts']==1
        assert row['limit']==rows['limited']['limit']
    assert rows['guarded']['prompt']==rows['guarded']['generated']==0
    choice=replies['online']['choices'][0]
    assert choice['message']['content'].strip()=='42' and choice['finish_reason']=='stop'
    assert rows['online']['generated']==rows['complete']['generated']>0
    assert rows['complete']['prompt']>rows['online']['prompt']>0
    final=rows['complete']
    assert final['embedding']['state']=='ready' and not final['ingestion']['owned']
    assert not final['ingestion']['memory_waiting'] and final['limit']==rows['baseline']['limit']
    assert sum('reason=execution_complete ' in s for s in live['trace'])==1


if __name__=='__main__':
    log=read('observation.json.gz')
    check_device(log)
    build(log['after'])
    host()
    tls(log['after'])
    print('Verified two initial failures, 20 cases, post-tokenization wait and one native execution')
