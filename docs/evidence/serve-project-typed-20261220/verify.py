"""Apply the beta recovery checks and verify typed results without a running service."""
import copy
import csv
from decimal import Decimal
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples

SDK = HERE.parent / 'serve-sdk-beta-recovery-20261219'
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
    program = HERE.parents[2] / 'tools/examples/response_project_receipt.py'
    assert r['program'] == hashlib.sha256(program.read_bytes()).hexdigest()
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
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 410
    assert all(not e['conflicts'] and not e['unreadable_processes']
               for e in events if e['event'] in ('monitor', 'preflight'))
    assert sum(e['event'] == 'monitor' for e in events) > 0

    assert len(set(r['gateways'])) == len(r['gateways']) == 2
    ledger = data['ledger']
    assert ledger['enabled'] and not any(ledger[k] for k in (
        'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
        'backend_failures', 'contract_failures'))
    assert r['receipt']['lookup_field'] == 'q4t_replay_only' and r['receipt']['requires_store']
    assert len(data['ends']) == 2
    actions=r['actions']
    assert len(set(a['pid'] for a in actions)) == len(actions) == 6
    assert [a['sdk'] for a in actions] == ['2.8.1','3.55.1','2.33.0','2.33.0','3.42.1','3.55.1']
    assert [a['name'] for a in actions] == ['drop-call-create','recover','wrong-selector','cut-answer-id','resume','local']
    assert [a['code'] for a in actions] == [74,0,0,74,0,0]
    for i,a in enumerate(actions):
        assert a['gateway'] == r['gateways'][int(i>=4)]
        assert all(row['pid'] == a['pid'] and row['sdk'] == a['sdk'] for row in a['rows'])
    rows=[row for a in actions for row in a['rows']]
    paths=[row for row in rows if 'path' in row]
    calls=[row for row in rows if 'request' in row]
    assert [row['request'] for row in calls] == ['call-create','call-lookup','call-get','answer-create','answer-get']
    assert [row['method'] for row in calls] == ['POST','POST','GET','POST','GET']
    assert all(row['retries'] == 0 for row in calls)
    assert [row['http'] for row in rows if 'http' in row] == [200]*5
    assert [row['mime'] for row in rows if 'mime' in row] == [
        'application/json'] * 3 + ['text/event-stream', 'application/json']
    assert [row['named'] for row in paths] == [False, True, False, False, True]
    assert actions[0]['rows'][-1]['http'] == 200
    assert len(actions[2]['rows']) == 1 and actions[2]['rows'][0]['wrong_selector']
    assert actions[3]['rows'][-1]['saved'] == 'answer-id'
    assert len(actions[5]['rows']) == 1
    assert r['intent']['version'] == 'responses-release-v3'
    assert r['intent']['selector'] == 'beta=true'
    assert r['intent']['answer_format'] == 'json_schema'
    saved = {row['saved']: row['value'] for row in rows if 'saved' in row}
    assert [row['saved'] for row in rows if 'saved' in row] == [
        'intent', 'call-id', 'claim', 'result', 'answer-id', 'answer-tip.next', 'final']
    call, lookup, get, answer, final = calls
    assert r['intent']['call'] == saved['intent'] == dict(key=call['key'], body=call['body'])
    assert lookup['body'] == dict(call['body'], q4t_replay_only=True)
    assert call['key'] == lookup['key'] != answer['key'] == r['intent']['answer_key']
    for create in (call, answer):
        assert not {'beta', 'betas', 'q4t_replay_only'}.intersection(create['body'])
        assert create['body']['background'] and create['body']['store']
    assert not call['body']['stream'] and answer['body']['stream']
    schema = dict(type='object', properties=dict(publication_revision=dict(type='integer')),
                  required=['publication_revision'], additionalProperties=False)
    assert 'text' not in call['body']
    assert call['body']['tools'] == answer['body']['tools']
    function, = call['body']['tools']
    assert function['output_schema'] == schema
    assert function['name'] == 'read_release_record' and function['strict'] is True
    assert answer['body']['text']['format'] == dict(type='json_schema', name='release', strict=True, schema=schema)
    first, second = get['rid'], final['rid']
    assert first != second
    assert [row['path'] for row in paths] == [
        '/v1/responses' + part + '?beta=true' for part in ('', '', '/' + first, '', '/' + second)]
    with (SDK / 'sdk.csv').open() as f:
        available = {(a['method'], a['target'], a['sdk']) for a in csv.DictReader(f)
                     if a['publication_revision'] == '794'}
    for c in calls:
        path = '/v1/responses' + ('/{response_id}' if c['method'] == 'GET' else '') + '?beta=true'
        assert (c['method'], path, 'python-' + c['sdk']) in available
    pending, = [row for row in rows if 'pending' in row]
    assert pending['rid'] == saved['call-id']['id'] == first
    assert pending['pending'] == 'in_progress'
    waiting, tool, prefix, answer_row = [row for row in rows if 'response' in row]
    assert waiting['response']['id'] == tool['response']['id'] == first
    assert waiting['response']['status'] == 'in_progress' and waiting['output'] == []
    assert prefix['response']['id'] == second == saved['answer-id']['id']
    event = r['answer_event']
    assert event['type'] == 'response.created' and event['sequence_number'] == 0
    assert all(event['response'].get(k) == value for k, value in prefix['response'].items())
    assert prefix['response']['status'] == 'queued' and prefix['output'] == []
    assert answer_row['response']['id'] == second
    assert answer_row['response']['previous_response_id'] == answer['body']['previous_response_id'] == first
    usage_rows = []
    for row, original in ((tool, call), (answer_row, answer)):
        response = row['response']
        assert response['status'] == 'completed' and response['metadata'] == original['body']['metadata']
        usage = response['usage']
        assert usage['input_tokens'] > 0 and usage['output_tokens'] > 0
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens']
        usage_rows.append(usage)
    operation, = tool['output']
    assert operation['type'] == 'function_call' and operation['name'] == 'read_release_record'
    assert json.loads(operation['arguments']) == {}
    binding = saved['claim']
    assert binding['call_id'] == operation['call_id'] and binding['response_id'] == first
    assert saved['result']['binding'] == binding
    assert saved['result']['answer'] == dict(key=answer['key'], body=answer['body'])
    value, = answer['body']['input']
    assert value['type'] == 'function_call_output' and value['call_id'] == operation['call_id']
    source, = [row['read'] for row in rows if 'read' in row]
    assert source == saved['result']['source']
    record = 'docs/evidence/serve-combined-delivery-20261217/issued.json'
    assert r['intent']['record'] == record and source['citation'] == f'[{record}:L4-L6]'
    assert r['intent']['sha256'] == source['sha256'] == hashlib.sha256((ISSUE/'issued.json').read_bytes()).hexdigest()
    assert json.loads(value['output']) == dict(publication_revision=pub['publication_revision'])
    message, = answer_row['output']
    assert message['type'] == 'message' and message['role'] == 'assistant'
    assert source['publication_revision'] == 794
    part, = message['content']
    assert part['type'] == 'output_text' and message.get('phase') in (None, 'final_answer')
    for text in (part['text'], value['output']):
        assert json.loads(text, object_pairs_hook=list, parse_float=Decimal) == [('publication_revision', 794)]
    proofs = [row['proof'] for row in rows if 'proof' in row]
    proof = dict(response_id=second, previous_response_id=first, call_id=value['call_id'], **source)
    assert proofs == [proof, proof] and saved['final']['answer'] == proof
    assert saved['answer-tip.next'] == r['answer_tip']
    for line, rid in zip(data['ends'], (first, second)):
        assert f' id={rid} event=end ' in line and ' released=1 ' in line and ' reason=completed ' in line
    stats = r['observations']
    assert [s['label'] for s in stats] == ['start', 'pending', 'call', 'answer', 'end']
    charged = sum(u['total_tokens'] for u in usage_rows)
    first_charge = usage_rows[0]['total_tokens']
    reservation = usage_rows[0]['input_tokens'] + call['body']['max_output_tokens']
    for s, admitted, billed in zip(stats, (0, 1, 1, 2, 2), (0, 0, first_charge, charged, charged)):
        active = s['label'] == 'pending'
        assert s['running'] == s['owned'] == int(active)
        assert s['alpha'] == dict(admitted=admitted, tokens=billed, reserved=reservation if active else 0)
        assert s['beta'] == dict(admitted=0, tokens=0, reserved=0)
        assert s['prompt'] + s['generated'] == billed
    assert stats[-1]['prompt'] == sum(u['input_tokens'] for u in usage_rows)
    assert stats[-1]['generated'] == sum(u['output_tokens'] for u in usage_rows)


def contracts():
    host = json.loads(gzip.decompress((HERE/'contracts.json.gz').read_bytes()))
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
        (('intent', 'answer_format'), 'text'),
        (('intent', 'call', 'body', 'tools', 0, 'output_schema', 'type'), 'string'),
        (('actions', 3, 'rows', 8, 'body', 'text', 'format', 'strict'), False),
        (('actions', 4, 'rows', 3, 'output', 0, 'content', 0, 'text'), '{"publication_revision":794.00000000001}'),
        (('actions', 4, 'rows', 3, 'output', 0, 'content', 0, 'text'), '{"publication_revision":793,"publication_revision":794}'),
        (('actions', 4, 'rows', 3, 'output', 0, 'phase'), 'commentary'),
        (('intent', 'selector'), 'ordinary'), (('program',), 'x'),
        (('actions', 1, 'rows', 1, 'key'), 'wrong'),
        (('actions', 2, 'rows', 0, 'wrong_selector'), False),
        (('actions', 4, 'rows', 0, 'path'), '/v1/responses'),
        (('actions', 4, 'rows', 1, 'rid'), 'resp_other'),
        (('answer_event', 'sequence_number'), 1), (('gateways', 1), data['result']['gateways'][0]),
        (('observations', 2, 'alpha', 'reserved'), 1), (('observations', -1, 'alpha', 'tokens'), 500),
        (('actions', 5, 'rows', -1, 'proof', 'publication_revision'), 793),
        (('unchanged',), False), (('ports_free',), False)]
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
        raise AssertionError(f'accepted corruption at {path}')
    print('PASS typed revision 794, 24 SDK cases, 2 turns, 1 real read,', len(changes), 'rejected mutations')


if __name__ == '__main__':
    main()
