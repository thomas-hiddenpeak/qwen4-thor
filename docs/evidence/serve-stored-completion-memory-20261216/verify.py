"""Verify stored completion pressure, filtered pagination, ownership and recovery."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

BASE = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'chat_page_memory_exhausted'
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
    previous = read('native.json', HERE.parent/'serve-program-choice-20261216')
    changed = set(previous['changed']) | {
        'include/q4t/server/auxiliary_resources.h', 'include/q4t/server/chat_storage.h',
        'src/server/chat_storage.cpp'}
    assert len(changed)==17
    assert set(native['changed']) == changed
    base = json.loads(registered['primary'])
    for k, (old, new) in native['changed'].items():
        assert old == base[k] and sha((ROOT / k).read_bytes()) == new != old
    assert native['sources'] == len(base) == 1152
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
    assert len(native['reused']) == 29 and all(h==previous['objects'][p]==native['objects'][p]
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
        assert case['test_sources']['probe.cpp'] == sha((HERE/'probe.cpp').read_bytes())
    assert builds['qualified/after']['test_sources']==builds['before']['test_sources']
    test = (ROOT/'tests/server_chat_storage_test.cpp').read_bytes()
    assert builds['after']['test_sources']['server_chat_storage_test.cpp']==sha(test)
    start = test.index(b'Q4T_TEST(chat_storage_completion_growth')
    end = test.index(b'Q4T_TEST(chat_storage_admits_selected_page', start)
    assert builds['before']['test_sources']['server_chat_storage_test.cpp']==sha(test[:start]+test[end:])
    logs = unit['logs']
    assert 'ObjectWorkerEntryForTesting' in unit['link_error']
    assert 'Only complete generated choices' in logs['second/before-filtered_list.log']
    for tag in ('read=/chatcmpl_big','read=?order=desc','cross_page'):
        old = 'before-filtered_list.log' if tag=='cross_page' else 'before-admits_completion_list.log'
        assert tag+' status=200 code= held=0' in logs[old] and '[FAIL]' in logs[old]
        assert tag+' status=503 code='+CODE+' held=0' in logs['after.log']
    assert '24 tests, 24 passed, 0 failed, 0 skipped' in logs['after.log']
    assert '1 tests, 1 passed, 0 failed, 0 skipped' in logs['growth.log']
    assert not any('warning:' in logs[k] for k in ('native.log','build-after.log','build-growth.log'))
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
    assert len(queries)==nvml['completed_queries']==nvml['queries']==38
    assert {q['status'] for q in queries}=={'OK'}
    assert {tuple(q['pids']) for q in queries}=={(),(live['pid'],)}
    assert live['starts']==1 and live['model_exit']==0 and live['ports_free'] and live['status']=='PASS'
    assert live['protected_unchanged'] and len(live['protected'])==13
    assert thor['lease_released'] and thor['domain']['removed'] and not thor['domain']['child']
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live, capture):
    result = live['business']
    assert result['model_pid']==live['pid'] and result['status']=='PASS'
    assert result['no_kernel_pressure'] and result['answers']==dict(detailed='1 2 3 4 5 6',light='42',online='43')
    expected = ['detailed','light','stored','full','detail_denied','list_denied','foreign','foreign_list',
                'small','filtered','online','stored_retry','full_retry']
    wire = capture['wire']
    requests = result['requests']
    assert [r['name'] for r in requests]==expected
    rows = {r['name']:r for r in requests}
    def item(name):
        return json.loads(wire[name+'.wire'])
    trace = [s for s in capture['trace'] if ' event=end ' in s]
    assert len(trace)==3 and any('shutdown complete (0 in-flight remaining)' in s for s in capture['trace'])
    for name,row in rows.items():
        is_generation = name in result['answers']
        assert row['method']==('POST' if is_generation else 'GET')
        assert row['tenant']==('beta' if name in ('foreign','foreign_list','online') else 'alpha')
        assert row['status']==(503 if name.endswith('_denied') else 404 if name=='foreign' else 200)
        if is_generation:
            payload = wire[name+'.json']
            assert json.loads(payload)['store']==(name!='online')
            assert row['bytes']==len(payload.encode()) and row['path']=='/v1/chat/completions'
            reply = item(name)
            assert reply['choices'][0]['message']['content'].strip()==result['answers'][name]
            assert any('id='+reply['id']+' ' in s and 'outcome=success' in s for s in trace)
    for original, denied in [('stored','detail_denied'),('full','list_denied')]:
        retry = original+'_retry'
        assert rows[original]['path']==rows[denied]['path']==rows[retry]['path']
        error = item(denied)
        assert set(error)=={'error'} and error['error']['code']==CODE
        assert wire[original+'.wire']==wire[retry+'.wire']
        assert len(wire[original+'.wire'].encode()) < 65536
    assert item('stored')['choices']==item('detailed')['choices']
    probs = item('stored')['choices'][0]['logprobs']['content']
    assert probs and all(len(p['top_logprobs'])==20 for p in probs)
    assert rows['foreign']['path']==rows['stored']['path'] and set(item('foreign'))=={'error'}
    assert rows['foreign_list']['path']==rows['full']['path']
    assert item('foreign_list')['data']==item('filtered')['data']==[]
    assert item('small')['choices']==item('light')['choices']
    assert item('stored') in item('full')['data'] and item('small') in item('full')['data']
    samples = result['observations']
    assert [s['label'] for s in samples]==['baseline','loaded','limited','rejected','continued','complete']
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
    assert all(codes==[200,200,503,503,404,200,200,200,200] for codes in results.values())
    for change in ['detail_denied','list_denied','stored_retry','full_retry','foreign','foreign_list']:
        bad = deepcopy(snapshot)
        bad['wire'][change+'.wire']=bad['wire']['light.wire' if change!='foreign_list' else 'full.wire']
        try:
            business(live,bad)
        except (AssertionError, KeyError):
            continue
        raise AssertionError('Modified record passed: '+change)
    print('PASS 25 host tests, one Thor start, 13 TLS requests, 3 generations, 54 SDK GETs, 6 negative records.')


if __name__=='__main__':
    main()
