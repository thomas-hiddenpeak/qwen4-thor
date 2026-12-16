"""Verify the cost guard on POST /responses/{id}/cancel using saved Thor replies."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-responses-creation-receipt-20261217'
INGRESS = PRIOR
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'response_read_memory_exhausted'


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
    assert set(before) == set(current) and len(current) == 1155
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}
    assert delta == {'src/server/responses_'+k+'.cpp' for k in ('api', 'state', 'jobs')}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 318 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 308
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz', INGRESS)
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
    assert build['inputs'] == 1155 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    old = unit['prior']
    assert old['test_sources'] == build['test_sources']
    assert old['source_manifest'] == prior['source_manifest']
    assert old['linked'] == build['linked'] | {'libq4t_server.a': prior['server']}
    for name, pin in build['test_sources'].items():
        p = HERE / name if name in ('entry.cpp', 'probe.cpp') else ROOT/'src/server'/name
        assert digest(p) == pin
    assert len(build['test_sources']) == 6
    logs = unit['logs']
    assert all('warning:' not in text and 'error:' not in text
               for name, text in logs.items() if 'build' in name or name == 'native.log')
    assert all(len([s for s in logs['native.log'].splitlines() if s=='built '+p])==1 for p in delta)
    assert '1 tests, 0 passed, 1 failed, 0 skipped' in logs['before.log']
    assert 'encoded=5509 tree=80809' in logs['before.log']
    assert 'cancel headroom=0 status=200 bytes=5653 inquiries=0' in logs['before.log']
    assert '1 tests, 1 passed, 0 failed, 0 skipped' in logs['after.log']
    assert logs['after.log'].count('cancel headroom=0 status=503 bytes=403 inquiries=1') == 2
    passed = [s[7:] for s in logs['unit.log'].splitlines() if s.startswith('[PASS] ')]
    assert sorted(passed)==sorted(unit['targets']) and len(set(passed))==53
    assert '53 tests, 53 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert {'responses_api_cancel_route_and_owner_boundary',
            'responses_api_subscriber_timeout_never_cancels_generation_or_fakes_terminal',
            'responses_cancelled_journal_cannot_replay_success'} <= set(passed)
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
        assert len(rows) == 3 and len(data['queries']) == 42
        cid, aid = business['ids']
        assert 'id='+cid+' ' in rows[0] and 'id='+aid+' ' in rows[1]
        assert 'outcome=cancelled reason=explicit_cancel' in rows[1]
        assert 'stage=grammar_compile ' in rows[1]
        for row in (rows[0], rows[2]):
            assert 'released=1 outcome=success reason=completed' in row
        assert business['no_kernel_pressure']
        samples = business['observations']
        index = {s['label']:s for s in samples}
        assert list(index) == ['baseline','loaded','loaded-wait','settled-limited',
                               'settled-rejected','worker','active-limited',
                               'cancelled','survived','complete']
        mib = 1 << 20
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events']
            assert s['hard']==24576*mib and s['headroom']==s['limit']-s['current']
            assert s['objects']['state']=='ready' and s['objects']['workers_started']==1
            assert not any(s['objects'][k] for k in (
                'workers_reaped','controller_failures','controller_recoveries'))
        assert index['baseline']['limit']==index['complete']['limit']==20480*mib
        for label in ['settled-limited','active-limited','survived']:
            s = index[label]
            assert 550*mib < s['headroom'] < s['optional']
        for label in ['worker','active-limited']:
            s = index[label]
            assert s['jobs']['running']==s['jobs']['owned']==1
        for label in ['baseline','settled-rejected','cancelled','survived','complete']:
            s = index[label]
            assert s['optional']==4096*mib and not s['body']
            assert not any(s['jobs'][k] for k in (
                'owned','queued','running','uncertain','input_bytes','input_reserved_bytes'))
        def tokens(label):
            s = index[label]
            return s['prompt'], s['generated']
        assert tokens('baseline')==(0,0)
        assert tokens('loaded-wait')==tokens('settled-rejected')==tokens('cancelled')==(85,3)
        assert tokens('survived')==tokens('complete')==(170,6)


def business(b, wire):
    cid, aid = b['ids']
    assert cid!=aid and cid.startswith('resp_') and aid.startswith('resp_')
    path = '/v1/responses'
    snapshot = path+'/'+cid
    running = path+'/'+aid
    settled = snapshot+'/cancel'
    active = running+'/cancel'
    expected = [
        ('create',path,200), ('get',snapshot,200), ('settled',settled,200),
        ('settled-denied',settled,503), ('foreign',settled,404),
        ('get-again',snapshot,200), ('active',path,200),
        ('active-denied',active,503), ('online',path,200),
        ('cancelled-get',running,200), ('cancelled-again',active,200),
        ('settled-again',settled,200)]
    raw = wire['responses']
    assert set(raw)=={k for k,_,_ in expected}
    assert len(b['requests'])==12
    for row, (name,url,status) in zip(b['requests'],expected,strict=True):
        assert (row['name'],row['path'],row['status'])==(name,url,status)
        assert row['tenant']==('beta' if name in ('foreign','online') else 'alpha')
        assert row['method']==('GET' if url in (snapshot,running) else 'POST')
        assert (row['bytes']>0)==(url==path)
        if status==503:
            assert row['retry']=='false'
        if status>=400:
            denied=json.loads(raw[name])
            assert set(denied)=={'error'}
            assert denied['error']['code']==(DENIAL if status==503 else 'object_not_found')
            assert all(v not in raw[name] for v in (cid,aid,'lookup'))
    inputs=wire['inputs']
    fixture=read('unit.json.gz')['input']
    assert inputs['create']==fixture | dict(model=inputs['online']['model'],
                                             temperature=0,max_output_tokens=32)
    assert inputs['active']['background'] and inputs['active']['tools']==fixture['tools']
    assert inputs['active']['max_output_tokens']==512 and not inputs['online']['store']
    assert len(fixture['tools'][0]['parameters']['properties']['label']['enum'])==620
    obj={k:json.loads(v) for k,v in raw.items()}
    for name, key in [('create',cid),('active',aid)]:
        assert obj[name]['id']==key and obj[name]['status']=='queued'
    assert raw['get']==raw['get-again'] and raw['settled']==raw['settled-again']
    assert obj['get']==obj['settled'] and obj['get']['id']==cid
    assert obj['cancelled-get']==obj['cancelled-again']
    assert obj['cancelled-get']['id']==aid and obj['cancelled-get']['status']=='cancelled'
    assert obj['online']['id'] not in (cid,aid)
    assert b['answers']==dict(create='42',online='42')
    for key in ['get','online']:
        assert obj[key]['status']=='completed'
        assert ''.join(part['text'] for item in obj[key]['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text').strip()=='42'


def main():
    assert __debug__
    data = read('observation.json.gz')
    sources(data)
    resources(data)
    report = data['after']['business']
    wire = read('wire.json.gz')
    business(report, wire)
    cases = 0

    def reject(fn, *args):
        nonlocal cases
        try:
            fn(*args)
        except AssertionError:
            cases += 1
            return
        raise AssertionError('modified evidence accepted')

    for name, field, val in [('active-denied','status',200),
                             ('settled-denied','retry',None),
                             ('foreign','tenant','alpha'),
                             ('cancelled-get','path','/v1/responses'),
                             ('cancelled-again','method','GET')]:
        edited = deepcopy(report)
        next(r for r in edited['requests'] if r['name']==name)[field] = val
        reject(business, edited, wire)
    for name, other in [('cancelled-get','get'), ('settled-again','cancelled-again'),
                        ('active-denied','foreign'), ('online','get')]:
        edited = deepcopy(wire)
        edited['responses'][name] = edited['responses'][other]
        reject(business, report, edited)
    for label, field, val in [('survived','ready',503),('cancelled','optional',0),
                              ('complete','generated',9),('settled-rejected','body',42)]:
        edited = deepcopy(data)
        samples = edited['after']['business']['observations']
        next(s for s in samples if s['label']==label)[field] = val
        reject(resources, edited)
    edited = deepcopy(data)
    samples = edited['after']['business']['observations']
    next(s for s in samples if s['label']=='active-limited')['jobs']['running']=0
    reject(resources, edited)
    edited = deepcopy(data)
    edited['queries'][0]['status']='TIMEOUT'
    reject(resources, edited)
    edited = deepcopy(data)
    edited['after']['protected_unchanged']=False
    reject(resources, edited)
    assert cases==16
    print('PASS cancellation response memory, 54 CPU tests, 12 TLS requests, '
          '42 NVML observations, 16 modified records rejected')


if __name__ == '__main__':
    main()
