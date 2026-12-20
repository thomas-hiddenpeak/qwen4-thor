"""Check the native projection, build inputs and isolated Thor business."""
import gzip
from hashlib import sha256
import itertools
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-chatkit-session-cache-20261220'


def load(name, folder=HERE):
    raw = (folder/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def binaries():
    main = load('native.json.gz')
    old = load('fixed-native.json.gz', PREVIOUS)
    assert (old['engine'], old['server'], old['protocol']) == (
        main['prior'], main['prior_server'], main['prior_protocol'])
    key = 'src/server/responses_input.cpp'
    media = 'src/server/responses_execution_mcp_media.cpp'
    prior = load('fixed-sources.json.gz', PREVIOUS)
    updates = {p:digest(ROOT/p) for p in (key, media)}
    assert main['changed'] == {p:[prior[p], current] for p,current in updates.items()}
    assert 'CMakeFiles/q4t_server.dir/'+media+'.o' in main['objects']
    assert main['protocol'] != main['prior_protocol']
    assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in main['objects']
    assert main['source_manifest'] == sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()
    sources = load('sources.json.gz')
    assert len(sources) == main['sources'] and sources[key] == main['changed'][key][1]
    assert prior | updates == sources
    for name, engine in [('before',old),('after',main),('units',main)]:
        link = load(name+'-link.json')
        assert link['manifest'] == engine['source_manifest'] and link['engine'] == engine['engine']
        assert link['linked']['libq4t_server.a'] == engine['server']
        for path, expected in link['inputs'].items():
            assert digest((ROOT if '/' in path else HERE)/path) == expected
    required = (HERE/'required.txt').read_text().splitlines()
    assert len(set(required)) == len(required) == 36
    assert 'responses_mcp_decision_between_parallel_results_preserves_owners' in required
    tests = (HERE/'units.txt').read_text().splitlines()
    assert sorted(tests[:-1]) == sorted('[PASS] '+name for name in required)
    assert tests[-1] == '36 tests, 36 passed, 0 failed, 0 skipped'
    assert 'responses_mcp_media_leaves_direct_calls_for_the_client' in required
    first = load('initial.json.gz')
    assert first['native']['changed'] == {key:main['changed'][key]}
    assert first['native']['engine'] == first['device']['engine'] == first['units']['engine'] != main['engine']
    assert first['units']['linked']['libq4t_server.a'] == first['native']['server']
    assert 'missing output for a tool call' in first['failure'] and 'PrepareToolMedia' in first['failure']
    assert first['disposition'].startswith('NOT_ACCEPTED')
    assert first['lease']['status']=='COMPLETED' and first['lease']['nvml_session']['worker_reaped']
    assert first['device']['protected_unchanged'] and first['device']['ports_free']
    assert first['device']['model_exit']==0 and first['device']['starts']==1
    return main


def projection(cases):
    rows = load('projection.json.gz')
    mixed = cases['rows']['approved/mixed/key']
    base = mixed['source']['resource']['output']
    index = 0
    for prefix in (base, base[:1]+base[2:]+base[1:2]):
        for tail in itertools.permutations(mixed['body']['input']):
            row = rows[index]
            index += 1
            assert row['body'] == dict(tools=mixed['body']['tools'],input=prefix+list(tail))
            items = row['after']
            assert len(items) == 5
            assistant, = [item for item in items if 'tool_calls' in item]
            assert [c['id'] for c in assistant['tool_calls']] == ['first','last']
            slot = items.index(assistant)
            assert slot == int(prefix == base)
            results = [item for item in tail if 'call_id' in item]
            assert items[slot+1:slot+3] == [
                dict(role='tool',tool_call_id=r['call_id'],content=r['output']) for r in results]
            for item, original, role in ((items[0 if slot else 3],base[1],'assistant'),
                                         (items[-1],mixed['body']['input'][1],'user')):
                assert item['role']==role and item['content'].startswith('[MCP approval]\n')
                assert json.loads(item['content'].split('\n',1)[1]) == original
            if slot and tail[-1]['type']=='mcp_approval_response':
                assert row['before']==items
            else:
                assert row['before'].endswith(' missing output for a tool call')
    assert index == len(rows) == 12


def device(main):
    sys.path.insert(0, str(ROOT))
    from tools.serve_responses.stream_client import (
        ResponseStreamProtocolError, verified_response_tool_submission)
    first = load('initial.json.gz')['device']
    failure, = (row for row in first['requests'] if row['name']=='paired-parent')
    assert failure['status']==400 and failure['response']['error']['message']=='missing output for a tool call'
    assert failure['response']['error']['param']=='input[2]'
    original = {row['name']:row for row in first['requests']}
    mixed = original['approved-submission']
    assert mixed['status']==200 and [x['type'] for x in mixed['request']['input']] == [
        'function_call','custom_tool_call','custom_tool_call_output','mcp_approval_response','function_call_output']
    assert original['approved-inputs']['reads']==1 and original['denied-replay']['reads']==1
    final = load('thor.json.gz')
    assert final['status']=='PASS' and final['starts']==1 and final['elapsed'] < 360
    assert final['protected']==first['protected'] and len(final['protected'])==13
    assert final['protected_unchanged'] and final['model_exit']==0 and final['ports_free']
    assert final['revision']==794 and final['engine']==main['engine']!=final['registered']
    assert final['protocol']==main['protocol']
    lease = load('lease.json')
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['compute_backend']=='nvml'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['completed_queries']>0 and lease['lease_inherited_by_child']
    rows = {r['name']:r for r in final['requests']}
    assert len(rows)==len(final['requests'])==13
    assert all(r['status']==(400 if k in ('missing','mismatch') else 200) for k,r in rows.items())
    for k,param in [('missing','previous_response_id'),('mismatch','input[1].call_id')]:
        assert rows[k]['response']['error']['param']==param and rows[k]['reads']==rows[k]['resources']==0
    source, = final['peer']['resource_reads']
    tool, = final['peer']['calls']
    assert source==tool['source'] and source['sha256']==digest(ROOT/'docs/MODEL.md')
    assert source['citation']=='[docs/MODEL.md:L1-L3]'
    assert final['peer']['methods'].count('tools/call')==final['peer']['methods'].count('resources/read')==1
    def answer_text(reply):
        return ''.join(p['text'] for item in reply['output'] if item['type']=='message'
                       for p in item['content'] if p['type']=='output_text')
    for label in ('allow','deny'):
        approved = label=='allow'
        parent = rows[label+'-parent']
        assert parent['request']==failure['request']
        assert parent['reads']==int(not approved)
        response = parent['response']
        assert response['status']=='completed'
        calls = response['output']
        assert [x['type'] for x in calls]==['mcp_list_tools','function_call','message','mcp_approval_request']
        fn, ask = calls[1], calls[-1]
        assert fn['name']=='read_release_number' and json.loads(fn['arguments'])=={}
        assert ask['name']=='read_project_record' and json.loads(ask['arguments'])==dict(
            path='docs/MODEL.md',start_line=1,line_count=3)
        sent, again = rows[label+'-submission'], rows[label+'-replay']
        body = sent['request']
        assert body['previous_response_id']==response['id']
        decision = dict(type='mcp_approval_response',approval_request_id=ask['id'],approve=approved)
        result = dict(type='function_call_output',call_id=fn['call_id'],output=str(final['revision']))
        assert body['input']==([decision,result] if approved else [result,decision])
        opts = dict(request=parent['request'], response_id=response['id'],
                    mcp_decisions=[dict(proposal=ask, approve=approved)])
        results = {fn['call_id']:result['output']}
        assert verified_response_tool_submission(response, results, body, **opts)==body
        if approved:
            missing = rows['missing']['request']
            assert missing==dict(body, input=[decision])
            try:
                verified_response_tool_submission(response, {}, missing,
                                                  confirmed_call_ids=[fn['call_id']], **opts)
            except ResponseStreamProtocolError as exc:
                assert 'synchronous' in str(exc)
            else:
                raise AssertionError('sibling write cannot fill a parent result')
        assert sent['key'] and again['key'] and again['request']==dict(body,q4t_replay_only=True)
        receipt = sent['response']
        assert receipt['status']=='completed' and receipt['previous_response_id']==response['id']
        assert rows[label+'-get']['path']=='/v1/responses/'+receipt['id']
        for r in (sent,again,rows[label+'-get']):
            assert r['reads']==r['resources']==1 and r['response']['id']==receipt['id']
            assert r['response']['output']==receipt['output']
        page = rows[label+'-inputs']['response']['data']
        assert page[1:-2]==calls
        for old,new in zip(body['input'],page[-2:],strict=True):
            assert old.items() <= new.items()
        assert final['checks'][label+'-submission'] and final['checks'][label+'-reader']
        call, = (x for x in receipt['output'] if x['type']=='mcp_call')
        assert call['approval_request_id']==ask['id'] and call['arguments']==ask['arguments']
        if approved:
            assert call['status']=='completed' and source['citation'] in call['output']
            title = source['text'].splitlines()[0].split(': ',1)[1]
            assert json.loads(answer_text(receipt))==dict(title=title.lstrip('# '),citation=source['citation'])
        else:
            assert call['status']=='failed' and 'mcp_approval_denied' in json.dumps(call['error'])
    assert answer_text(rows['after']['response']).strip()=='42'
    print('Thor: 12 projections, 36 units, mixed approval and denial, 13 HTTP requests, 1 project read')


def verify_native(samples):
    projection(samples)
    device(binaries())
