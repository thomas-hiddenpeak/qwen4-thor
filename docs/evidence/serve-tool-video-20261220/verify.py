"""Recheck pinned native comparison, tool contracts and real HTTPS receipts offline."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-video-history-20261220/continued'
REVISION = json.loads((HERE.parent/'serve-combined-delivery-20261217/issued.json').read_bytes())['publication']['publication_revision']


def read(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix == '.gz' else raw)


def digest(data):
    return sha256(data).hexdigest()


def identity(review):
    old, new = [read(p/'native.json') for p in (PRIOR, HERE)]
    assert (new['prior'], new['prior_protocol'], new['prior_server']) == (
        old['engine'], old['protocol'], old['server'])
    for p, pin in [(PRIOR, old), (HERE, new)]:
        raw = gzip.decompress((p/'sources.json.gz').read_bytes())
        assert digest(raw) == pin['source_manifest'] and len(json.loads(raw)) == pin['sources'] == 1157
    a, b = [read(p/'sources.json.gz') for p in (PRIOR, HERE)]
    assert a.keys() == b.keys() and set(new['changed']) == {
        'include/q4t/server/responses_input.h', 'src/server/responses_execution.cpp',
        'src/server/responses_input.cpp'}
    assert {k: [a[k], b[k]] for k in b if b[k] != a[k]} == new['changed']
    for path in new['changed']:
        assert path in read(HERE/'prompt/native.json')['changed']
        if path.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + path + '.o' in new['objects']
    assert len(new['objects']) == 240
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == {**old['retained'], 'libq4t_server.a': new['server'], main: new['objects'][main]}
    for name, pin in [('before', old), ('after', new), ('units', new)]:
        link = read(HERE/(name+'-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        for key, value in link['inputs'].items():
            if key=='tests/server_responses_async_test.cpp':
                assert digest(review['prior_test'].encode())==value
            else:
                assert digest(((ROOT if '/' in key else HERE)/key).read_bytes()) == value
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
    ingress = read(HERE/'ingress.json')
    assert ingress == read(PRIOR.parent/'ingress.json')
    assert all(b.get(k, v) == v for row in ingress['objects'].values() for k,v in row['inputs'].items())
    for key, source in read(HERE/'drivers.json.gz').items():
        compile(source, key, 'exec')
    return new['engine'], new['protocol'], ingress['binary']


def compare(data):
    assert '59 tests, 59 passed, 0 failed, 0 skipped' in data['first_units']
    assert digest(data['first_entry'].encode()) == data['first_link']['inputs']['entry.cpp']
    assert data['first_link']['engine'] == read(HERE/'native.json')['engine']
    assert '60 tests, 60 passed, 0 failed, 0 skipped' in data['units']
    assert '[PASS] responses_missing_parallel_result_locates_previous_or_reference' in data['units']
    assert not data['audit']['errors'] and data['audit']['mutation_checks'] == 41
    obs = data['results']
    before, after = (obs['records'][k] for k in ('before', 'after'))
    assert len(before) == 39 and set(after) == set(before) | {'continued'}
    changed = {}
    for k,row in after.items():
        new, count = row['result']
        assert new['status'] == count['status'] and new['code'] == count['code']
        assert (new['value'] or {}).get('param') == (count['value'] or {}).get('param')
        if k == 'continued':
            assert new['status'] == 200
            continue
        assert before[k]['body'] == row['body']
        old, prior_count = before[k]['result']
        assert old['status'] == prior_count['status'] == new['status']
        assert old['code'] == prior_count['code'] == new['code']
        if new['status'] == 200:
            messages = new['value']['messages']
            assert all(result['value']['messages'] == messages for result in (old, prior_count, count))
            if k != 'pending':
                tools = {m['tool_call_id']:m['content'] for m in messages if m['role']=='tool'}
                assert json.loads(tools['cversion']) == dict(rev=REVISION)
                assert tools['cvideo'][-1]['type'] == 'video_frames'
            continue
        x,y = old['value']['param'], new['value']['param']
        assert prior_count['value']['param'] == x
        if x != y:
            changed[k] = x, y
        if k.startswith('invalid-'):
            assert new['code'] == 'invalid_tool_output' and y.endswith('.output')
    assert changed == {
        'first-conv': ('input[2]', 'conversation'), 'second-conv': ('input[2]', 'conversation'),
        'second-ref': ('input[2]', 'input[3]'), 'second-page': ('input[2]', 'input[3]'),
        'second-explicit': ('input[1]', 'input[2]'), 'async': ('input[0]', 'input[1]'),
        'duplicate': ('input[2].call_id', 'input[1].call_id'), 'steer': ('input[0]', 'input[1]'),
        'reason': ('input[1]', 'input[3]')}
    assert obs['rejected']['status'] == 400 and obs['rejected']['value']['param']=='items[1].output'
    assert obs['reopen'] == obs['page'] + obs['accepted']
    assert [v['call_id'] for v in obs['accepted']] == ['cvideo','cversion']


def sdk_checks(sdk, rid, answer):
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    count = 0
    for tag, clients in sdk.items():
        assert set(clients) == ({'node'} if tag.startswith('node') else {'sync','asynchronous'})
        for client in clients.values():
            for mode in ('get','numeric','live','signed'):
                for select in ('ordinary','beta'):
                    row = client[mode+'/'+select]
                    assert not row['error'] and json.loads(row['value']) == answer
                    assert row['terminal'] == (mode!='get')
                    assert row['sequence'] == (None if mode=='get' else 28)
                    assert len(row['sent']) == (2 if mode in ('live','signed') else 1)
                    for i, path in enumerate(row['sent']):
                        expected = dict(beta=['true']) if select=='beta' else {}
                        if mode!='get':
                            expected['stream'] = ['true']
                        if mode=='numeric' or i:
                            expected['starting_after'] = [str(i)]
                        assert urlsplit(path).path == '/v1/responses/'+rid
                        assert parse_qs(urlsplit(path).query) == expected
                    count += 1
    assert count == 80

def prompt_checks():
    stages = [HERE/'prompt', HERE/'fields']
    hosts = [read(d/'host.json.gz') for d in stages]
    assert 'Prompt requires request and variable types' in hosts[0]['setup']
    assert '5 tests, 3 passed, 2 failed, 0 skipped' in hosts[0]['first']
    assert '5 tests, 4 passed, 1 failed, 0 skipped' in hosts[1]['first']
    assert 'input[0].id' in hosts[1]['first']
    test = 'tests/server_responses_async_test.cpp'
    current = (ROOT/test).read_bytes()
    previous = HERE
    for i, directory in enumerate(stages):
        host = hosts[i]
        assert host['arch']=='aarch64' and 'Thor' in host['model']
        assert '5 tests, 5 passed, 0 failed, 0 skipped' in host['units']
        assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
        for name in ('responses_missing_parallel_result_locates_previous_or_reference',
                     'responses_parallel_errors_exclude_registered_prompt_prefix')[i:]:
            assert '[FAIL] '+name in host['first'] and '[PASS] '+name in host['units']
        for key, source in host['drivers'].items():
            compile(source, key, 'exec')
        old, new = read(previous/'native.json'), read(directory/'native.json')
        assert (new['prior'],new['prior_server'],new['prior_protocol']) == (
            old['engine'],old['server'],old['protocol'])
        before, after = read(previous/'sources.json.gz'), read(directory/'sources.json.gz')
        assert digest(gzip.decompress((directory/'sources.json.gz').read_bytes()))==new['source_manifest']
        assert set(before)==set(after)
        assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == new['changed']
        expected = {'src/server/responses_execution.cpp'}
        if i==0:
            expected.update({'include/q4t/server/responses_execution.h',
                             'include/q4t/server/responses_input.h','src/server/responses_input.cpp'})
        assert set(new['changed']) == expected
        for key in expected:
            if key.endswith('.cpp'):
                assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in new['objects']
        main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
        assert new['retained'] == {**old['retained'], 'libq4t_server.a':new['server'],main:new['objects'][main]}
        for label, pin in [('first',old),('units',new)]:
            link = read(directory/(label+'-link.json'))
            assert (link['manifest'], link['engine']) == (pin['source_manifest'],pin['engine'])
            for key,value in link['inputs'].items():
                if key == test:
                    assert digest(hosts[1]['prior_test'].encode() if i==0 else current) == value
                else:
                    assert digest(((ROOT if '/' in key else directory)/key).read_bytes()) == value
            assert all(link['linked'][k] == pin['retained'][k] == v for k,v in pin['libraries'].items())
        previous=directory
    for key in read(stages[0]/'native.json')['changed']:
        assert digest((ROOT/key).read_bytes()) == after[key]
    return hosts[0]


def https(obs, sdk, binaries):
    r = obs['result']
    log = r['business']
    assert (r['engine'],r['protocol'],r['ingress']) == binaries
    assert log['status'] == r['status'] == 'PASS' and not log['errors']
    assert r['starts'] == 1 and r['pid']==log['model_pid'] and r['model_exit']==0
    assert r['registered_revision'] == REVISION == 794 and r['runtime']==dict(mtp_enabled=False,media_enabled=True)
    assert r['ports_free'] and r['protected_unchanged'] and len(r['protected'])==13
    assert len(log['requests']) == len(obs['messages']) == 23
    replies, requests, routes = {}, {}, {}
    fields = {'partial':'conversation','wrong':'input[1].output','ambiguous':'input[0].call_id',
              'absent':'input[3]'}
    for rec in log['requests']:
        name = rec['name']
        encoded, wire = obs['messages'][name]
        data = base64.b64decode(encoded, validate=True)
        assert digest(data)==rec['request'] and digest(wire.encode())==rec['reply']
        assert rec['owner']==('beta' if name=='foreign' else 'alpha')
        assert rec['method']==('POST' if data else 'GET')
        routes[name] = rec['path']
        if name in ('mp4','webm'):
            filename = 'transition.mp4' if name=='mp4' else 'blue-red.webm'
            assert rec['path']=='/v1/files'
            assert data.split(b'Content-Type: application/octet-stream\r\n\r\n')[1]==(
                ROOT/'tests/fixtures/file_video'/filename).read_bytes()+b'\r\n--fixture--\r\n'
        elif data:
            requests[name] = json.loads(data)
        if name in ('interrupted','resumed'):
            replies[name] = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
        else:
            replies[name] = json.loads(wire)
        cause = name.removesuffix('-count')
        assert rec['actual']==rec['expected']==(400 if cause in fields else 404 if name=='foreign' else 200)
        if cause in fields:
            error = replies[name]['error']
            assert error['param']==fields[cause]
            assert error['code']==('invalid_tool_output' if cause=='wrong' else 'invalid_request')
        if name.endswith('-count'):
            assert rec['path']=='/v1/responses/input_tokens'
    assert replies['unchanged']==replies['before']
    assert len(replies['before']['data'])==4 and len(replies['page']['data'])==7
    assert requests['create']['items'][0]['tools'][0]['output_schema']['properties']['rev']=={'type':'integer'}
    assert requests['interrupted']['conversation']==replies['create']['id']
    rows = replies['page']['data']
    assert rows[:4]==replies['before']['data']
    assert [m['call_id'] for m in rows if m['type']=='function_call_output']==['cvideo','cversion']
    assert rows[4]['output']==[dict(type='input_file',file_id=replies['mp4']['id'])]
    assert json.loads(rows[5]['output'])==dict(rev=REVISION)
    events = replies['interrupted']+replies['resumed']
    assert len(replies['interrupted'])==1 and [e['sequence_number'] for e in events]==list(range(29))
    assert events[0]['type']=='response.created' and events[-1]['type']=='response.completed'
    full = replies['full']
    assert full == events[-1]['response'] and full['id']==events[0]['response']['id']
    assert routes['full']==routes['foreign']=='/v1/responses/'+full['id']
    assert routes['resumed']==routes['full']+'?stream=true&starting_after=0'
    assert replies['foreign']['error'] and requests['interrupted']['background'] and requests['interrupted']['stream']
    for key,create,tokens in [('forward','forward',1357),('swapped','swapped',1355),('reverse','interrupted',1357)]:
        req = requests[create]
        assert req['text']['format']['strict'] and req['temperature']==0
        assert {k:req[k] for k in requests[key+'-count']}==requests[key+'-count']
        tools = req['input'][-2:]
        ids = ['cversion','cvideo']
        assert [t['call_id'] for t in tools]==(ids if key=='forward' else ids[::-1])
        values = {t['call_id']:t['output'] for t in tools}
        assert json.loads(values['cversion']) == dict(rev=REVISION)
        fid = replies['webm' if key=='swapped' else 'mp4']['id']
        assert values['cvideo']==[dict(type='input_file', file_id=fid)]
        res = full if key=='reverse' else replies[key]
        assert res['status']=='completed'
        content = ''.join(p['text'] for m in res['output'] if m['type']=='message'
                          for p in m['content'] if p['type']=='output_text')
        if key=='reverse':
            assert content==''.join(e['delta'] for e in events if e['type']=='response.output_text.delta')
        answer = dict(rev=REVISION,start='blue',end='red') if key=='swapped' else dict(rev=REVISION,start='red',end='blue')
        assert json.loads(content)==answer==log['answers'][key]['answer']
        assert replies[key+'-count']['input_tokens']==res['usage']['input_tokens']==tokens
    sdk_checks(sdk,full['id'],log['answers']['reverse']['answer'])
    assert len([s for s in obs['model'] if 'event=end' in s and 'outcome=success' in s])==3
    assert any('shutdown complete (0 in-flight remaining)' in s for s in obs['model'])
    quota, = [json.loads(s[s.index('{'):]) for s in obs['model'] if 'server_destroyed' in s]
    assert quota['enabled'] and not any(quota[k] for k in (
        'entries','charged_bytes','live_bytes','poisoned','pending_bytes',
        'unknown_bytes','contract_failures','backend_failures'))


def check_lease(obs):
    lease = read(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    session = lease['nvml_session']
    assert session['status'] == session['shutdown']['status'] == 'OK' and session['worker_reaped']
    queries = obs['queries']
    assert session['queries'] == session['completed_queries'] == len(queries) == 45
    assert all(q['status'] == 'OK' and q['worker_pid'] == session['worker_pid'] for q in queries)
    assert any(obs['result']['pid'] in q['pids'] for q in queries) and queries[-1]['pids'] == []
    events = obs['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 300
    checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(checks) == 45 and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    host = read(HERE/'host.json.gz')
    compare(host)
    records = read(HERE/'device.json.gz')
    https(records,host['sdk'],identity(prompt_checks()))
    check_lease(records)
    print('PASS 60 native tests, 39 paired inputs and reopen, 23 HTTPS, 29 events, 80 SDK replays, 5 prompt and history regressions across 2 fixes')
