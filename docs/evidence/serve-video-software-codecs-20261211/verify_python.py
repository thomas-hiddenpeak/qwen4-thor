"""Exercise official Python SDKs against the saved Thor HTTP exchanges."""
import argparse
import base64
from email import policy
from email.parser import BytesParser
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify_device
import verify_managed

VERSIONS = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
PROMPT = ('Inspect the actual video. What is the dominant color at the start '
          'and at the end? Return lowercase English colors in start and end.')


def read_cases():
    cases, hashes = {}, {}
    for name, verifier in [('device', verify_device), ('managed', verify_managed)]:
        binary = (HERE / (name + '.http.json.gz')).read_bytes()
        record = json.loads((HERE / (name + '.json')).read_bytes())
        verifier.verify(record, binary)
        hashes[name] = verify_device.sha(binary)
        for role, rows in json.loads(gzip.decompress(binary)).items():
            for profile, case in (rows.items() if name == 'device' else [('managed', rows)]):
                cases[role + '/' + profile] = case
    return cases, hashes


def media_part(raw, filename):
    return dict(type='input_file', filename=filename,
                file_data=base64.b64encode(raw).decode('ascii'))


class RecordedHttp(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def exchange(self):
        server = self.server
        row = server.case['sdk']['wire'][len(server.seen)]
        name = row['name']
        assert self.path == row['path'] and self.command == ('DELETE' if name == 'delete' else 'POST')
        assert self.headers['Authorization'] == 'Bearer video-replay'
        length = int(self.headers.get('Content-Length', '0'))
        assert 0 <= length <= 1024 ** 2
        body = self.rfile.read(length)
        if name == 'upload':
            ctype = self.headers['Content-Type']
            message = BytesParser(policy=policy.default).parsebytes(
                b'Content-Type: ' + ctype.encode('ascii') + b'\r\n\r\n' + body)
            parts = list(message.iter_parts())
            fields = {p.get_param('name', header='content-disposition'): p for p in parts}
            assert len(parts) == 2 and set(fields) == {'file', 'purpose'}
            assert fields['file'].get_filename() == 'sample.mp4'
            assert fields['file'].get_content_type() == 'video/mp4'
            assert fields['purpose'].get_payload(decode=True) == b'user_data'
            assert fields['file'].get_payload(decode=True) == server.hevc
        elif name == 'delete':
            assert not body
        else:
            data = json.loads(body)
            assert data['model'] == server.model and data['reasoning'] == {'effort': 'none'}
            assert data['text'] == {'format': server.format}
            turn, = data['input']
            part, prompt = turn['content']
            assert turn['role'] == 'user' and prompt == {'type': 'input_text', 'text': PROMPT}
            if name in ('av1-sse', 'truncated'):
                expected = server.av1 if name == 'av1-sse' else server.hevc[:16]
                assert part['type'] == 'input_file'
                assert part['filename'] == ('sample.webm' if name == 'av1-sse' else 'sample.mp4')
                assert base64.b64decode(part['file_data'], validate=True) == expected
            else:
                assert part == {'type': 'input_file', 'file_id': server.case['sdk']['uploaded']}
            if name in ('hevc-json', 'av1-sse'):
                assert data['temperature'] == 0 and data['max_output_tokens'] == 128
            assert data.get('stream', False) is (name == 'av1-sse')
            if name == 'av1-sse':
                assert data['stream_options'] == {'include_obfuscation': False}
        raw = base64.b64decode(server.case['responses'][name], validate=True)
        assert verify_device.sha(raw) == row['sha256']
        server.seen.append(name)
        self.send_response(row['status'])
        self.send_header('Content-Type', 'text/event-stream' if name == 'av1-sse' else 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('x-request-id', row['trace'])
        self.end_headers()
        self.wfile.write(raw)

    do_POST = do_DELETE = exchange


def exercise(client, server, case):
    from openai import BadRequestError

    expected = case['sdk']
    server.case, server.seen = case, []
    original = json.loads(base64.b64decode(case['responses']['hevc-json'], validate=True))
    server.model, server.format = original['model'], original['text']['format']

    def request(part):
        return dict(model=server.model, reasoning={'effort': 'none'}, text={'format': server.format},
                    input=[{'role': 'user', 'content': [part, {'type': 'input_text', 'text': PROMPT}]}])

    uploaded = client.files.create(file=('sample.mp4', server.hevc, 'video/mp4'), purpose='user_data')
    assert uploaded.id == expected['uploaded'] and uploaded.bytes == len(server.hevc)
    assert uploaded.filename == 'sample.mp4' and uploaded.purpose == 'user_data'
    by_id = request({'type': 'input_file', 'file_id': uploaded.id})
    count = client.responses.input_tokens.count(**by_id)
    first = client.responses.create(**by_id, temperature=0, max_output_tokens=128)
    assert first.id == expected['ids'][0] and first.status == 'completed'
    assert count.input_tokens == first.usage.input_tokens == expected['input_count']
    assert json.loads(first.output_text) == {'start': 'red', 'end': 'blue'}
    events, deltas, terminals = [], [], []
    stream = client.responses.create(**request(media_part(server.av1, 'sample.webm')),
                                     temperature=0, max_output_tokens=128, stream=True,
                                     stream_options={'include_obfuscation': False})
    with stream:
        for event in stream:
            events.append({'type': event.type, 'sequence': event.sequence_number})
            if event.type == 'response.output_text.delta':
                deltas.append(event.delta)
            elif event.type == 'response.completed':
                terminals.append(event.response)
    assert events == expected['events'] and events[-1]['type'] == 'response.completed'
    last, = terminals
    assert last.id == expected['ids'][1] and last.status == 'completed'
    assert ''.join(deltas) == last.output_text and json.loads(last.output_text) == {'start': 'blue', 'end': 'red'}
    deleted = client.files.delete(uploaded.id)
    assert deleted.deleted and deleted.id == uploaded.id
    try:
        client.responses.input_tokens.count(**request(media_part(server.hevc[:16], 'sample.mp4')))
    except BadRequestError as error:
        assert error.status_code == 400 and error.code == 'invalid_file_video' and error.param == '/content/0'
    else:
        raise ValueError('Truncated video did not produce the recorded 400')
    assert server.seen == ['upload', 'count', 'hevc-json', 'av1-sse', 'delete', 'truncated']
    return dict(exchanges=len(server.seen), events=len(events), input_tokens=count.input_tokens)


def replay(expected_version):
    from openai import OpenAI

    assert version('openai') == expected_version
    cases, _ = read_cases()
    with HTTPServer(('127.0.0.1', 0), RecordedHttp) as server:
        server.hevc = (HERE / 'inputs/one.mp4').read_bytes()
        server.av1 = (HERE / 'inputs/two.webm').read_bytes()
        for case in cases.values():
            assert [verify_device.sha(clip) for clip in (server.hevc, server.av1)] == case['sdk']['inputs']
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with OpenAI(base_url=f'http://127.0.0.1:{server.server_port}/v1', api_key='video-replay',
                        max_retries=0, timeout=5) as client:
                return {key: exercise(client, server, case) for key, case in cases.items()}
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sdk-plan', type=Path, help='JSON with sdks mapping python-VERSION to interpreters')
    mode.add_argument('--version', choices=VERSIONS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__:
        parser.error('Run with Python assertions enabled.')
    if args.version:
        print(json.dumps(replay(args.version)))
        return
    paths = json.loads(args.sdk_plan.read_bytes())['sdks']
    cases, hashes = read_cases()
    clients = {}
    for sdk in VERSIONS:
        raw = subprocess.check_output([paths['python-' + sdk], '-IB', __file__, '--version', sdk], timeout=90)
        clients[sdk] = json.loads(raw)
    totals = {key: sum(row[key] for rows in clients.values() for row in rows.values())
              for key in ('exchanges', 'events')}
    report = dict(transport='CPU loopback replay of recorded Thor responses', live_model_starts=0,
                  captures_sha256=hashes, recorded_exchanges=sum(len(c['sdk']['wire']) for c in cases.values()),
                  totals=totals, clients=clients)
    if report != json.loads((HERE / 'python-sdk.json').read_bytes()):
        raise ValueError('SDK observations differ from the saved receipt')
    print(f"{totals['exchanges']} exchanges and {totals['events']} SSE events verified.")


if __name__ == '__main__':
    main()
