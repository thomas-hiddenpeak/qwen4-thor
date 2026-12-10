"""Check the captured native Responses requests and both sets of terminal resources."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit


def verify(folder, record, archive_key):
    from tools.serve_audit.response_event_matrix import changed_field, frames, verify_stream

    receipt = json.loads((folder / record).read_bytes())
    compressed = (folder / receipt[archive_key]).read_bytes()
    assert hashlib.sha256(compressed).hexdigest() == receipt['wire_sha256']
    raw = json.loads(gzip.decompress(compressed))
    assert raw.keys() == receipt['roles'].keys() == {'primary', 'fallback'}
    request_ids = set()
    response_ids = set()
    for role, data in raw.items():
        observed = receipt['roles'][role]
        for name, digest in observed['files'].items():
            assert hashlib.sha256(data[name].encode('utf-8')).hexdigest() == digest, (role, name)
        request = json.loads(data['create.json'])
        assert request['store'] and request['stream'] and request['background']
        prefix = frames(data['prefix.sse'].encode())
        tail = frames(data['http-1.body'].encode())
        identifier = verify_stream(prefix + tail)
        response_ids.add(identifier)
        assert observed['checkpoint'] == dict(response_id=identifier, sequence_number=2)
        assert len(prefix) == 3 and tail[0]['sequence_number'] == 3
        assert tail[-1]['type'] == 'response.completed' and tail[-1]['sequence_number'] == observed['final_sequence']
        terminal = tail[-1]['response']
        stored = json.loads(data['http-2.body'])
        client = json.loads(data['client.json'])
        assert changed_field(terminal, client['response']) is None
        assert stored['id'] == client['stored']['id'] == identifier
        assert stored['usage'] == terminal['usage'] == observed['usage']
        assert stored['output'] == terminal['output'] == client['stored']['output']
        call, = [item for item in terminal['output'] if item['type'] == 'function_call']
        assert call == observed['tool'] and call['call_id'] and json.loads(call['arguments']) == {}
        assert call['name'] == request['tool_choice']['name'] and call['status'] == 'completed'
        calls = json.loads(data['exchanges.json'])
        assert calls == observed.get('opening_requests', observed['requests'])
        assert [c['status'] for c in calls] == [200, 200, 200]
        assert [c['method'] for c in calls] == ['POST', 'GET', 'GET']
        target = '/v1/responses/' + identifier
        resume = urlsplit(calls[1]['path'])
        assert calls[0]['path'] == '/v1/responses' and calls[2]['path'] == resume.path == target
        assert parse_qs(resume.query) == {'stream': ['true'], 'starting_after': ['2']}
        assert all(c['trace'] for c in calls)
        request_ids.update(c['trace'] for c in calls)
    assert len(request_ids) == receipt.get('opening_http_requests', receipt['http_requests']) == 6
    assert len(response_ids) == receipt['background_creates'] == 2
    return receipt, request_ids, response_ids


def verify_continuations(folder, installed, prior_requests, prior_responses):
    receipt, traces, originals = verify(folder, 'followthrough.json', 'wire')
    raw = json.loads(gzip.decompress((folder / receipt['wire']).read_bytes()))
    assert originals.isdisjoint(prior_responses) and traces.isdisjoint(prior_requests)
    value = {'revision': receipt['revision']}
    assert receipt['revision'] == installed['publication_revision']
    assert receipt['model_starts'] == receipt['continuations'] == receipt['tool_executions'] == 2
    answers = set()
    for role, row in receipt['roles'].items():
        assert row['manifest'] == installed[role]
        assert row['model_starts'] == row['model_generation'] == 1
        assert all(row['cleanup'][k] for k in ('normal_stop', 'ports_free', 'owned_processes_gone'))
        execution = json.loads(raw[role]['tool-execution.json'])
        assert execution['source'] == 'installed service-publication/policy.json'
        assert execution['policy_manifest'] == installed['primary'] and execution['value'] == value
        tool = row['tool']
        assert execution['name'] == tool['name'] == 'read_publication_revision'
        assert execution['call_id'] == tool['call_id']
        post, get = json.loads(raw[role]['followthrough-http.json'])
        req = post['request']
        original = row['checkpoint']['response_id']
        assert req['previous_response_id'] == original and req['store']
        item, = req['input']
        assert item['type'] == 'function_call_output' and item['call_id'] == tool['call_id']
        assert json.loads(item['output']) == value
        fmt = req['text']['format']
        assert fmt['type'] == 'json_schema' and fmt['strict']
        assert fmt['schema'] == {'type': 'object', 'properties': {'revision': {'type': 'integer'}},
                                 'required': ['revision'], 'additionalProperties': False}
        answer, stored = post['response'], get['response']
        assert post['method'] == 'POST' and post['path'] == '/v1/responses'
        assert get['method'] == 'GET' and get['path'] == '/v1/responses/' + answer['id']
        assert answer['status'] == stored['status'] == 'completed'
        assert answer['previous_response_id'] == stored['previous_response_id'] == original
        assert answer['id'] == stored['id'] == row['followthrough']['id']
        assert answer['output'] == stored['output'] and answer['usage'] == stored['usage']
        assert all(x['type'] != 'function_call' for x in answer['output'])
        text, = [part['text'] for out in answer['output'] if out['type'] == 'message'
                 for part in out['content'] if part['type'] == 'output_text']
        assert json.loads(text) == row['followthrough']['answer'] == value
        assert row['followthrough']['actual_tool_runs'] == 1
        assert row['requests'][:3] == row['opening_requests']
        assert row['requests'][3:] == [{k: event[k] for k in ('method','path','status','trace')}
                                      for event in (post, get)]
        assert post['status'] == get['status'] == 200
        assert post['trace'] and get['trace']
        traces.update([post['trace'], get['trace']])
        answers.add(answer['id'])
    assert len(answers) == 2 and answers.isdisjoint(originals | prior_responses)
    assert traces.isdisjoint(prior_requests) and len(traces) == receipt['http_requests'] == 10
    print(f"Verified two tool continuations returning installed revision {receipt['revision']}.")


def verify_pending(folder, issued, packaged):
    entry = issued['post_registration_tool_attempts']
    body = (folder / entry['evidence']).read_bytes()
    assert hashlib.sha256(body).hexdigest() == entry['sha256']
    receipt = json.loads(body)
    assert receipt['revision'] == issued['publication']['publication_revision']
    assert receipt['status'] == entry['status'] == 'ENV_ABORT'
    assert receipt['live_model_starts'] == entry['model_starts'] == 2
    assert receipt['live_http_requests'] == receipt['live_tool_executions'] == receipt['live_final_answers'] == 0
    assert receipt['fallback_started'] is False and receipt['installed_desired'] == 'STOPPED'
    attempts = receipt['gpu_attempts']
    assert [row['attempt'] for row in attempts] == ['01', '02']
    for row in attempts:
        assert row['status'] == 'ENV_ABORT' and row['model_starts'] == 1 and row['http_requests'] == 0
        assert row['completed_queries'] + 1 == row['queries'] and row['timeout_seconds'] >= 5
        assert all(row[k] is True for k in ('monitor_reaped', 'normal_stop', 'owned_processes_gone', 'ports_free', 'lease_released'))
    cases = receipt['cpu_fixture']['cases']
    assert cases.keys() == packaged['roles'].keys() and receipt['cpu_fixture']['gpu_actions'] == 0
    for role, case in cases.items():
        previous = packaged['roles'][role]
        assert case['source_checkpoint'] == previous['checkpoint'] and case['call_id'] == previous['tool']['call_id']
        assert case['requests'] == 1 and case['get_requests'] == case['automatic_retries'] == 0 and case['answer'] is None
        assert hashlib.sha256(case['exchange_raw'].encode()).hexdigest() == case['captured_request_sha256']
        assert hashlib.sha256(case['execution_raw'].encode()).hexdigest() == case['execution_sha256']
        execution = json.loads(case['execution_raw'])
        assert execution['source'] == 'installed service-publication/policy.json'
        assert execution['policy_manifest'] == issued['publication']['primary']
        assert execution['name'] == previous['tool']['name'] == 'read_publication_revision'
        row, = json.loads(case['exchange_raw'])
        assert row['method'] == 'POST' and row['path'] == '/v1/responses' and row['status'] == case['http_status'] == 503
        assert row['response']['error']['code'] == 'service_unavailable'
        req = row['request']
        assert req['previous_response_id'] == previous['checkpoint']['response_id']
        item, = req['input']
        assert item['type'] == 'function_call_output' and item['call_id'] == execution['call_id'] == case['call_id']
        assert json.loads(item['output']) == execution['value'] == {'revision': receipt['revision']}
    print('Verified two GPU environment aborts and two client-only HTTP 503 exchanges.')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run this verifier with Python assertions enabled.')
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=here.parents[2])
    parser.add_argument('--evidence', type=Path, default=here)
    args = parser.parse_args()
    sys.path.insert(0, str(args.root.resolve()))
    before, first, original_ids = verify(args.evidence, 'native.json', 'wire')
    after, second, packaged_ids = verify(args.evidence, 'packaged.json', 'wire')
    pair = json.loads((args.evidence / 'distribution.json').read_bytes())
    assert first.isdisjoint(second) and after['strict_lease'] == 'COMPLETED'
    assert original_ids.isdisjoint(packaged_ids)
    assert before['first_lease']['status'] == 'ENV_ABORT' and before['fallback_retry']['status'] == 'COMPLETED'
    for role, row in pair['roles'].items():
        original, candidate = before['roles'][role], after['roles'][role]
        assert original['manifest'] == row['parent'] and candidate['manifest'] == row['manifest_sha256']
        assert original['binary'] == candidate['binary'] == row['binary']
        assert original['reader'] == candidate['reader'] == pair['files']['stream_client.mjs']
    print('Verified four interrupted background tool streams and twelve native HTTP requests.')
    issue_file = args.evidence / 'issued.json'
    if issue_file.is_file():
        issue = json.loads(issue_file.read_bytes())
        if 'post_registration_tool_attempts' in issue:
            verify_pending(args.evidence, issue, after)
    if (args.evidence / 'followthrough.json').is_file():
        installed = json.loads((args.evidence / 'issued.json').read_bytes())['publication']
        verify_continuations(args.evidence, installed, first | second, original_ids | packaged_ids)
