"""Replay the agent/custom dispatch checks without a device or network."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples.project_records import ProjectRecords, parse_custom_read
from tools.serve_responses import stream_client as reader

PREVIOUS = HERE.parent/'serve-prompt-agent-20261223'
SOURCE = 'src/server/responses_agent_execution.cpp'
TEST = 'tests/server_responses_execution_test.cpp'
NAME = 'multi_agent_list_agents'
RAW = 'READ docs/MODEL.md 1 3'


def read(path):
    return json.loads((HERE/path).read_bytes())


def unpack(path):
    return gzip.decompress((HERE/path).read_bytes())


def native():
    old = json.loads(unpack(PREVIOUS/'native.json.gz'))
    new = json.loads(unpack('native.json.gz'))
    assert (new['prior'], new['prior_server'], new['prior_protocol']) == (
        old['engine'], old['server'], old['protocol'])
    assert new['protocol'] != old['protocol']
    for build, base in [(old, PREVIOUS), (new, HERE)]:
        data = unpack(base/'sources.json.gz')
        assert sha256(data).hexdigest() == build['source_manifest']
        assert len(json.loads(data)) == build['sources']
    before = json.loads(unpack(PREVIOUS/'sources.json.gz'))
    files = json.loads(unpack('sources.json.gz'))
    assert before.keys() == files.keys()
    assert {k for k in files if before[k] != files[k]} == {SOURCE}
    assert new['changed'] == {SOURCE: [before[SOURCE], files[SOURCE]]}
    rebuilt = {'src/main.cpp', SOURCE}
    for path, digest in files.items():
        data = (ROOT/path).read_bytes()
        assert sha256(data).hexdigest() == digest, path
        if path.startswith(('include/', 'src/')) and b'chat_protocol_identity.h' in data:
            rebuilt.add(path)
    assert {key.split('.dir/')[1][:-2] for key in new['objects']} == rebuilt
    assert old['retained'].keys() == new['retained'].keys()
    assert {k for k, v in new['retained'].items() if v != old['retained'][k]} <= {
        'libq4t_server.a', 'CMakeFiles/q4t.dir/src/main.cpp.o'}
    for stage, build in [('first', old), ('units', new)]:
        link = read(stage+'-link.json')
        assert link['engine'] == build['engine'] and link['manifest'] == build['source_manifest']
        assert all(link['linked'][k] == v for k, v in build['libraries'].items())
        assert all(build['retained'][k] == v for k, v in link['linked'].items())
        assert ('route_test.cpp' if stage == 'first' else TEST) in link['inputs']
        for path, value in link['inputs'].items():
            source = HERE/'entry.cpp' if path == 'entry.cpp' else ROOT/(TEST if path == 'route_test.cpp' else path)
            assert sha256(source.read_bytes()).hexdigest() == value, path
    required = (HERE/'units-list.txt').read_text().splitlines()
    assert len(set(required)) == len(required) == 8
    first = (HERE/'first-test.txt').read_text().splitlines()
    assert [s for s in first if s.startswith('[FAIL]')] == ['[FAIL] '+s for s in required[:2]]
    assert (HERE/'units.txt').read_text().splitlines() == [
        *('[PASS] '+s for s in required), '8 tests, 8 passed, 0 failed, 0 skipped']
    audit = read('review-inventory.json')
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
    return new


def device(build):
    pub = read('../serve-combined-delivery-20261217/issued.json')['publication']
    assert pub['desired'] == 'STOPPED'
    assert read('preflight-lease.json')['status'] == 'COMMAND_FAILED'
    assert "KeyError: 'Q4T_MANAGED_LEASE_FD'" in (HERE/'preflight-driver.txt').read_text()
    assert 'assert cursor.sequence_number == after' in (HERE/'http-driver.txt').read_text()
    first, last = [json.loads(unpack(s+'.json.gz')) for s in ('first', 'restart')]
    assert first['status'] == 'INCOMPLETE' and last['status'] == 'PASS'
    assert first['protected'] == last['protected'] and first['pid'] != last['pid']
    assert last['snapshot'] and first['elapsed'] + last['elapsed'] < 600
    for key, run, folder, rc in [('http', first, 'live', 1), ('restart', last, 'restart', 0)]:
        lease = read(key+'-lease.json')
        assert lease['child_returncode'] == rc and lease['lease_inherited_by_child']
        assert lease['status'] == ('COMMAND_FAILED' if rc else 'COMPLETED')
        monitor = lease['nvml_session']
        assert monitor['status'] == 'OK' and monitor['worker_reaped']
        assert monitor['queries'] == monitor['completed_queries'] > 0
        assert run['engine'] == build['engine'] and run['protocol'] == build['protocol']
        assert run['revision'] == pub['publication_revision'] == 794 and run['registered'] == pub['engine']
        assert len(run['protected']) == pub['protected_files'] and run['protected_unchanged']
        assert run['starts'] == 1 and run['ports_free'] and run['model_exit'] == 0
        lines = (HERE/(folder+'-shutdown.txt')).read_text().splitlines()
        assert '0 in-flight remaining' in lines[0]
        reserved, quota = [json.loads(s[s.index('{'):]) for s in lines[1:]]
        assert reserved['status'] == 'PASS' and reserved['allocated'] == reserved['freed'] > 0
        assert quota['event'] == 'server_destroyed' and not quota['poisoned']
        assert all(quota[k] == 0 for k in ('charged_bytes', 'live_bytes', 'pending_bytes',
                                             'unknown_bytes', 'entries', 'contract_failures'))
    assert len(first['requests']) == 7 and len(last['requests']) == 5
    return first['requests'] + last['requests'], last


def check(rows, last):
    data = {r['name']: r for r in rows}
    assert list(data) == ['reserved-function', 'no-beta', 'regular', 'allowed', 'direct', 'stored',
                          'resume', 'restored', 'safe-resume', 'follow', 'history', 'saved-answer']
    post = {k:r['request'] for k, r in data.items() if r['method'] == 'POST'}
    body = {k:r['body'] for k, r in data.items()}
    assert list(post) == ['reserved-function', 'no-beta', 'regular', 'allowed', 'direct', 'follow']
    for k, r in data.items():
        assert r['status'] == (400 if k in ('reserved-function', 'no-beta') else 200)
        assert r['headers'].get('OpenAI-Beta') == (None if k in ('no-beta', 'regular')
                                                   else 'responses_multi_agent=v1')
        assert (r['path'] == '/v1/responses') == (k in post)
    assert body['reserved-function']['error']['param'] == 'tools'
    assert post['reserved-function']['tools'] == [dict(type='function', name=NAME)]
    assert body['no-beta']['error']['param'] == 'multi_agent'
    choice = dict(type='custom', name=NAME)
    live = post['direct']
    assert live['multi_agent'] == dict(enabled=True) and live['tool_choice'] == choice
    assert post['regular']['tool_choice'] == choice and 'multi_agent' not in post['regular']
    assert post['allowed']['multi_agent'] == live['multi_agent']
    assert post['allowed']['tool_choice'] == dict(type='allowed_tools', mode='required', tools=[choice])
    events = body['direct']
    assert [t['sequence_number'] for t in events] == list(range(len(events)))
    terminal = events[-1]['response']
    rid = terminal['id']
    route = '/v1/responses/'+rid
    assert data['stored']['path'] == data['restored']['path'] == route
    assert body['stored'] == body['restored'] and body['stored']['output'] == terminal['output']
    for key, resource, request in [('regular', body['regular'], post['regular']),
                                   ('allowed', body['allowed'], post['allowed']),
                                   ('direct', terminal, live), ('stored', body['stored'], live)]:
        options = dict(request=request, response_id=resource['id'])
        if key == 'stored':
            options.update(retrieval_include=[])
        call, = reader.response_client_calls(resource, **options)
        assert resource['output'] == [call] and call['caller'] == dict(type='direct')
        assert (call['type'], call['name'], call['input']) == ('custom_tool_call', NAME, RAW)
    assert rid == body['stored']['id'] and call['call_id'] == last['call_id']
    assert events[2]['item'] == dict(call, input='') and events[-2]['item'] == call
    assert events[2]['type'] == 'response.output_item.added' and events[-2]['type'] == 'response.output_item.done'
    assert all(t['type'] == 'response.custom_tool_call_input.delta' for t in events[3:-3])
    assert all(t['item_id'] == call['id'] for t in events[3:-2])
    assert events[-3]['type'] == 'response.custom_tool_call_input.done'
    assert ''.join(t['delta'] for t in events[3:-3]) == events[-3]['input'] == RAW
    assert events[-1]['type'] == 'response.completed'
    observed, safe = last['observed'], last['safe']
    assert (observed, safe) == (3, 1)
    for name, n in [('resume', observed), ('safe-resume', safe)]:
        assert data[name]['path'] == route+f'?stream=true&include_obfuscation=false&starting_after={n}'
        assert body[name] == events[n+1:]
    cursor = reader.ResponseStreamCursor(rid)
    try:
        reader.read_response_terminal(events[:observed+1], request=live, cursor=cursor)
    except reader.ResponseStreamProtocolError as exc:
        assert 'before a terminal' in str(exc)
    else:
        raise AssertionError('partial tool delivered')
    assert cursor.sequence_number == safe and not cursor.terminal
    assert reader.read_response_terminal(body['safe-resume'], request=live, cursor=cursor) == terminal
    assert cursor.terminal
    follow = post['follow']
    record = ProjectRecords(ROOT).read(parse_custom_read(call['input']))
    assert follow['previous_response_id'] == rid and follow['tool_choice'] == 'none'
    assert follow['input'] == reader.response_tool_outputs(
        body['stored'], {call['call_id']:json.dumps(record, ensure_ascii=False)}, **options)
    final = body['follow']
    answer_path = '/v1/responses/'+final['id']
    assert data['history']['path'] == answer_path+'/input_items?order=asc&limit=100'
    assert data['saved-answer']['path'] == answer_path
    question, recalled, result = body['history']['data']
    assert question['role'] == 'user' and recalled['input'] == RAW and recalled['name'] == NAME
    assert recalled['call_id'] == result['call_id'] == call['call_id']
    assert result['type'] == 'custom_tool_call_output' and json.loads(result['output']) == record
    assert final['status'] == 'completed' and final['output'] == body['saved-answer']['output']
    answer, = final['output']
    text, = answer['content']
    assert text['type'] == 'output_text' and text['text'] == 'qwen4_exp'
    assert '(qwen4_exp)' in record['source']['text'].splitlines()[0]


if __name__ == '__main__':
    assert not sys.flags.optimize
    check(*device(native()))
    print('Two prior failures, eight native checks, two starts, twelve requests, one tool result, qwen4_exp.')
