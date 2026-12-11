"""Validate retained native HTTP replies with source or packaged schemas and readers."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]
MEDIA = ROOT / 'docs/evidence/serve-mcp-audio-results-20261211'
BUDGET = ROOT / ('docs/evidence/serve-thinking-budget-http-20261103/'
                 'execution-boundary/business/candidate-mtp')
SPEECH = ROOT / 'docs/evidence/serve-chat-audio-http-20261118'
CHAT = '/v1/chat/completions'
RESPONSES = '/v1/responses'
NODE = """
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const reader = await import(pathToFileURL(process.argv[1]));
const records = JSON.parse(readFileSync(0, 'utf8'));
const counts = records.map(([kind, raw]) =>
  (kind === 'sse' ? reader.parseSseWire : reader.parseJsonWire)(Buffer.from(raw)).result.usage);
console.log(JSON.stringify(counts));
"""


def load(path):
    return json.loads(path.read_bytes())


def unpack(name):
    return json.loads(gzip.decompress((MEDIA / name).read_bytes()))


def observations():
    initial = load(MEDIA / 'acceptance.json')['actual']
    for name, raw in unpack('audio-replies.json.gz').items():
        path = {'independent_chat': CHAT, 'count': RESPONSES + '/input_tokens'}.get(name, RESPONSES)
        item = initial[name]
        yield 'original/' + name, 'post', path, item['http'], raw, item['response_sha256']

    catalog = load(MEDIA / 'catalog-worker.json')
    for role, group in unpack('catalog-replies.json.gz').items():
        for name, raw in group.items():
            item = catalog['roles'][role]['responses'][name]
            path = CHAT if name == 'independent-chat' else RESPONSES
            yield f'catalog/{role}/{name}', 'post', path, item['http'], raw, item['sha256']
    attempt = catalog['prior_harness_failure']
    yield ('initial harness failure', 'post', RESPONSES, attempt['received']['http'],
           (MEDIA / 'catalog-harness-error.json').read_text(), attempt['public_response_sha256'])

    managed = load(MEDIA / 'managed.json')['cases']
    bodies = unpack('managed.http.json.gz')
    for role, case in managed.items():
        for item in case['exchanges']:
            name, path = item['label'], item['path']
            yield (f'managed/{role}/{name}', 'get' if path == '/v1/models' else 'post',
                   path, item['status'], bodies[role][name], item['sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', type=Path, help='installed engine package containing declarations and clients')
    engine = parser.parse_args().engine
    if engine:
        docs = engine / 'declarations/schemas'
        transport, spec = load(docs / 'response.json'), load(docs / 'openapi.json')
        readers = engine / 'clients/tools/examples'
    else:
        docs = ROOT / 'docs'
        transport, spec = load(docs / 'serve-transport-v1.schema.json'), load(docs / 'serve-openapi-bundle-v1.json')
        readers = ROOT / 'tools/examples'
    sys.path.insert(0, str(readers))
    import chat_client

    assert Path(chat_client.__file__).resolve() == (readers / 'chat_client.py').resolve()
    bundled = Draft202012Validator(spec)
    standalone = Draft202012Validator(transport)
    samples, counts, rows = [], [], {}

    def verify(name, method, path, status, raw, expected_sha=None):
        digest = hashlib.sha256(raw.encode()).hexdigest()
        assert not expected_sha or digest == expected_sha, name
        responses = spec['paths'][path][method]['responses']
        entry = responses[str(status)] if str(status) in responses else responses['default']
        sse = raw.startswith(('data:', ':'))
        media = 'text/event-stream' if sse else 'application/json'
        validator = bundled.evolve(schema=entry['content'][media]['schema'])
        if sse:
            events = [line[6:] for line in raw.splitlines() if line.startswith('data: ')]
            assert events.pop() == '[DONE]', name
            values = [json.loads(event) for event in events]
        else:
            values = [json.loads(raw)]
        for value in values:
            validator.validate(value)
        if path == CHAT and status == 200:
            shape = 'chunk' if sse else 'completion'
            check = standalone.evolve(schema=transport['$defs'][shape])
            for value in values:
                check.validate(value)
            usage, = [v['usage'] for v in values if v.get('usage') is not None]
            parse = chat_client.read_sse if sse else chat_client.read_json
            assert parse(io.BytesIO(raw.encode())).usage == usage, name
            samples.append(('sse' if sse else 'json', raw))
            counts.append(usage)
        rows[name] = dict(method=method, path=path, status=status, media=media, sha256=digest)

    for item in observations():
        verify(*item)
    assert len(rows) == 22
    for name in ('zero', 'sixteen', 'one-hidden', 'natural', 'unbudgeted', 'null-budget'):
        verify('budget/' + name, 'post', CHAT, 200, (BUDGET / (name + '-wire.bin')).read_bytes().decode())
    for name in ('python-zh', 'silence'):
        verify('speech/' + name, 'post', CHAT, 200, (SPEECH / (name + '.wire')).read_bytes().decode())
    node = subprocess.run(['node', '--input-type=module', '-e', NODE, str(readers / 'js/chat_client.mjs')],
                          input=json.dumps(samples), text=True, capture_output=True, check=True)
    assert json.loads(node.stdout) == counts
    print(json.dumps(dict(http_records=rows, chat_replies_per_reader=len(counts),
                          sse_replies=sum(kind == 'sse' for kind, _ in samples)), indent=2))


if __name__ == '__main__':
    main()
