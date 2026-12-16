"""Verify Conversations item admission, paging, tenant isolation and continuation."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

BASE = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'conversation_read_memory_exhausted'
MIB = 1 << 20


def read(file, directory=HERE):
    data = (directory / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith('.gz') else data)


def sha(data):
    return sha256(data).hexdigest()


def builds(thor, live):
    publication = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    registered = read('registered.json.gz')
    assert publication['publication_revision'] == thor['revision'] == live['registered_revision'] == 792
    assert publication['desired'] == thor['registered_state'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        host = thor['roles'][role]
        inc = read(role + '-incremental.json', BASE)
        assert host['manifest'] == publication[role] == packages[role]['manifest_sha256']
        assert host['engine'] == packages[role]['binary'] == inc['engine']
        assert host['protocol'] == packages[role]['protocol'] == inc['after']
        assert host['sources'] == inc['source_manifest'] == sha(registered[role].encode())
    assert live['registered_engine'] == publication['engine']
    assert live['ingress'] == packages['primary']['ingress_sha256']
    assert live['manifest'] == publication['primary']
    linked = read('primary-linked.json', BASE)
    native = read('native.json')
    previous = read('native.json', HERE.parent/'serve-stored-completion-memory-20261216')
    local = {'include/q4t/server/conversation_api.h', 'include/q4t/server/conversation_state.h',
             'src/server/conversation_api.cpp', 'src/server/conversation_state.cpp',
             'src/server/chat_http.cpp', 'src/server/responses_api.cpp', 'src/server/stored_read.h'}
    changed = set(previous['changed']) | local
    assert len(changed) == 21 and set(native['changed']) == changed
    for k,(_,h) in previous['changed'].items():
        assert (h != native['changed'][k][1]) == (k in local)
    base = json.loads(registered['primary'])
    assert len(base) == 1152 and 'src/server/stored_read.h' not in base
    for k,(old,new) in native['changed'].items():
        assert old == base.get(k) and sha((ROOT / k).read_bytes()) == new != old
    assert native['sources'] == 1153
    assert native['source_manifest'] == sha(gzip.decompress((HERE / 'sources.json.gz').read_bytes()))
    assert read('sources.json.gz') == base | {k: v[1] for k, v in native['changed'].items()}
    assert native['prior'] == live['registered_engine'] != live['engine'] == native['engine']
    assert native['protocol'] == live['protocol'] != native['prior_protocol']
    assert native['prior_protocol'] == packages['primary']['protocol']
    unit = read('unit.json.gz')
    deps = unit['deps']
    assert deps['checked'] == 631 and set(deps['source']) == native['objects'].keys()
    assert len(deps['source']) == 156 and set(deps['depfiles']) <= set(deps['source'])
    assert native['prior_server'] == linked['libraries']['libq4t_server.a']
    for key in changed:
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in native['objects']
    assert len(native['reused']) == 116 and all(h==previous['objects'][p]==native['objects'][p]
                                               for p,h in native['reused'].items())
    builds = unit['builds']
    for tag, case in builds.items():
        src = previous if tag.endswith('before') else native
        assert case['previous'] == native['prior']
        assert case['source_manifest'] == src['source_manifest']
        assert len(case['linked']) == 14 and case['linked']['libq4t_server.a'] == src['server']
        for lib, digest in case['linked'].items():
            if lib != 'libq4t_server.a':
                assert linked['libraries'][lib] == digest
        assert case['inputs'] == src['sources']
        assert case['test_sources']['entry.cpp'] == sha((HERE/'entry.cpp').read_bytes())
        for name in ('object_store.cpp','object_worker.cpp'):
            assert case['test_sources'][name] == sha((ROOT/'src/server'/name).read_bytes())
    assert builds['before']['test_sources'] == builds['after']['test_sources']
    assert builds['after']['test_sources']['probe.cpp'] == sha((HERE/'probe.cpp').read_bytes())
    for name in ('server_conversation_api_test.cpp','server_conversation_state_test.cpp','server_responses_api_test.cpp'):
        assert builds['unit']['test_sources'][name] == sha((ROOT/'tests'/name).read_bytes())
    logs = unit['logs']
    assert unit['exit'] == dict(before=1, after=0, unit=0, lease=0)
    assert '[FAIL] conversation_read_low_headroom' in logs['before.log']
    assert '[PASS] conversation_read_low_headroom' in logs['after.log']
    for route,wire,tree in [('?order=asc',6166,80112),('/msg_b',5853,76512),
                             ('?limit=1&after=msg_c',5933,77424)]:
        prefix = f'GET {route} wire={wire} tree={tree} status='
        assert prefix+'200 code= observations=0' in logs['before.log']
        assert prefix+'503 code='+CODE+' observations=1' in logs['after.log']
    assert logs['after.log'].count('status=200 code= observations=0') == 3
    assert len(set(unit['targets'])) == 28
    assert all('[PASS] '+case+'\n' in logs['unit.log'] for case in unit['targets'])
    assert '28 tests, 28 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert not any('warning:' in logs[k] for k in ('native.log','before-build.log','after-build.log','unit-build.log'))
    assert logs['sdk-initial.log'].count("+   output_text: '792'") == 2
    inventory = json.loads(logs['inventory.log'])
    assert inventory['inventory_current'] and inventory['mutation_checks']==41 and not inventory['errors']
    assert not logs['semantics.log']


def lease(thor, data):
    row = read('lease.json')
    nvml = row['nvml_session']
    events, queries, live = (data[k] for k in ('events','queries','result'))
    assert 'Thor' in thor['model'] and thor['arch']=='aarch64'
    assert row['status']=='COMPLETED' and row['child_returncode']==0
    assert row['lease_inherited_by_child'] and row['compute_backend']=='nvml'
    assert nvml['status']=='OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<500
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries)==nvml['completed_queries']==nvml['queries']==37
    assert {q['status'] for q in queries}=={'OK'}
    assert {tuple(q['pids']) for q in queries}=={(),(live['pid'],)}
    assert live['starts']==1 and live['model_exit']==0 and live['ports_free'] and live['status']=='PASS'
    assert live['protected_unchanged'] and len(live['protected'])==13
    assert thor['lease_released'] and thor['domain']['removed'] and not thor['domain']['child']
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live, capture):
    result = live['business']
    assert result['model_pid']==live['pid'] and result['status']=='PASS' and result['no_kernel_pressure']
    assert result['answers']=={'online':'43','resume':'792'}
    rows = result['requests']
    names = ('create page item selected item_denied page_denied selected_denied foreign '
             'foreign_list missing bad_cursor small tiny online page_retry item_retry '
             'selected_retry resume tail saved').split()
    assert [row['name'] for row in rows] == names
    paths = {row['name']:row['path'] for row in rows}
    wire = capture['wire']
    def body(name):
        return json.loads(wire[name+'.wire'])
    for row in rows:
        name = row['name']
        post = name in ('create','online','resume')
        assert row['method']==('POST' if post else 'GET')
        assert row['tenant']==('beta' if name in ('online','foreign','foreign_list') else 'alpha')
        assert row['bytes']==(len(wire[name+'.json'].encode()) if post else 0)
        if name.endswith('_denied'):
            status, code = 503, CODE
        elif name in ('missing','foreign','foreign_list'):
            status, code = 404, 'object_not_found'
        elif name == 'bad_cursor':
            status, code = 400, 'invalid_request'
        else:
            status, code = 200, None
        assert row['status']==status
        if code:
            assert set(body(name))=={'error'} and body(name)['error']['code']==code
    assert sum(' event=end ' in s for s in capture['trace'])==2
    assert any('shutdown complete (0 in-flight remaining)' in s for s in capture['trace'])
    assert paths['create']=='/v1/conversations'
    conv = body('create')['id']
    url = paths['create']+'/'+conv+'/items'
    page = body('page')
    a,b,c = page['data']
    assert page['first_id']==a['id'] and page['last_id']==c['id'] and not page['has_more']
    assert paths['page']==url+'?order=asc&limit=3'
    assert paths['item']==url+'/'+b['id'] and body('item')==b
    assert paths['selected']==url+'?limit=1&after='+c['id']
    assert body('selected')['data']==[b] and body('selected')['has_more']
    assert len(b['content'])==175 and b['content']==json.loads(wire['create.json'])['items'][1]['content']
    assert str(live['registered_revision']) in c['content'][0]['text']
    for name in ('item','page','selected'):
        assert paths[name]==paths[name+'_denied']==paths[name+'_retry']
        assert wire[name+'.wire']==wire[name+'_retry.wire']
        assert len(wire[name+'.wire'].encode())<65536
    assert paths['foreign']==paths['item'] and paths['foreign_list']==paths['page']
    assert paths['small']==url+'/'+a['id'] and body('small')==a
    assert paths['tiny']==url+'?limit=1' and body('tiny')['data']==[c] and body('tiny')['has_more']
    assert paths['online']=='/v1/chat/completions'
    assert body('online')['choices'][0]['message']['content'].strip()=='43'
    req = json.loads(wire['resume.json'])
    response = body('resume')
    assert req['conversation']==conv==response['conversation']['id'] and '792' not in req['input']
    assert response['status']=='completed' and paths['resume']=='/v1/responses'
    assert paths['saved']==paths['resume']+'/'+response['id']
    assert body('saved')['output']==response['output']
    assert paths['tail']==url+'?order=asc&after='+c['id'] and not body('tail')['has_more']
    question,answer = body('tail')['data']
    assert question['role']=='user' and question['content'][0]['text']==req['input']
    assert [answer]==response['output'] and answer['content'][0]['text'].strip()=='792'
    samples = result['observations']
    assert [s['label'] for s in samples]==['baseline','loaded','limited','rejected','continued','recovered','complete']
    for s in samples:
        assert s['ready']==200 and s['body']==0 and s['optional']==4096*MIB
        assert s['hard']==24576*MIB and s['events']==samples[0]['events']
        assert s['headroom']==s['limit']-s['current']
        if s['label'] in ('limited','rejected','continued'):
            assert 550*MIB<s['headroom']<s['optional']
        else:
            assert s['limit']==20480*MIB
        health = s['objects']
        assert health['state']=='ready' and health['workers_started']==1
        assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0


def main():
    thor, data, snapshot = read('thor.json'), read('observation.json.gz'), read('http.json.gz')
    live = data['result']
    builds(thor, live)
    lease(thor, data)
    business(live, snapshot)
    results = read('sdk.json')
    assert set(results)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    gets = [r['status'] for r in live['business']['requests'] if r['method']=='GET']
    assert len(gets) == 17 and all(codes == gets for codes in results.values())
    for change in ['item_denied','page_denied','selected_denied','item_retry','page_retry',
                   'selected_retry','foreign','foreign_list','tail','saved']:
        bad = deepcopy(snapshot)
        bad['wire'][change+'.wire'] = bad['wire']['small.wire']
        try:
            business(live,bad)
        except (AssertionError, KeyError):
            continue
        raise AssertionError('Modified record passed: '+change)
    print('PASS 28 host tests, 1 Thor start, 20 TLS requests, 2 generations, 102 SDK GETs, 10 negative records.')


if __name__ == '__main__':
    main()
