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


if __name__ == '__main__':
    main()
