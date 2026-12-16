"""Verify cancellation during live decode under low memory on POST /responses/{id}/cancel using saved Thor replies."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-owned-response-cancel-20261217'
INGRESS = HERE.parent / 'serve-responses-creation-receipt-20261217'
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'response_cancel_pending'


def read(name, root=HERE):
    data = (root/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources(data):
    prior = read('native.json', PRIOR)
    new = read('native.json')
    before = read('sources.json.gz', PRIOR)
    current = read('sources.json.gz')
    assert set(before) | {'src/server/response_checkpoint.h'} == set(current) and len(current) == 1156
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}
    assert delta == {'src/server/'+p+'.cpp' for p in ('object_worker','object_store',
                      'responses_output','responses_state','responses_execution')} | {
                     'include/q4t/server/object_store.h','include/q4t/server/responses_state.h',
                     'src/server/response_checkpoint.h'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 450 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 40
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz')
    prior_ingress = read('ingress.json.gz', INGRESS)
    assert prior_ingress['binary']==ingress['binary']
    assert all(v['object']==prior_ingress['objects'][k]['object'] for k,v in ingress['objects'].items())
    assert len(ingress['objects']) == 22 and ingress['binary'] != ingress['prior']
    sources = {}
    for record in ingress['objects'].values():
        for key, h in record['inputs'].items():
            assert digest(ROOT/key) == h
            sources[key] = h
    assert len(sources) == 91 and 'src/service/ingress_main.cpp' in sources
    assert sources['src/server/http_request.cpp'] == current['src/server/http_request.cpp']
    registered = read('issued.json', ISSUED)['publication']
    assert registered['publication_revision'] == 792 and registered['desired'] == 'STOPPED'
    assert ingress['prior'] == read('registration/packages.json', ISSUED)['primary']['ingress_sha256']
    run = data['after']
    assert run['engine'] == new['engine'] and run['protocol'] == new['protocol']
    assert run['registered_engine'] == registered['engine'] == new['prior']
    assert run['manifest'] == registered['primary'] and run['ingress'] == ingress['binary']
    linked = read('primary-linked.json', ISSUED)['libraries']
    build = unit['build']
    assert build['inputs'] == 1156 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    old = unit['prior']
    assert {k for k,v in old['test_sources'].items() if build['test_sources'][k]!=v}=={'object_store.cpp','object_worker.cpp'}
    assert all(v==before['src/server/'+k] for k,v in old['test_sources'].items() if k.startswith('object_'))
    assert old['source_manifest'] == prior['source_manifest']
    assert old['linked'] == build['linked'] | {'libq4t_server.a': prior['server']}
    for name, pin in build['test_sources'].items():
        p = HERE / name if name in ('entry.cpp', 'probe.cpp') else ROOT/'src/server'/name
        assert digest(p)==pin
    assert len(build['test_sources']) == 6
    logs = unit['logs']
    assert all('warning:' not in text and 'error:' not in text
               for name, text in logs.items() if 'build' in name or name == 'native.log')

    first=unit['first']
    n0=first['native.json']
    earlier=first['inputs.json']
    delta2={k for k in current if earlier[k]!=current[k]}
    assert delta2=={'src/server/'+p+'.cpp' for p in ('object_worker','responses_state','responses_execution')}
    assert set(n0['objects'])==set(new['objects'])
    assert n0['reused']==new['reused'] and n0['protocol']!=new['protocol']
    def rebuilt(log):
        return {line[6:] for line in log.splitlines() if line.startswith('built ')}
    initial=rebuilt(first['logs']['native.log'])
    final=rebuilt(logs['native.log'])
    assert len(initial)==410 and len(final)==10 and delta2<=final
    assert initial=={p.split('.dir/')[1][:-2] for p in new['objects'] if p not in new['reused']}
    for p,h in new['objects'].items():
        if p.split('.dir/')[1][:-2] not in final:
            assert n0['objects'][p]==h
    assert not any('error:' in v or 'warning:' in v for k,v in first['logs'].items()
                   if k in ('native.log','unit-build.log'))
    assert '2 tests, 0 passed, 2 failed, 0 skipped' in logs['before.log']
    for size in (32768,270000):
        assert f'input={size} held=2 before=in_progress/queued after=failed/completed replay=1' in logs['before.log']
        for line in (logs['after.log'],first['logs']['after.log']):
            assert f'input={size} held=0 before=cancelled/cancelled after=cancelled/cancelled replay=0' in line
            assert '2 tests, 2 passed, 0 failed, 0 skipped' in line
    passed = [s[7:] for s in logs['unit.log'].splitlines() if s.startswith('[PASS] ')]
    assert sorted(passed)==sorted(unit['targets']) and len(set(passed))==51
    assert '51 tests, 51 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert {'responses_jobs_checkpoint_cancel_rejects_stale_and_foreign_writes',
            'responses_jobs_checkpoint_cancel_preserves_ephemeral_poll_window',
            'responses_jobs_checkpoint_cancel_recovers_a_lost_commit_receipt'} <= set(passed)

    assert not logs['semantics.log']
    inv = json.loads(logs['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41 and not inv['errors']


def resources(data):
    lease = read('lease.json')
    thor = read('thor.json')
    assert thor['arch']=='aarch64' and 'Thor' in thor['model']
    assert thor['revision']==792 and thor['registered_state']=='STOPPED'
    assert thor['active_processes_remaining']==0 and thor['lease_released']
    assert thor['credentials_removed'] and thor['policy_removed']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
    nvml = lease['nvml_session']
    assert nvml['status']=='OK' and nvml['worker_reaped']
    assert nvml['queries']==nvml['completed_queries']==len(data['queries'])>0
    assert {q['status'] for q in data['queries']}=={'OK'}
    assert {tuple(q['pids']) for q in data['queries']}=={(),(data['after']['pid'],)}
    events=data['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<335
    for side in ('after',):
        cleanup=thor['cleanup'][side]
        assert cleanup['child']==0 and cleanup['removed']
        run=data[side]
        assert run['status']=='PASS' and run['starts']==1 and run['model_exit']==0 and run['ports_free']
        assert run['protected_unchanged'] and len(run['protected'])==13
        rows = [v for v in run['trace'] if ' event=end ' in v]
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS'
        assert len(rows) == 2 and len(data['queries']) == 42
        aid, = business['ids']
        assert 'id='+aid+' ' in rows[0] and 'stage=decode ' in rows[0]
        assert 'released=1 outcome=cancelled reason=explicit_cancel' in rows[0]
        assert 'released=1 outcome=success reason=completed' in rows[1]
        assert business['no_kernel_pressure']
        samples = business['observations']
        index = {s['label']:s for s in samples}
        assert list(index) == ['baseline', 'worker', 'drained', 'survived',
                               'restored', 'complete']
        mib = 1 << 20
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events']
            assert s['hard']==24576*mib and s['headroom']==s['limit']-s['current']
            assert s['objects']['state']=='ready' and s['objects']['workers_started']==1
            assert not any(s['objects'][k] for k in (
                'workers_reaped','controller_failures','controller_recoveries'))
            if s['label'] in ('drained','survived'):
                assert 550*mib < s['headroom'] < s['optional']
                assert s['jobs']['owned']==s['jobs']['uncertain']==0
            else:
                assert s['limit']==20480*mib
            if s['label']=='worker':
                assert s['jobs']['running']==s['jobs']['owned']==1
                assert s['jobs']['input_bytes']==265920
                assert s['optional']==4096*mib+s['jobs']['input_reserved_bytes']>4096*mib
            else:
                assert s['optional']==4096*mib and not s['body']
                assert not any(s['jobs'][k] for k in (
                    'queued','running','input_bytes','input_reserved_bytes'))
        for label in ('baseline', 'complete'):
            assert not index[label]['jobs']['owned']
        assert not index['restored']['jobs']['owned']
        def tokens(label):
            s = index[label]
            return s['prompt'], s['generated']
        assert tokens('baseline')==tokens('worker')==(0,0)
        assert tokens('drained')==(359,13)
        assert tokens('survived')==tokens('complete')==(444,16)


def business(b, wire):
    aid, = b['ids']
    path = '/v1/responses'
    url = path + '/' + aid
    assert aid.startswith('resp_')
    calls = [
        ('active','alpha','POST',path,200),
        ('foreign','beta','POST',url+'/cancel',404),
        ('cancel','alpha','POST',url+'/cancel',503),
        ('limited-get','alpha','GET',url,503),
        ('online','beta','POST',path,200),
        ('stored','alpha','GET',url,200),
        ('replay','alpha','GET',url+'?stream=true&include_obfuscation=false',200),
        ('again','alpha','POST',url+'/cancel',200),
        ('get-again','alpha','GET',url,200),
        ('other-get','beta','GET',url,404)]
    raw = wire['responses']
    inputs = wire['inputs']
    assert len(b['requests'])==len(calls) and set(raw)=={t[0] for t in calls}
    assert set(inputs)=={'active','online'}
    for record, (name,tenant,method,target,status) in zip(b['requests'], calls):
        size = len(json.dumps(inputs[name],separators=(',',':')).encode()) if name in inputs else 0
        assert record == dict(name=name,tenant=tenant,method=method,path=target,status=status,
                              bytes=size,retry='false' if name=='cancel' else None)
        if status!=200:
            denied=json.loads(raw[name])
            assert set(denied)=={'error'} and aid not in raw[name]
            assert denied['error']['code']=={'cancel':DENIAL, 'limited-get':'object_reply_memory_exhausted'}.get(name,'object_not_found')
    active=inputs['active']
    assert active['model']==inputs['online']['model'] and not inputs['online']['store']
    assert active['background'] and active['stream'] and active['store']
    assert ' '*32768 in active['input'] and active['max_output_tokens']==512
    assert active['stream_options']=={'include_obfuscation':False}
    def stream(name):
        return [json.loads(s[6:]) for s in raw[name].splitlines() if s.startswith('data: ')]
    prefix = stream('active')
    replay = stream('replay')
    assert [v['type'] for v in replay]==['response.'+s for s in (
        'created','queued','in_progress','output_item.added','content_part.added','output_text.delta')]
    assert prefix==replay and [v['sequence_number'] for v in replay]==list(range(6))
    assert all(v['response']['id']==aid for v in replay[:3])
    assert raw['stored']==raw['get-again']
    current=json.loads(raw['stored'])
    assert current==json.loads(raw['again']) and current['id']==aid
    assert current['status']=='cancelled' and current['error'] is None
    assert current['output'][0]['status']=='incomplete'
    assert current['output'][0]['id']==replay[-1]['item_id']
    assert current['output'][0]['content'][0]['text']==replay[-1]['delta']=='1'
    online=json.loads(raw['online'])
    assert online['id']!=aid and online['status']=='completed'
    assert online['output'][0]['content'][0]['text'].strip()=='42'
    assert b['answers']==dict(online='42',retained='1')
    for row, prompt, generated in [(current,359,13),(online,85,3)]:
        assert row['usage']['input_tokens']==prompt
        assert row['usage']['output_tokens']==generated
        assert row['usage']['total_tokens']==prompt+generated


def checkpoint(report, wire, raw):
    observed=report['checkpoint']
    assert observed['before_relief'] and observed['unchanged']
    assert observed['status']=='cancelled' and observed['revision']==4
    assert 65536 < len(raw)==observed['bytes'] and sha256(raw).hexdigest()==observed['sha256']
    samples={s['label']:s for s in report['observations']}
    assert observed['limit']==samples['drained']['limit']<samples['restored']['limit']
    body=json.loads(raw)
    row=body['record']
    assert body['sha256']==sha256(json.dumps(row,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    assert row['owner']==sha256(b'client:alpha').hexdigest()
    assert row['id']==report['ids'][0] and row['revision']==observed['revision']
    data=row['data']
    assert data['response']['status']==observed['status']
    assert not {'terminal_reserve','shell_authority'} & data.keys()
    stored=json.loads(wire['responses']['stored'])
    assert data['response']['id']==stored['id']==row['id']
    assert data['response']['usage']==observed['usage']==stored['usage']
    assert data['response']['output']==stored['output']
    assert data['request']['input']==wire['inputs']['active']['input']
    events=[json.loads(line[6:]) for line in wire['responses']['replay'].splitlines() if line.startswith('data: ')]
    assert data['events']==events and len(events)==observed['events']==6
    assert data['continuation']['scope']=='client:alpha'



def main():
    assert __debug__
    data = read('observation.json.gz')
    sources(data)
    resources(data)
    report = data['after']['business']
    wire = read('wire.json.gz')
    business(report, wire)
    raw=gzip.decompress((HERE/'checkpoint.json.gz').read_bytes())
    checkpoint(report, wire, raw)
    cases = 0

    def reject(fn, *args):
        nonlocal cases
        try:
            fn(*args)
        except AssertionError:
            cases += 1
            return
        raise AssertionError('modified evidence accepted')

    for name, field, val in [('cancel','status',200),('cancel','retry',None),
                             ('foreign','tenant','alpha'),('stored','path','/v1/responses'),
                             ('again','method','GET')]:
        edited = deepcopy(report)
        next(r for r in edited['requests'] if r['name']==name)[field] = val
        reject(business, edited, wire)
    for name, other in [('stored','online'),('again','online'),('cancel','foreign'),
                        ('limited-get','cancel'),('online','stored')]:
        edited = deepcopy(wire)
        edited['responses'][name] = edited['responses'][other]
        reject(business, report, edited)
    for key in ('active','replay'):
        edited = deepcopy(wire)
        edited['responses'][key] = edited['responses'][key].replace('response.output_text.delta','response.failed')
        reject(business, report, edited)
    edited = deepcopy(wire)
    for key in ('stored','again','get-again'):
        row=json.loads(edited['responses'][key])
        row['usage']['output_tokens']=1
        edited['responses'][key]=json.dumps(row)
    reject(business, report, edited)
    for label, field, val in [('survived','ready',503),('drained','optional',0),
                              ('complete','generated',9),('complete','body',42)]:
        edited = deepcopy(data)
        samples = edited['after']['business']['observations']
        next(s for s in samples if s['label']==label)[field] = val
        reject(resources, edited)
    edited = deepcopy(data)
    samples = edited['after']['business']['observations']
    next(s for s in samples if s['label']=='drained')['jobs']['running']=1
    reject(resources, edited)
    edited = deepcopy(data)
    edited['queries'][0]['status']='TIMEOUT'
    reject(resources, edited)
    edited = deepcopy(data)
    edited['after']['protected_unchanged']=False
    reject(resources, edited)
    for key, bad in [('before_relief',False), ('unchanged',False), ('revision',3), ('events',5)]:
        edited=deepcopy(report)
        edited['checkpoint'][key]=bad
        reject(checkpoint,edited,wire,raw)
    reject(checkpoint, report, wire, raw.replace(b'cancelled', b'completed'))
    edited=deepcopy(data)
    next(s for s in edited['after']['business']['observations'] if s['label']=='drained')['jobs']['owned']=1
    reject(resources, edited)
    assert cases==26
    print('PASS durable cancellation during decode, 53 CPU tests, 10 TLS requests, '
          '42 NVML observations, 26 modified records rejected')


if __name__ == '__main__':
    main()
