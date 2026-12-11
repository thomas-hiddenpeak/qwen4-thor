"""Verify the original HTTP exchange, bounded device lease and Chat compatibility regression."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit.speech_pressure_matrix import require

REGRESSIONS = {
    'chat_mixed_refusal_history_preserves_order_and_part_offsets',
    'chat_audio_mixed_history_speaks_each_utterance_once',
    'chat_storage_mixed_refusals_project_without_rewriting_history',
}


def read(name):
    return json.loads((HERE / name).read_bytes())


def verify_wire(rows, report):
    require(len(rows) == 8 and [r['status'] for r in rows] == report['statuses'] ==
            [200, 200, 200, 200, 200, 404, 400, 400], 'Incomplete native SDK exchange')
    require([r['method'] for r in rows] == ['POST'] * 3 + ['GET'] * 3 + ['POST'] * 2
            and [r['principal'] for r in rows] == ['alpha'] * 5 + ['beta', 'alpha', 'alpha'],
            'Wrong routes or test clients')
    for i, row in enumerate(rows):
        require(row['media'].split(';')[0] == ('text/event-stream' if i == 2 else 'application/json'),
                'Incorrect native media type')
    api = '/v1/chat/completions'
    require(all(r['path'] == api for r in [*rows[:3], *rows[6:]]), 'Unexpected Chat operation')
    source = rows[0]['request']['messages'][1]
    parts = source['content']
    require(source['role'] == 'assistant' and [p['type'] for p in parts] ==
            ['text', 'refusal', 'text', 'refusal'], 'Expected alternating assistant parts')
    selected = json.loads(rows[0]['body'])['choices'][0]
    tool, = selected['message']['tool_calls']
    require(selected['finish_reason'] == 'tool_calls' and tool['id'] == report['call_id'] and
            tool['function']['name'] == 'read_release' and json.loads(tool['function']['arguments']) == {},
            'Native tool request differs')
    answer = {'revision': report['revision']}
    for row in rows[1:3]:
        history = row['request']['messages']
        require(history[:3] == rows[0]['request']['messages'] and history[3]['tool_calls'] == [tool] and
                history[4]['role'] == 'tool' and history[4]['tool_call_id'] == tool['id'] and
                json.loads(history[4]['content']) == answer, 'Tool result or mixed history differs')
    resource = json.loads(rows[1]['body'])
    response = resource['choices'][0]
    require(rows[1]['request']['store'] is True and resource['id'] == report['stored_id'] and
            response['finish_reason'] == 'stop' and json.loads(response['message']['content']) ==
            report['json_answer'] == answer, 'Native JSON answer differs')
    lines = [line[6:] for line in rows[2]['body'].splitlines() if line.startswith('data: ')]
    require(lines and lines[-1] == '[DONE]' and '[DONE]' not in lines[:-1], 'Incomplete SSE')
    chunks = [json.loads(s) for s in lines[:-1]]
    choices = [c for frame in chunks for c in frame['choices']]
    require(json.loads(''.join(c['delta'].get('content') or '' for c in choices)) ==
            report['sse_answer'] == answer and [c['finish_reason'] for c in choices if c['finish_reason']]
            == ['stop'] and chunks[-1]['usage']['completion_tokens'] > 0, 'Native SSE answer differs')
    stored = api + '/' + resource['id'] + '/messages'
    require(all(urlsplit(r['path']).path == stored for r in rows[3:6]), 'Stored history target differs')
    first, next_page = [json.loads(r['body']) for r in rows[3:5]]
    item = first['data'][1]
    require(first['has_more'] and first['last_id'] == item['id'] and
            parse_qs(urlsplit(rows[3]['path']).query) == {'limit': ['2']} and
            parse_qs(urlsplit(rows[4]['path']).query) == {'after': [item['id']], 'limit': ['10']} and
            not next_page['has_more'] and report['reads'] == [len(first['data']), len(next_page['data'])],
            'Stored message cursor differs')
    require(item['role'] == 'assistant' and item['original_content_parts'] == parts and
            item['content_parts'] == [p for p in parts if p['type'] == 'text'] and
            item['content'] == ''.join(p['text'] for p in item['content_parts']) and
            item['refusal'] == ''.join(p['refusal'] for p in parts if p['type'] == 'refusal'),
            'Stored message lost content, refusal or input order')
    require(any(r['role'] == 'tool' and r['tool_call_id'] == tool['id'] and json.loads(r['content']) == answer
                for r in next_page['data']), 'Persisted result not linked to tool')
    require(json.loads(rows[5]['body'])['error']['code'] == 'object_not_found' and
            [json.loads(r['body'])['error']['param'] for r in rows[6:]] ==
            ['messages[0].content[1]', 'messages[0].content[1].refusal'], 'Error contract differs')
    return len(chunks)


def verify_schemas(rows):
    from jsonschema import Draft202012Validator
    from tools.serve_protocol.cases import cases
    selected = [c for c in cases() if c['id'].startswith('message-refusal-')]
    require(len(selected) == 10, 'Missing published message examples')
    checks = 0
    for name in ('serve-chat-request-v1', 'serve-message-profile-v3', 'serve-vision-request-v1'):
        schema = json.loads((ROOT / 'docs' / (name + '.schema.json')).read_bytes())
        validator = Draft202012Validator(schema)
        for case in selected:
            body = json.loads(case['fixture']['raw'])
            if name == 'serve-message-profile-v3':
                body = {'messages': body['messages']}
            require(validator.is_valid(body) == case['shape_expected'], name + '/' + case['id'])
            checks += 1
    from tools.serve_chat_storage.python_client import stored_messages_validator
    validator = stored_messages_validator()
    for row in rows[3:5]:
        validator.validate(json.loads(row['body']))
    return checks + 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schemas', action='store_true', help='Also run the development JSON Schema validator')
    args = parser.parse_args()
    cpu = read('cpu.json')
    for name, code, mark in [('baseline', 1, 'FAIL'), ('candidate', 0, 'PASS')]:
        entry = cpu[name]
        required = set(entry['required'])
        observed = {line.split(' ', 1)[1] for line in entry['output'].splitlines() if line.startswith(f'[{mark}] ')}
        require(entry['returncode'] == code and observed == required and REGRESSIONS <= required and
                len(required) == (3 if code else 12) and '0 skipped' in entry['output'], 'Wrong native CPU outcome')
    device, lease = read('device.json'), read('gpu-lease.json')
    build, setup = read('build.json'), read('setup.json')
    require(build['engine_sha256'] == device['engine_sha256'] and
            build['host_tests_sha256'] == cpu['candidate']['binary_sha256'] and
            build['baseline_tests_sha256'] == cpu['baseline']['binary_sha256'] and
            build['embedded_renderer'] == build['changed_runtime_source']['src/server/chat_template.cpp'],
            'CPU and device observations identify different builds')
    for path, digest in build['changed_runtime_source'].items():
        require(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, 'Source changed: ' + path)
    require(setup['original_lease']['status'] == 'COMMAND_FAILED' and
            setup['original_lease']['child_returncode'] != 0 and not setup['ready'] and
            setup['business_requests'] == 0 and 'requires an absolute directory' in setup['engine_output'],
            'Missing original setup failure')
    registration = HERE.parent / 'serve-video-software-codecs-20261211'
    issued = json.loads((registration / 'issued.json').read_bytes())['publication']
    packages = json.loads((registration / 'packages.json').read_bytes())['programs']
    require(device['registered_revision'] == issued['publication_revision'] == 762 and
            device['business']['revision'] == 762 and device['manifest_sha256'] == issued['primary'] and
            device['ingress_sha256'] == packages['primary']['witnesses']['light']['ingress_sha256'] and
            device['engine_sha256'] != issued['engine'] and device['registered_intent'] == 'STOPPED' and
            device['ports_released'] and device['starts'] == 1 and len(device['protected']) == 8 and
            device['business']['sdk'] == 'node-7.47.0', 'Wrong candidate/registered lifecycle')
    require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and
            lease['compute_backend'] == 'nvml' and lease['nvml_session']['worker_reaped'] and
            lease['nvml_session']['completed_queries'] > 0 and lease['nvml_session']['status'] == 'OK',
            'Strict GPU lease incomplete')
    raw = (HERE / 'http.json.gz').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == device['http_sha256'], 'Raw HTTP archive differs')
    rows = json.loads(gzip.decompress(raw))
    chunks = verify_wire(rows, device['business'])
    print(json.dumps(dict(native_regressions=3, native_passes=12, official_sdk_requests=len(rows),
                          revision=device['registered_revision'], sse_chunks=chunks,
                          schema_checks=verify_schemas(rows) if args.schemas else None)))


if __name__ == '__main__':
    main()
