"""Verify Chat and Conversations metadata updates before, during and after pressure."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

BASE = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'stored_metadata_memory_exhausted'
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
    previous = read('native.json', HERE.parent/'serve-conversation-read-memory-20261216')
    local = {'include/q4t/server/chat_storage.h', 'include/q4t/server/conversation_state.h',
             'src/server/conversation_api.cpp', 'src/server/conversation_state.cpp',
             'src/server/chat_storage.cpp', 'src/server/stored_read.h'}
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
    assert len(native['reused']) == 110 and all(h==previous['objects'][p]==native['objects'][p]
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
    assert builds['after']['test_sources']['server_chat_storage_test.cpp'] == sha(
        (ROOT/'tests/server_chat_storage_test.cpp').read_bytes())
    assert unit['exit'] == dict(before=1, after=0, unit=0, chat=0, lease=0)
    case = 'stored_metadata_admits_the_full_history_before_revision_change'
    assert '[FAIL] '+case in logs['before.log'] and '[PASS] '+case in logs['after.log']
    for chat in (0,1):
        prefix = f'chat={chat} dense='
        for log in ('before.log','after.log'):
            assert prefix+'0 status=200 code= checks=0 same=0' in logs[log]
        assert prefix+'1 status=200 code= checks=0 same=0' in logs['before.log']
        assert prefix+'1 status=503 code='+CODE+' checks=1 same=1' in logs['after.log']
    for label, cases, count in [('unit', unit['targets'], 16), ('chat', unit['chats'], 15)]:
        assert len(set(cases)) == count
        assert all('[PASS] '+case+'\n' in logs[label+'.log'] for case in cases)
        assert f'{count} tests, {count} passed, 0 failed, 0 skipped' in logs[label+'.log']
    assert 'generated contract drift' in logs['semantics-before.log']
    assert all(k in logs['inventory-before.log'] for k in local)
    assert not any('warning:' in logs[k] for k in ('native.log','before-build.log','after-build.log','unit-build.log'))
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
    assert result['model_pid']==live['pid'] and result['status']=='PASS' and result['no_kernel_pressure']
    assert result['answers']=={'detailed':'1 2 3 4 5 6', 'online':'43'}
    rows = result['requests']
    names = ('detailed chat_original messages create items small chat_denied chat_foreign '
             'conversation_denied conversation_foreign small_updated online chat_unchanged chat_accepted '
             'chat_persisted conversation_unchanged conversation_accepted conversation_persisted '
             'messages_again items_again').split()
    assert [row['name'] for row in rows] == names
    paths = {row['name']:row['path'] for row in rows}
    wire = capture['wire']
    def body(name):
        return json.loads(wire[name+'.wire'])
    for row in rows:
        name = row['name']
        patch = name.endswith(('_accepted','_denied','_foreign','_updated'))
        post = patch or name in ('create','detailed','small','online')
        assert row['method']==('POST' if post else 'GET')
        assert row['tenant']==('beta' if name=='online' or name.endswith('_foreign') else 'alpha')
        source = 'patch' if patch else name
        assert row['bytes']==(len(wire[source+'.json'].encode()) if post else 0)
        if name.endswith('_denied'):
            status, code = 503, CODE
        elif name.endswith('_foreign'):
            status, code = 404, 'object_not_found'
        else:
            status, code = 200, None
        assert row['status']==status
        if code:
            assert set(body(name))=={'error'} and body(name)['error']['code']==code
    assert sum(' event=end ' in s and ' outcome=success' in s for s in capture['trace'])==2
    assert '[q4t] shutdown complete (0 in-flight remaining)' in capture['trace']
    cuda = [json.loads(line.split('] ',1)[1]) for line in capture['trace'] if 'server_destroyed' in line]
    assert len(cuda)==1 and not any(cuda[0][k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
    assert paths['create']==paths['small']=='/v1/conversations'
    assert paths['detailed']==paths['online']=='/v1/chat/completions'
    assert body('chat_original')==body('detailed')
    for name,answer in result['answers'].items():
        choice = body(name)['choices'][0]
        assert choice['message']['content'].strip()==answer and choice['finish_reason']=='stop'
    tokens = body('detailed')['choices'][0]['logprobs']['content']
    assert tokens and all(len(t['top_logprobs'])==20 for t in tokens)
    before = dict(project='q4t', phase='before')
    after = dict(project='q4t', phase='after')
    assert json.loads(wire['patch.json'])==dict(metadata=after)
    assert paths['small_updated']==paths['small']+'/'+body('small')['id']
    assert body('small')['metadata']==before and body('small_updated')==dict(body('small'), metadata=after)
    assert body('small')['id']!=body('create')['id']
    for label,original,route,history in [('chat','chat_original','detailed','messages'),
                                         ('conversation','create','create','items')]:
        old = body(original)
        url = paths[route]+'/'+old['id']
        assert all(paths[label+'_'+s]==url for s in ('denied','foreign','unchanged','accepted','persisted'))
        assert old['metadata']==before and old==body(label+'_unchanged')
        assert body(label+'_accepted')==dict(old, metadata=after)==body(label+'_persisted')
        assert paths[history]==paths[history+'_again']==url+'/'+history
        assert wire[history+'.wire']==wire[history+'_again.wire']
    assert len(body('items')['data'][1]['content'])==175
    assert body('messages')['data'][0]['content']==json.loads(wire['detailed.json'])['messages'][0]['content']
    samples = result['observations']
    assert [s['label'] for s in samples]==['baseline','loaded','limited','denied','continued','complete']
    for s in samples:
        assert s['ready']==200 and s['body']==0 and s['optional']==4096*MIB
        assert s['hard']==24576*MIB and s['events']==samples[0]['events']
        assert s['headroom']==s['limit']-s['current']
        if s['label'] in ('limited','denied','continued'):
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
    statuses = [r['status'] for r in live['business']['requests']
                if r['name'].startswith(('chat_', 'conversation_', 'small_updated'))]
    assert len(statuses) == 12 and all(codes == statuses for codes in results.values())
    for change in ['chat_denied','conversation_denied','chat_foreign','conversation_foreign',
                   'chat_unchanged','conversation_unchanged','chat_accepted','conversation_accepted',
                   'chat_persisted','conversation_persisted','messages_again','items_again','small_updated']:
        bad = deepcopy(snapshot)
        bad['wire'][change+'.wire'] = bad['wire']['small.wire']
        try:
            business(live,bad)
        except (AssertionError, KeyError):
            continue
        raise AssertionError('Modified record passed: '+change)
    print('PASS 32 host tests, 1 Thor start, 20 TLS requests, 2 generations, 72 SDK operations, 13 negative records.')


if __name__ == '__main__':
    main()
