"""Offline verification of the native projection, business replies and SDK reads."""
from pathlib import Path
import gzip
import hashlib
import json
import runpy


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-public-search-callers-20261221'
TEST = 'tests/server_responses_compaction_test.cpp'


def raw(path):
    value = path.read_bytes()
    return gzip.decompress(value) if path.suffix == '.gz' else value


def read(name):
    return json.loads(raw(HERE/name))


def digest(value):
    return hashlib.sha256(value).hexdigest()


def native():
    original = json.loads(raw(PRIOR/'final-native.json.gz'))
    before = json.loads(raw(PRIOR/'final-sources.json.gz'))
    runtimes = []
    for prefix in ('', 'final-'):
        info = read(prefix+'native.json.gz')
        runtimes.append(info)
        data = raw(HERE/(prefix+'sources.json.gz'))
        sources = json.loads(data)
        assert digest(data) == info['source_manifest']
        assert sources.keys() == before.keys() and len(sources) == info['sources'] == 1159
        assert info['prior'] == original['engine'] and info['prior_server'] == original['server']
        assert info['prior_protocol'] == original['protocol'] != info['protocol']
        assert info['changed'] == {k:[before[k], h] for k,h in sources.items() if before[k]!=h}
        paths = {'src/server/responses_compaction.cpp', 'src/server/responses_execution.cpp',
                 'include/q4t/server/responses_compaction.h', 'src/server/responses_execution_compaction.cpp'}
        projection = 'src/server/responses_output.cpp'
        if prefix:
            paths.add(projection)
        assert set(info['changed']) == paths
        for name in paths:
            old = raw(HERE/('http-'+Path(name).name+'.gz'))
            current = (ROOT/name).read_bytes()
            if name == projection:
                assert digest(old) == before[name]
            else:
                assert b''.join(current.split()) == b''.join(old.split())
            assert digest(current if prefix else old) == sources[name]
            if name.endswith('.cpp'):
                assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in info['objects']

    http, final = runtimes
    assert http['engine'] != final['engine']
    for name, info in [('first',original),('units',http),('retained-before',http),('final-units',final)]:
        link = read(name+'-link.json')
        assert link['manifest']==info['source_manifest'] and link['engine']==info['engine']
        assert link['linked']['libq4t_server.a']==info['server']
        assert all(info['retained'][k]==h for k,h in link['linked'].items())
        for src, expected in link['inputs'].items():
            p = ROOT/src if '/' in src else HERE/src
            data = p.read_bytes()
            if src == 'tests/server_responses_input_test.cpp' or src == TEST and name == 'final-units':
                data = raw(HERE/('wait-before-'+Path(src).name+'.gz'))
            if src == TEST and name == 'first':
                data = raw(HERE/'first-test.cpp.gz')
            elif src == TEST and name != 'final-units':
                data = raw(HERE/'http-server_responses_compaction_test.cpp.gz')
                if name == 'units':
                    start = data.index(b'Q4T_TEST(compaction_agent_standalone_keeps_intervening_user_and_pair)')
                    stop = data.index(b'Q4T_TEST(compaction_standalone_returns_preserved_users')
                    data = data[:start]+data[stop:]
            assert digest(data)==expected, src
    for name, total, failed in [('initial',2,2),('units',113,0),
                                 ('retained-before',114,1),('final-units',155,0)]:
        lines = (HERE/(name+'.txt')).read_text().splitlines()
        assert lines[-1]==f'{total} tests, {total-failed} passed, {failed} failed, 0 skipped'
        assert len({s for s in lines if s.startswith('[PASS] ')})==total-failed
        assert sum(s.startswith('[FAIL] ') for s in lines)==failed
    assert (HERE/'initial.txt').read_text().count('Unknown item field')==2
    key = 'compaction_agent_standalone_keeps_intervening_user_and_pair'
    assert '[FAIL] '+key in (HERE/'retained-before.txt').read_text()
    assert '[PASS] '+key in (HERE/'final-units.txt').read_text()
    assert '679 matched, 0 differed, 3 HTTP-only' in (HERE/'final-units.txt').read_text()
    assert read('final-inventory.json')['mutation_checks']==41
    assert read('final-inventory.json')['inventory_current']
    window = read('retained.json')
    assert [i['type'] for i in window['output']]==[
        'message','multi_agent_call','message','multi_agent_call_output','compaction']
    first, call, user, result, seal = window['output']
    assert first['role']==user['role']=='user' and call['call_id']==result['call_id']=='ac'
    assert call['action']==result['action']=='list_agents'
    assert result['output']==[dict(type='output_text',text='worker-one',annotations=[])]
    assert seal['encrypted_content'].startswith('q4tc1:'+seal['id']+':q4t1:')
    return http


def wait_history():
    start = read('final-native.json.gz')
    final = read('review-native.json.gz')
    before = read('final-sources.json.gz')
    after = read('review-sources.json.gz')
    assert before.keys()==after.keys() and len(before)==1159
    assert [p for p in after if before[p]!=after[p]]==['src/server/responses_input.cpp']
    assert after['src/server/responses_input.cpp']==digest((ROOT/'src/server/responses_input.cpp').read_bytes())
    assert before['src/server/responses_input.cpp']==digest(raw(HERE/'wait-before-responses_input.cpp.gz'))
    assert digest(raw(HERE/'review-sources.json.gz'))==final['source_manifest']
    assert 'CMakeFiles/q4t_server.dir/src/server/responses_input.cpp.o' in final['objects']
    for prefix,info in [('wait-before',start),('review-units',final)]:
        link = read(prefix+'-link.json')
        assert link['manifest']==info['source_manifest'] and link['engine']==info['engine']
        assert all(info['retained'][k]==h for k,h in link['linked'].items())
        assert info['server']==link['linked']['libq4t_server.a']
        for src,h in link['inputs'].items():
            path=ROOT/src if '/' in src else HERE/src
            saved=HERE/('wait-before-'+path.name+'.gz')
            if prefix=='wait-before' and saved.is_file():
                path=saved
            assert digest(raw(path))==h, src
    fail=(HERE/'wait-before.log.txt').read_text()
    test='responses_hosted_agents_dispatch_to_child_and_return_owned_events'
    assert 'missing output for a tool call' in fail and '[FAIL] '+test in fail
    required=(HERE/'wait-required.txt').read_text().splitlines()
    passed=(HERE/'wait-after.txt').read_text().splitlines()
    n=len(required)
    assert test in required and 'compaction_agent_keeps_wait_child_and_user_in_the_public_window' in required
    assert 'responses_only_waiting_for_this_child_allows_interleaved_reply' in required
    assert n>=10 and len(set(required))==n
    assert passed[-1]==f'{n} tests, {n} passed, 0 failed, 0 skipped'
    assert {s for s in passed if s.startswith('[PASS] ')}=={'[PASS] '+s for s in required}
    first, user, child, result, seal = read('wait.json')['output']
    assert first['action']==result['action']=='wait_agent'
    assert first['call_id']==result['call_id']=='wait' and user['role']=='user'
    assert json.loads(first['arguments'])['target']==child['agent']['agent_name']=='root/reader'
    assert child['content'][0]['text']==result['output'][0]['text']=='37'
    assert 'logprobs' not in result['output'][0] and seal['type']=='compaction'
    assert read('review-inventory.json')['inventory_current']


def runs(http):
    attempts = read('runs.json')
    assert [r['status'] for r in attempts]==['INCOMPLETE','PASS']
    assert [r['rows'] for r in attempts]==[10,5] and attempts[1]['reused']==10
    assert len({r['state_digest'] for r in attempts})==1
    assert sum(r['elapsed'] for r in attempts)<1200
    assert 'AttributeError' in (HERE/'driver.log.txt').read_text()
    pub = read('../serve-combined-delivery-20261217/issued.json')['publication']
    for i,r in enumerate(attempts):
        lease = read(('finish-' if i else '')+'lease.json')
        assert lease['status']==('COMPLETED' if i else 'COMMAND_FAILED')
        assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
        monitor=lease['nvml_session']
        assert monitor['status']=='OK' and monitor['worker_reaped']
        assert monitor['queries']==monitor['completed_queries']>0
        assert r['engine']==http['engine'] and r['protocol']==http['protocol']
        assert r['revision']==pub['publication_revision']==794 and r['registered']==pub['engine']
        assert r['protected_files']==pub['protected_files']==13 and r['protected_unchanged']
        assert r['starts']==1 and r['ports_free'] and r['model_exit']==0
        assert all(r['checks'].values())
        assert all(r['quota'][k]==0 for k in ('charged_bytes','entries','live_bytes','pending_bytes',
                                              'unknown_bytes','contract_failures','backend_failures'))
        a=r['reservations']
        assert a['status']=='PASS' and a['finalized'] and a['allocated']==a['freed']==1541
        assert not any(a[k] for k in ('unhanded_remaining','handed_live','release_unknown'))


def replies():
    rows = read('http.json.gz')['requests']
    data = {r['name']:r for r in rows}
    assert len(rows)==len(data)==15
    errors = {
        'query-only-count':'input[1].agent', 'query-only-compact':'input[1].agent',
        'plain-create':'input[1].agent','action-mismatch':'input[3].call_id',
        'invalid-owner':'input[1].agent.wrong', 'changed-user':'input[1].encrypted_content',
        'missing-header':'input[5].encrypted_content'}
    for name,row in data.items():
        if name in errors:
            err=row['body']['error']
            assert row['status']==400 and err['param']==errors[name]
            assert err['code']==('invalid_encrypted_content' if 'encrypted' in err['param'] else 'invalid_request')
        else:
            assert row['status']==200
    first = data['source-count']
    assert first['request']==data['header-count']['request']==data['query-only-count']['request']
    assert first['path'].endswith('?beta=true') and not data['header-count']['path'].endswith('?beta=true')
    assert not data['query-only-count']['multi_agent'] and first['multi_agent']
    assert first['body']['input_tokens']==data['header-count']['body']['input_tokens']==720
    assert data['window-count']['body']['input_tokens']==147
    compact = data['compact']
    assert compact['request']['input']==first['request']['input']
    window=compact['body']['output']
    assert [i['type'] for i in window]==['message','compaction']
    assert data['window-count']['request']['input']==data['window-reply']['request']['input'][:-1]==window
    assert window[0]['content']!=data['changed-user']['request']['input'][0]['content']
    auto=data['automatic']['body']
    assert [i['type'] for i in auto['output']]==['compaction','message']
    assert data['stored-reply']['request']==data['missing-header']['request']
    assert data['stored-reply']['request']['previous_response_id']==auto['id']
    assert data['stored-reply']['multi_agent'] and not data['missing-header']['multi_agent']
    for key in ('window-reply','automatic','stored-reply'):
        body=data[key]['body']
        assert body['status']=='completed' and body['error'] is None
        assert body['output'][-1]['content'][0]['text'].strip()=='794'
    assert data['core']['body']['choices'][0]['message']['content'].strip()=='15'
    api=runpy.run_path(str(HERE/'clients.py'))
    assert api['check'](read('clients.json.gz'))==162


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Use python3 -IB without optimization')
    runs(native())
    wait_history()
    replies()
    print('Verified native wait, history, projection and replay, two leases, 15 HTTP replies and 162 SDK observations')
