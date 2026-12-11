"""Reproduce the SDK matrix using six decoded HTTP replies from Thor."""
import argparse
import base64
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
MODEL = 'qwen3.8-flash-next'
ORDER = ('wav', 'mp3', 'replay', 'count', 'malformed', 'independent_chat')
VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReplayHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.headers.get('Authorization') == 'Bearer replay-fixture'
        size = int(self.headers['Content-Length'])
        assert 0 < size <= 8192
        request = json.loads(self.rfile.read(size))
        name = request.get('input')
        if self.path == '/v1/chat/completions':
            assert request['messages'] == [{'role': 'user', 'content': 'independent'}]
            name = 'independent_chat'
        elif self.path == '/v1/responses/input_tokens':
            assert name == 'count'
        else:
            assert self.path == '/v1/responses' and name in ('wav', 'mp3', 'replay', 'malformed')
            if name == 'replay':
                assert request['previous_response_id'] == self.server.expected['wav']['response_id']
        row = self.server.expected[name]
        data = self.server.examples[name].encode()
        assert sha(data) == row['response_sha256']
        self.server.requests.append((name, row['http']))
        self.send_response(row['http'])
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run_python(base, version):
    from openai import APIStatusError, OpenAI

    assert importlib.metadata.version('openai') == version
    rows = {}
    with OpenAI(base_url=base, api_key='replay-fixture', max_retries=0, timeout=8) as client:
        for name in ('wav', 'mp3'):
            response = client.responses.create(model=MODEL, input=name)
            call, = [item for item in response.output if item.type == 'mcp_call']
            part, = json.loads(call.output)['content']
            assert call.status == 'completed' and part['type'] == 'audio'
            audio = base64.b64decode(part['data'], validate=True)
            rows[name] = dict(response_id=response.id, call_id=call.id, source_format=part['mimeType'],
                              source_bytes=len(audio), public_source_sha256=sha(audio),
                              answer=response.output_text, usage=response.usage.total_tokens)
        replay = client.responses.create(model=MODEL, previous_response_id=rows['wav']['response_id'],
                                         input='replay')
        rows['replay'] = dict(previous_response_id=replay.previous_response_id, answer=replay.output_text)
        rows['count'] = client.responses.input_tokens.count(model=MODEL, input='count').input_tokens
        try:
            client.responses.create(model=MODEL, input='malformed')
        except APIStatusError as error:
            rows['malformed'] = dict(status=error.status_code, code=error.code, exception=type(error).__name__)
        else:
            raise ValueError('Expected the recorded HTTP error')
        chat = client.chat.completions.create(model=MODEL, messages=[{'role': 'user', 'content': 'independent'}])
        rows['independent_chat'] = chat.choices[0].message.content
    print(json.dumps(rows, ensure_ascii=False))


def verify_observations(rows, actual):
    for name in ('wav', 'mp3'):
        fields = ('response_id', 'call_id', 'source_format', 'source_bytes', 'public_source_sha256', 'answer')
        expected = {k: actual[name][k] for k in fields}
        expected['usage'] = actual[name]['usage']['total_tokens']
        assert rows[name] == expected, name
    assert rows['replay'] == {k: actual['replay'][k] for k in ('previous_response_id', 'answer')}
    assert rows['count'] == actual['count']['observed']
    assert rows['independent_chat'] == actual['independent_chat']['answer']
    assert rows['malformed'] == dict(status=502, code='mcp_audio_invalid', exception='InternalServerError')
    return dict(paths=6, media_bytes=[rows[n]['source_bytes'] for n in ('wav', 'mp3')],
                previous_response_id=rows['replay']['previous_response_id'],
                audio_hashes=[rows[n]['public_source_sha256'] for n in ('wav', 'mp3')],
                input_token_count=rows['count'], error=rows['malformed'], independent_chat=rows['independent_chat'])


def verify_sdks(plan):
    assert set(plan['sdks']) == VERSIONS
    expected = json.loads((HERE/'acceptance.json').read_bytes())['actual']
    archive = HERE/'audio-replies.json.gz'
    results = {}
    with ThreadingHTTPServer(('127.0.0.1', 0), ReplayHandler) as server:
        with gzip.open(archive, 'rt', encoding='utf-8') as stream:
            server.examples = json.load(stream)
        server.expected = expected
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}/v1'
        try:
            for name, path in plan['sdks'].items():
                language, version = name.split('-')
                server.requests = []
                if language == 'python':
                    cmd = [path, '-IB', Path(__file__).resolve(), '--python-client', base, version]
                else:
                    cmd = [plan['node'], HERE/'audio_sdk.mjs', base, version, path, PROJECT/'tools/serve_protocol/sdk.mjs']
                observations = json.loads(subprocess.check_output(cmd, cwd=PROJECT, timeout=35))
                assert server.requests == [(key, expected[key]['http']) for key in ORDER], name
                results[name] = verify_observations(observations, expected)
        finally:
            server.shutdown()
            thread.join(3)
    recorded = json.loads((HERE/'sdk-audio.json').read_bytes())
    assert recorded['source_sha256'] == sha(archive.read_bytes())
    assert recorded['requests'] == len(ORDER) * len(results) == 36
    assert recorded['live_model_starts'] == 0 and recorded['clients'] == results
    print('Verified 36 HTTP exchanges across four Python and two Node SDK versions.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with Python assertions enabled')
    if len(sys.argv) == 4 and sys.argv[1] == '--python-client':
        run_python(*sys.argv[2:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--sdk-plan', type=Path, required=True,
                            help='JSON with a node executable and sdks keyed by language-version')
        verify_sdks(json.loads(parser.parse_args().sdk_plan.read_bytes()))
