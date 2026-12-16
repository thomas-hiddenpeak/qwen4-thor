"""Verify stored Chat creation admission under private cgroup pressure."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-receipt-recovery-20261216'
INGRESS = HERE.parent / 'serve-stored-write-keys-20261216'
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'chat_save_memory_exhausted'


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
    assert delta == {'include/q4t/server/chat_storage.h',
                     'src/server/chat_generation.cpp', 'src/server/chat_storage.cpp'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 179 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 163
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
    old, first = unit['before'], unit['first']
    assert old['source_manifest'] == prior['source_manifest']
    assert old['linked'] == {**build['linked'], 'libq4t_server.a': prior['server']}
    assert set(build['test_sources']) == set(old['test_sources']) | {
        'server_chat_file_inputs_test.cpp','file_document_worker.cpp'}
    for k,h in build['test_sources'].items():
        where = HERE if k in ('entry.cpp','probe.cpp') else ROOT/(
            'tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    entry = digest(HERE/'before-entry.cpp')
    assert first == {**build, 'sha256':first['sha256'],
                     'test_sources':{**build['test_sources'], 'entry.cpp':entry}}
    assert all(first['test_sources'][k] == h for k,h in old['test_sources'].items())
    assert (HERE/'before-entry.cpp').read_text() == ''.join(
        l for l in (HERE/'entry.cpp').read_text().splitlines(True)
        if 'file_pdf.h' not in l and 'MaybeRunFilePdfWorker' not in l)
    logs = unit['logs']
    assert 'undefined reference' in logs['unit-compile.log']
    for k,row in [('before-compile',old),('unit-relink',first),('unit-pdf',build),('native',new)]:
        log = logs[k+'.log']
        assert row.get('sha256',row.get('engine')) in log and 'warning:' not in log
    assert 'save=200 code= stored=200 ' in logs['before.log']
    assert 'save=503 code='+DENIAL+' stored=404 ' in logs['probe.log']
    for k in ['before.log','probe.log']:
        assert 'small=200 before=2147483648 after=2147483648 input=7100' in logs[k]
        assert '[PASS] stored_save_probe' in logs[k]
    tests, retry = set(unit['targets']), set(unit['retry'])
    assert len(tests) == len(unit['targets']) == 39
    assert {'chat_storage_admits_dense_history_before_generation_and_save',
            'chat_storage_rechecks_output_and_snapshot_cost_before_publish'} <= tests
    assert retry == {'chat_files_pdf_reaches_template_and_preflight_without_public_rewrite',
                     'chat_files_stored_originals_replay_after_restart_and_decoder_outage'}
    def names(label, tag):
        return {l.split()[1] for l in logs[label].splitlines() if l.startswith('['+tag+'] ')}
    assert names('contracts.log','FAIL') == retry == names('pdf-check.log','PASS')
    assert names('contracts.log','PASS') == tests-retry
    assert '39 tests, 37 passed, 2 failed, 0 skipped' in logs['contracts.log']
    assert '2 tests, 2 passed, 0 failed, 0 skipped' in logs['pdf-check.log']
    inv = json.loads(logs['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41 and not inv['errors']
    assert not logs['contract.log'] and not logs['semantics.log']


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
        assert sum(' event=end ' in s and ' outcome=success ' in s for s in run['trace'])==5
        assert sum(' seq=-1 released=0 outcome=error reason='+DENIAL+' ' in s for s in run['trace'])==2
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert [x['label'] for x in samples]==['baseline','loaded','limited','denied','continued','complete']
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            assert not s['body'] and s['optional']==samples[0]['optional']
            if s['label'] in ('limited', 'denied', 'continued'):
                assert 550*2**20 < s['headroom'] < s['optional']
            else:
                assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def business(b):
    path = '/v1/chat/completions'
    requests = {r['name']:r for r in b['requests']}
    assert len(requests)==len(b['requests'])==16 and requests.keys()==b['wire'].keys()
    def get(name, status=200, tenant='alpha', suffix='', post=False, stream=False):
        r=requests[name]
        assert r['path']==path+suffix and r['status']==status and r['tenant']==tenant
        assert r['method']==('POST' if post else 'GET')
        content='text/event-stream' if stream else 'application/json'
        assert r['headers']['content-type'].startswith(content)
        raw=b['wire'][name]
        return raw if stream else json.loads(raw)
    def answer(r, expected):
        assert len(r['choices'])==1
        c=r['choices'][0]
        assert c['finish_reason']=='stop' and c['message']['content'].strip()==expected
    def body(name):
        return json.loads(requests[name]['body'])
    assert b['answers']==dict(warm='42',online='43',ordinary='42',json='42',sse='42')
    assert body('warm')['store'] and body('online')['store'] and not body('ordinary')['store']
    answer(get('warm',post=True),'42')
    small=get('online',tenant='beta',post=True)
    answer(small,'43')
    assert get('small',tenant='beta',suffix='/'+small['id'])==small
    answer(get('ordinary',post=True),'42')
    for tag in ('json','sse'):
        name=tag+'-denied'
        prompt=body(name)
        assert len(requests[name]['body'].encode())<65536 and prompt['store']
        assert prompt['messages']==body('ordinary')['messages']
        assert prompt['stream']==(tag=='sse') and prompt['request_id']=='save-guard-'+tag
        route='/'+prompt['request_id']
        refusal=get(name,503,post=True)
        assert set(refusal)=={'error'} and refusal['error']['param']=='store'
        assert refusal['error']['code']==DENIAL
        assert get(tag+'-absent',404,suffix=route)['error']['code']=='object_not_found'
        assert body(tag+'-recovered')==prompt
        stored=get(tag+'-detail',suffix=route)
        answer(stored,'42')
        assert stored['id']==prompt['request_id']
        page=get(tag+'-messages',suffix=route+'/messages')
        parts=prompt['messages'][0]['content']
        assert not page['has_more'] and len(page['data'])==1
        row=page['data'][0]
        assert len(parts)==251 and parts==row['content_parts']
        assert row['role']=='user' and row['content']==''.join(p['text'] for p in parts)
        if tag=='json':
            assert get('json-recovered',post=True)==stored
            continue
        stream=get('sse-recovered',post=True,stream=True)
        frames=[line[6:] for line in stream.splitlines() if line.startswith('data: ')]
        assert frames[-1]=='[DONE]' and frames.count('[DONE]')==1
        events=[json.loads(line) for line in frames[:-1]]
        assert events and all(e['id']==stored['id'] and 'error' not in e for e in events)
        choices=[c for e in events for c in e['choices']]
        assert [c['finish_reason'] for c in choices if c.get('finish_reason')]==['stop']
        assert ''.join(c['delta'].get('content') or '' for c in choices)==stored['choices'][0]['message']['content']
    assert get('foreign',404,'beta','/save-guard-sse')['error']['code']=='object_not_found'
    assert body('duplicate')==body('json-recovered')
    assert get('duplicate',409,post=True)['error']['code']=='object_revision_conflict'
    samples=b['observations']
    for key in ('prompt','generated'):
        counts=[s[key] for s in samples]
        assert 0==counts[0]<counts[1]==counts[2]==counts[3]<counts[4]<counts[5]


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    live=data['after']['business']
    business(live)
    for name in live['wire']:
        bad=deepcopy(live)
        bad['wire'][name]='{}'
        try:
            business(bad)
        except (AssertionError,KeyError,IndexError):
            continue
        raise AssertionError('Accepted empty response '+name)
    print('PASS 39 native cases including 2 PDF retries, prior defect reproduced, '
          '16 TLS requests, 5 generations, 2 early denials, 16 negative checks.')


if __name__=='__main__':
    main()
