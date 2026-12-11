"""Check retained SDK/server JSON documents without a model or a service."""
import base64
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
SENTENCE = '甚至出现交易几乎停滞的情况。'


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(condition, label):
    if not condition:
        raise ValueError(label)


def responses_text(response):
    parts = (part for item in response['output'] if item['type'] == 'message'
             for part in item['content'] if part['type'] == 'output_text')
    return ''.join(part['text'] for part in parts)


def validate_audio(response, expected):
    calls = [item for item in response['output'] if item['type'] == 'mcp_call']
    check(len(calls) == 1, 'one actual audio tool result')
    call = calls[0]
    check(call['status'] == 'completed' and call['name'] == 'read_project_recording', 'tool result')
    content = json.loads(call['output'])['content']
    check(len(content) == 1 and content[0]['type'] == 'audio', 'public media content')
    data = base64.b64decode(content[0]['data'], validate=True)
    check(content[0]['mimeType'] == expected['source_format'], 'public MIME type')
    check(sha(data) == expected['public_source_sha256'] and len(data) == expected['source_bytes'], 'public audio')
    check(SENTENCE in responses_text(response), 'transcribed sentence')
    if expected['source_format'] == 'audio/wav':
        check(data == (PROJECT/'tests/fixtures/asr/asr_zh.wav').read_bytes(), 'project recording')


def bundle(path):
    # Values retain the exact JSON file saved after decoding each HTTP reply.
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def reply(documents, name, digest):
    raw = documents[name].encode()
    check(sha(raw) == digest, name + ' bytes')
    return json.loads(raw)


def main():
    actual = read(HERE/'acceptance.json')['actual']
    initial = bundle(HERE/'audio-replies.json.gz')
    check(set(initial) == set(actual), 'six original JSON replies')
    for name, evidence in actual.items():
        response = reply(initial, name, evidence['response_sha256'])
        if name in ('wav', 'mp3'):
            validate_audio(response, evidence)
            check(response['id'] == evidence['response_id'] and response['usage'] == evidence['usage'], name)
        elif name == 'replay':
            check(response['previous_response_id'] == actual['wav']['response_id'], 'original continuation')
            check(responses_text(response) == evidence['answer'] and response['usage'] == evidence['usage'], name)
        elif name == 'count':
            check(response['input_tokens'] == evidence['observed'], 'input tokens')
        elif name == 'malformed':
            check(response['error']['code'] == evidence['code'] == 'mcp_audio_invalid', name)
        else:
            check(response['choices'][0]['message']['content'].strip() == evidence['answer'] == '42', name)
    print('Verified six recorded replies, two actual encodings and the prior-response link.')
    return actual


def verify_catalog(actual):
    examples = bundle(HERE/'catalog-replies.json.gz')
    summary = read(HERE/'catalog-worker.json')
    original = (HERE/'catalog-harness-error.json').read_bytes()
    first = summary['prior_harness_failure']
    check(sha(original) == first['public_response_sha256'] and first['no_worker_killed'], 'original fixture failure')
    check(json.loads(original)['error']['code'] == 'mcp_fetch_framing_invalid', 'original HTTP diagnosis')
    checked = 0
    expected_errors = {'local_exit': (503, 'mcp_worker_failed', 'tool_choice'),
                       'rpc_error': (502, 'mcp_catalog_unavailable', 'tool_choice.tools[0]'),
                       'healthy_missing': (400, 'invalid_mcp_binding', 'tool_choice')}
    check(set(examples) == set(summary['roles']) == {'primary', 'fallback'}, 'both programs')
    for role, record in summary['roles'].items():
        group = examples[role]
        rows = record['responses']
        required = {'local_exit', 'rpc_error', 'healthy_missing', 'wav', 'replay', 'independent-chat'} if role == 'primary' else {
            'local_exit', 'mp3', 'independent-chat'}
        check(set(rows) == set(group) == required, role + ' request set')
        for name, detail in rows.items():
            value = reply(group, name, detail['sha256'])
            if name in expected_errors:
                status, code, param = expected_errors[name]
                check((detail['http'], detail['code'], detail['param']) == (status, code, param), 'SDK status')
                check((value['error']['code'], value['error']['param']) == (code, param), 'public error')
            else:
                check(detail['http'] == 200, 'business status')
                if name in ('wav', 'mp3'):
                    validate_audio(value, actual[name])
                elif name == 'replay':
                    prior = json.loads(group['wav'])
                    check(value['previous_response_id'] == prior['id'] and SENTENCE in responses_text(value), 'live replay')
                else:
                    check(value['choices'][0]['message']['content'].strip() == '42', 'healthy Chat')
            checked += 1
        check(record['model_same_pid'] and record['ports_closed'], role + ' cleanup')
    check(checked == 9, 'nine business requests')
    print('Verified nine more SDK and server replies across the two source-qualified programs.')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', action='store_true', help='also check the subsequent catalog and worker run')
    args = parser.parse_args()
    measured = main()
    if args.catalog:
        verify_catalog(measured)
