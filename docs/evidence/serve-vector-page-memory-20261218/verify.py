"""Validate page selection, lease lifetime, isolated pressure and the TLS exchange."""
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
    assert len(queries)==lease['nvml_session']['completed_queries']==48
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
    prior = HERE.parent/'serve-response-media-sources-20261218'
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {
        'include/q4t/server/vector_jobs.h',
        'src/server/chat_server.cpp',
        'src/server/vector_jobs.cpp',
        'include/q4t/server/vector_store_api.h',
        'include/q4t/server/vector_stores.h',
        'src/server/chat_http.cpp',
        'src/server/vector_file_page.cpp',
        'src/server/vector_store_api.cpp',
        'src/server/vector_store_batches.cpp',
        'src/server/vector_store_files.cpp',
        'src/server/vector_stores.cpp',
        'src/server/vector_stores_internal.cpp',
        'src/server/vector_stores_internal.h',
    }
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==126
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
    report = read('reports.json.gz')
    logs = report['logs']
    assert not any('warning:' in v for v in logs.values())
    assert logs['build.log'].rstrip().endswith('ready '+read('native.json')['engine'])
    old_link=read('before-wrap-link.json')
    assert old_link['engine']==read('units-link.json')['engine']
    test='tests/server_vector_jobs_test.cpp'
    assert sha256((ROOT/test).read_bytes().replace(
        b'query,\n                          OptionalMemoryLease* lease) {',
        b'query, OptionalMemoryLease* lease) {')).hexdigest()==old_link['inputs'][test]
    assert logs['units-build.log'].strip()=='units '+old_link['binary']
    assert logs['recheck.log'].endswith('1 tests, 1 passed, 0 failed, 0 skipped\n')
    assert logs['relink.log'].strip()=='units '+read('units-link.json')['binary']
    assert logs['initial/units.log'].endswith('23 tests, 23 passed, 0 failed, 0 skipped\n')
    assert logs['injection/units.log'].endswith('16 tests, 15 passed, 1 failed, 0 skipped\n')
    assert logs['units.log'].endswith('16 tests, 16 passed, 0 failed, 0 skipped\n')
    passed = {line for line in logs['units.log'].splitlines() if line.startswith('[PASS]')}
    assert len(passed)==16 and passed=={'[PASS] '+n for n in logs['targets.txt'].splitlines()}
    assert '[PASS] vector_api_page_budget_follows_projection_and_response_lifetime' in passed
    assert len(report['commands'])==2 and not logs['--check-semantics']
    audit=json.loads(logs['--self-check'])
    assert audit['inventory_current'] and audit['mutation_checks']==41 and audit['errors']==[]
    assert 'generated contract drift' in logs['check----check-semantics.log']
    assert 'DeferGrammarReapingForTesting' in logs['initial-link-failure.log']
    diff=read('differential.json.gz')
    native=read('native.json')
    first=diff['initial']
    for k in ('src/server/chat_server.cpp','src/server/vector_jobs.cpp','include/q4t/server/vector_jobs.h'):
        assert k in native['changed'] and k not in first['changed']
    assert all(native['changed'][k]==v for k,v in first['changed'].items())
    for name in ('link','previous_link','pressure_link','settled_link'):
        pin=diff[name]
        prior=name=='previous_link'
        basis=native if name=='settled_link' else first
        assert pin['engine']==basis['prior' if prior else 'engine']
        assert pin['linked']['libq4t_server.a']==basis['prior_server' if prior else 'server']
        for k,v in pin['inputs'].items():
            assert sha256((HERE/k).read_bytes()).hexdigest()==v

    def records(name):
        rows={}
        for line in diff[name].splitlines():
            kind,ok,count,status,code,calls,tree,wire,held=line.split()
            rows[kind,int(ok),int(count)]=(int(status),code,int(calls),int(tree),int(wire),int(held))
        return rows

    old,new=records('previous/actual.txt'),records('actual.txt')
    assert len(old)==len(new)==12 and old.keys()==new.keys()
    for k,prev in old.items():
        _,ok,n=k
        current=new[k]
        assert prev[:3]==(200,'ok',0) and prev[-1]==current[-1]==0
        if n==1:
            assert current==prev and prev[3]<65536
        else:
            assert prev[4]<65536<prev[3]
            if ok:
                assert current[2]>1 and prev[3:]==current[3:] and current[:2]==(200,'ok')
            else:
                assert current[:3]==(503,'vector_page_memory_exhausted',1)
    # Exact TLS records, including the 17th store. Start the object
    # worker against the live budget, then exclude its fixed reservation.
    sweep=records('pressure.txt')
    assert len(sweep)==42
    for (kind,ok,n),v in sweep.items():
        assert v[-1]==2**31
        if ok or n<=2:
            assert v[:2]==(200,'ok')
        elif kind=='collection' and n>=17:
            assert v[:2]==(503,'object_reply_memory_exhausted')
        else:
            assert v[:2]==(503,'vector_page_memory_exhausted')
    final=records('settle.txt')
    assert final.keys()==sweep.keys()
    for k,v in final.items():
        assert v[:2]==sweep[k][:2] and v[-1]==0


def earlier():
    abort=read('interrupted.json.gz')
    assert abort['lease']['status']=='ENV_ABORT'
    assert len(abort['loaded'])==1 and not abort['requests']
    assert abort['queries'][-1]['status']=='TIMEOUT'
    assert abort['cleanup']['domain_removed'] and abort['events'][-1]['event']=='lease_released'
    initial=read('first-pressure.json.gz')
    later=read('ingestion-failure.json.gz')
    for record,count in [(initial,4),(later,22)]:
        row=record['observed']
        assert row['protected_unchanged'] and row['ports_free'] and row['model_exit']==0
        assert row['engine']==read('differential.json.gz')['initial']['engine']
        assert record['removed'] and record['lease']['status']=='COMMAND_FAILED'
        assert len(row['business']['requests'])==count
    assert json.loads(initial['frames']['collection-refused.wire'])['error']['code']=='object_reply_memory_exhausted'
    frames=later['frames']
    def failed(stage):
        return sum(r['file_counts']['failed'] for r in json.loads(frames['collection-'+stage+'.wire'])['data'])
    assert failed('full')==0 and failed('recovered')==2
    assert sum(v['status']=='failed' for v in later['changed'])==2


def tls(row):
    business=row['business']
    assert business['status']=='PASS' and row['read_only_records']==66
    assert business['no_kernel_pressure'] and business['ingestion_attempts']==1
    assert business['model_pid']==row['pid']!=business['ingress_pid']
    wires=read('wire.json.gz')
    replies={k[:-5]:json.loads(v) for k,v in wires.items() if k.endswith('.wire')}
    requests={r['name']:r for r in business['requests']}
    assert requests.keys()==replies.keys() and len(requests)==len(business['requests'])==29
    for name,r in requests.items():
        expected = (503 if name.endswith(('-ipc','-refused')) else
                    404 if name=='foreign' else 200)
        assert r['status']==expected
        if expected==503:
            assert set(replies[name])=={'error'}
            assert replies[name]['error']['code']==(
                'object_reply_memory_exhausted' if name.endswith('-ipc') else 'vector_page_memory_exhausted')
    for group,count in [('collection',17),('members',16),('batch',16)]:
        assert wires[group+'-full.wire']==wires[group+'-recovered.wire']
        data=replies[group+'-full']['data']
        assert len(data)==len({v['id'] for v in data})==count
        assert replies[group+'-small']['data']==data[:1]
        assert replies[group+'-earlier']==replies[group+'-later']
        assert replies[group+'-later']['data']==data[1:3]
        assert replies[group+'-later']['has_more']
        if group!='collection':
            assert not replies[group+'-none']['data']
    assert replies['batch-full']==replies['members-full']
    assert not replies['peer']['data'] and replies['foreign']['error']['code']=='object_not_found'
    assert requests['peer']['tenant']==requests['online']['tenant']=='beta'
    assert requests['collection-full']['tenant']=='alpha'
    answer=replies['online']['choices'][0]
    assert answer['message']['content'].strip()=='42' and answer['finish_reason']=='stop'
    assert replies['pending']['id']==replies['done']['id']==replies['upload']['id']
    assert replies['pending']['status']=='in_progress' and replies['pending']['last_error'] is None
    assert replies['done']['status']=='completed' and replies['done']['usage_bytes']>0
    pub=read('issued.json',HERE.parent/'serve-combined-delivery-20261217')['publication']
    text=replies['content']['data'][0]['text']
    assert text in wires['upload.request']
    assert json.loads(text)=={k:pub[k] for k in ('publication_revision','status','engine')}
    obs={r['label']:r for r in business['observations']}
    for key in ('saved','waiting','guarded','online','drained','complete'):
        v=obs[key]
        assert v['ready']==200 and not v['body'] and not v['active']
        assert v['objects']['workers_started']==1 and not v['objects']['controller_failures']
        assert v['optional']==obs['baseline']['optional'] and v['events']==obs['baseline']['events']
    for key in ('waiting','guarded','online'):
        assert obs[key]['ingestion']['memory_waiting']==1
        assert obs[key]['headroom']<obs[key]['optional'] and obs[key]['embedding']['load_attempts']==0
    assert obs['drained']['embedding']['state']=='ready'
    assert obs['complete']['ingestion']['memory_deferrals']==1
    assert obs['complete']['ingestion']['owned']==0
    assert obs['complete']['limit']==obs['baseline']['limit']
    assert obs['complete']['generated']==obs['online']['generated']>obs['guarded']['generated']


if __name__=='__main__':
    log=read('observation.json.gz')
    check_device(log)
    build(log['after'])
    host()
    earlier()
    tls(log['after'])
    print('Verified vector pages, CPU contrasts, interruption, original failures, TLS ingestion and cleanup')
