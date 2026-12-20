"""Verify the asynchronous SDK handoffs without a running service."""
import copy
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples

from tools.project_tasks import store
ISSUE = HERE.parent / 'serve-combined-delivery-20261217'


def load(path):
    return json.loads(path.read_bytes())


def verify(data):
    r = data['result']
    pub = load(ISSUE / 'issued.json')['publication']
    package = load(ISSUE / 'registration/packages.json')['primary']
    reader = load(HERE.parent / 'serve-response-action-refusal-20261220/readback.json')
    assert data['client']['files'] == len(reader['files']) == 8
    assert data['client']['sha256'] == reader['final_archive_sha256']
    assert r['reader'] == reader['files']['tools/serve_responses/stream_client.py']
    for name, expected in reader['files'].items():
        assert hashlib.sha256((HERE.parents[2] / name).read_bytes()).hexdigest() == expected
    # Keep the actual L2 identities. The review fix changes only local
    # preflight. Reverse every recorded hunk and require byte identity.
    inputs = load(HERE / 'client-identities.json')
    assert inputs['live_commit'] == 'dffccf7c960b8d4561eb62f26c759ae44b358858'
    pins = inputs['programs']
    expected = {
        'tools/examples/response_project_receipt.py': (r['program'], [241, 284, 486]),
        'tools/examples/js/response_project_receipt.mjs': (
            '1bbbb483efc205bf353ca047720a4e8a9b363d0f7b353e3ec088582e6b7cf56b', [11, 36]),
        'tools/examples/js/response_project_store.py': (
            '6073061561888964d887b7c7a3b7cfd737c28d00e06b744334e2808bcdae89ac', []),
    }
    assert pins.keys() == expected.keys()
    for name, (live, locations) in expected.items():
        source = (HERE.parents[2] / name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == pins[name]['checked']
        lines = source.decode().splitlines(keepends=True)
        edits = pins[name]['preflight_edits']
        assert [edit['line'] for edit in edits] == locations
        for edit in reversed(edits):
            start = edit['line'] - 1
            end = start + len(edit['added'])
            assert lines[start:end] == edit['added']
            lines[start:end] = edit['original']
        assert hashlib.sha256(''.join(lines).encode()).hexdigest() == live == pins[name]['live']
    assert r['sdk'] == '3.55.1' and r['revision'] == pub['publication_revision'] == 794
    assert r['engine'] == pub['engine'] == package['binary']
    assert r['manifest'] == pub['primary'] == package['manifest_sha256']
    assert r['ingress'] == package['ingress_sha256']
    assert r['status'] == 'OBSERVED' and r['starts'] == 1 and r['exit'] == 0
    assert r['protected'] == pub['protected_files'] == 13 and r['unchanged'] and r['ports_free']
    lease = load(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    verify_lease_samples(lease, data['queries'])
    assert {tuple(q['pids']) for q in data['queries']} == {(), (r['pid'],)}
    events = data['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 600
    assert all(not e['conflicts'] and not e['unreadable_processes']
               for e in events if e['event'] in ('monitor', 'preflight'))
    assert sum(e['event'] == 'monitor' for e in events) > 0

    assert len(set(r['gateways'])) == len(r['gateways']) == 2
    ledger = data['ledger']
    assert ledger['enabled'] and not any(ledger[k] for k in (
        'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
        'backend_failures', 'contract_failures'))
    assert r['receipt']['lookup_field'] == 'q4t_replay_only' and r['receipt']['requires_store']
    assert len(data['ends']) == len(r['snapshots']) == 4
    assert len(r['actions']) == len({a['pid'] for a in r['actions']}) == 8
    assert r['business_requests'] == 9
    usage = []
    for beta, clients in [
            (False, ['python-2.8.1', 'node-6.34.0', 'python-3.42.1', 'node-6.34.0']),
            (True, ['node-7.47.0', 'python-2.33.0', 'node-7.47.0', 'python-3.55.1'])]:
        actions = [a for a in r['actions'] if a['beta'] is beta]
        assert [a['sdk'] for a in actions] == clients
        assert [a['name'] for a in actions] == ['drop', 'cut', 'resume', 'local']
        assert [a['gateway'] for a in actions] == [g for g in r['gateways'] for _ in range(2)]
        assert [a['reads'] for a in actions] == [[], ['open', 'close'], [], []]
        assert [a['code'] for a in actions] == ([0, 74, 0, 0] if beta else [74, 0, 0, 0])
        for action in actions:
            assert all((q['sdk'], q['pid']) == (action['sdk'], action['pid']) for q in action['rows'])
        if beta:
            assert actions[0]['rows'][-1]['dropped']
        assert [sum('method' in q for q in a['rows']) for a in actions] == [1, 2, 1, 0]
        rows = [q for a in actions for q in a['rows']]
        assert [q['mime'] for q in rows if q.get('http') == 200] == [
            'application/json', 'application/json', 'text/event-stream', 'application/json']
        calls = [q for q in rows if 'method' in q]
        call, replay, answer, get = calls
        assert [c['method'] for c in calls] == ['POST', 'POST', 'POST', 'GET']
        assert all(c['retries'] == 0 for c in calls)
        saved = r['operations']['beta' if beta else 'ordinary']
        intent, binding, result = saved['intent'], saved['claim'], saved['result']
        first, second = binding['response_id'], saved['answer-id']['id']
        assert first != second == actions[1]['rows'][-1]['cut']
        suffix = '?beta=true' if beta else ''
        assert [c['path'] for c in calls] == [
            '/v1/responses' + part + suffix for part in ('', '', '', '/' + second)]
        assert get['key'] is get['body'] is None
        assert intent['version'] == 'responses-release-v3' and intent['answer_format'] == 'json_schema'
        assert intent.get('selector') == (suffix[1:] if beta else None)
        assert intent['call'] == dict(key=call['key'], body=call['body'])
        assert call['key'] == replay['key'] != answer['key'] == intent['answer_key']
        assert replay['body'] == dict(call['body'], q4t_replay_only=True)
        assert result['answer'] == dict(key=answer['key'], body=answer['body'])
        assert result['binding'] == binding and binding['intent'] == store.digest(intent)
        assert saved['answer-id']['operation'] == store.digest(result['answer'])
        for request, turn, rid in ((call, 'call', first), (answer, 'answer', second)):
            body = request['body']
            assert not {'beta', 'betas', 'q4t_replay_only'}.intersection(body)
            assert body['store'] is body['background'] is True
            assert body['stream'] is (turn == 'answer')
            obj = r['snapshots'][rid]
            assert obj['status'] == 'completed' and obj['model'] == body['model']
            assert obj['metadata'] == body['metadata'] and body['metadata']['turn'] == turn
            assert request['key'] == body['metadata']['job'] + '-' + turn
            assert obj['id'] == rid and obj['previous_response_id'] == body.get('previous_response_id')
            counts = obj['usage']
            assert counts['input_tokens'] > 0 and counts['output_tokens'] > 0
            assert counts['total_tokens'] == counts['input_tokens'] + counts['output_tokens']
            usage.append(counts)
            line = data['ends'][len(usage)-1]
            assert f' id={rid} event=end ' in line and ' released=1 ' in line and ' reason=completed ' in line
        assert answer['body']['previous_response_id'] == first
        prefix, = saved['prefix']
        assert prefix['type'] == 'response.created' and prefix['sequence_number'] == 0
        assert prefix['response']['id'] == second
        assert prefix['response']['metadata'] == answer['body']['metadata']
        assert 'text' not in call['body'] and call['body']['tools'] == answer['body']['tools']
        tool, = call['body']['tools']
        schema = dict(type='object', properties=dict(publication_revision=dict(type='integer')),
                      required=['publication_revision'], additionalProperties=False)
        assert tool['name'] == 'read_release_record' and tool['output_schema'] == schema and tool['strict']
        assert answer['body']['text']['format'] == dict(type='json_schema', name='release', strict=True, schema=schema)
        item, = r['snapshots'][first]['output']
        assert item['name'] == tool['name'] and item['type'] == 'function_call' and json.loads(item['arguments']) == {}
        output, = answer['body']['input']
        assert output['type'] == 'function_call_output'
        assert output['call_id'] == item['call_id'] == binding['call_id']
        text, = r['snapshots'][second]['output']
        assert text['type'] == 'message' and text['role'] == 'assistant' and text['status'] == 'completed'
        assert text.get('phase') in (None, 'final_answer')
        part, = text['content']
        assert part['type'] == 'output_text' and part.get('refusal') is None
        assert part['text'] == output['output'] == json.dumps(dict(publication_revision=794))
        path = 'docs/evidence/serve-combined-delivery-20261217/issued.json'
        assert intent['record'] == path
        assert intent['sha256'] == hashlib.sha256((ISSUE/'issued.json').read_bytes()).hexdigest()
        source = dict(publication_revision=794, sha256=intent['sha256'], citation=f'[{path}:L4-L6]')
        assert result['source'] == source
        proof = dict(response_id=second, previous_response_id=first, call_id=item['call_id'], **source)
        assert [q['proof'] for q in rows if 'proof' in q] == [proof, proof]
        tip = saved['tip']
        assert tip['sha256'] == store.digest(tip['value'])
        assert saved['final'] == dict(answer=proof, result=store.digest(result), history=tip['value']['digest'])
    observations = r['observations']
    assert [o['label'] for o in observations] == ['start', 'call', 'answer', 'call', 'answer', 'end']
    for index, item in enumerate(observations):
        charges = usage[:index]
        assert item['alpha'] == dict(admitted=len(charges), reserved=0,
                                     tokens=sum(v['total_tokens'] for v in charges))
        assert item['beta'] == dict(admitted=0, tokens=0, reserved=0)
        assert item['owned'] == item['running'] == 0
        assert item['prompt'] == sum(v['input_tokens'] for v in charges)
        assert item['generated'] == sum(v['output_tokens'] for v in charges)


def contracts():
    host = json.loads(gzip.decompress((HERE/'contracts.json.gz').read_bytes()))
    assert set(host['node']) == {'6.34.0', '7.47.0'}
    for output in host['node'].values():
        assert '\n# tests 8\n# suites 0\n# pass 8\n# fail 0\n# cancelled 0\n# skipped 0\n' in output
        assert 'ok ' in output and 'overrides cannot start, resume or obtain an offline proof' in output
    assert [row['version'] for row in host['identity']] == [row['version'] for row in host['python']]
    headers = ('aUthORIZATION', 'OpenAI-Organization', 'OpEnAI-PrOJect', 'openai-beta', 'idempotency-key', 'Host')
    blocked = [[stage, origin, field] for stage in ('new', 'lost', 'local')
               for origin in ('sdk', 'http', 'callback')
               for field in (headers if origin != 'callback' else ('provider',))]
    for row in host['identity']:
        assert row['sync'] == row['async'] == dict(blocked=blocked, requests=0)
    host = host['python']
    assert sorted(data['version'] for data in host) == ['2.33.0', '2.8.1', '3.42.1', '3.55.1']
    for data in host:
        assert len(data['rows']) == 6
        assert {(row['beta'], row['case']) for row in data['rows']} == {
            (beta, case) for beta in (False, True) for case in ('307', '308', 'query')}
        for row in data['rows']:
            assert row['named'] == data['version'].startswith('3.')
            if row['case'] == 'query':
                assert row['reads'] == 0 and row['sends'] == row['targets'] == []
                assert row['outcomes'] == ['query', 'query']
                continue
            code = int(row['case'])
            assert row['outcomes'] == [code, code, 'pending', code, code, 'cut', code, 'proof', 'proof']
            assert row['reads'] == 1 and len(row['targets']) == 9
            assert row['sends'] == ['POST']*3 + ['GET'] + ['POST']*3 + ['GET']*2
            for path, method in zip(row['targets'], row['sends']):
                base, sep, query = path.partition('?')
                assert (base == '/v1/responses' if method == 'POST' else base.startswith('/v1/responses/resp_'))
                assert sep + query == ('?beta=true' if row['beta'] else '')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    contracts()
    data = json.loads(gzip.decompress((HERE/'observation.json.gz').read_bytes()))
    verify(data)
    changes = [
        (('operations', 'beta', 'intent', 'selector'), 'ordinary'),
        (('operations', 'ordinary', 'claim', 'call_id'), 'another_call'),
        (('operations', 'ordinary', 'prefix', 0, 'sequence_number'), 1),
        (('actions', 1, 'rows', 0, 'key'), 'another_key'),
        (('actions', 5, 'rows', -1, 'proof', 'publication_revision'), 793),
        (('actions', 6, 'reads'), ['open', 'close']),
        (('actions', 7, 'gateway'), data['result']['gateways'][0]),
        (('observations', -1, 'alpha', 'tokens'), 500),
        (('observations', 2, 'alpha', 'reserved'), 1),
        (('program',), 'other'), (('unchanged',), False), (('ports_free',), False)]
    for path, value in changes:
        mutated = copy.deepcopy(data)
        node = mutated['result']
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        try:
            verify(mutated)
        except AssertionError:
            continue
        raise ValueError(path)
    print('Six SDK versions, two interrupted project queries, two reads and four charges verified')


if __name__ == '__main__':
    main()
