"""Exercise the checkout's two-turn query against extracted standalone readers."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


def exercise(work, case):
    record = RecordedResponses()
    sends = []
    root = work / 'operation'
    first = record.answer['output'][0]
    final = dict(deepcopy(first), id='msg_final', phase='final_answer')
    if case in ('commentary', 'change', 'update'):
        first['phase'] = 'commentary'
    if case == 'update':
        first['content'][0]['text'] = '791'
    if case in ('child', 'two', 'explicit'):
        first['phase'] = 'final_answer'
    if case == 'null':
        first['phase'] = None
    if case in ('update', 'child', 'two', 'change'):
        record.cut = 2 if case == 'child' else 5

    def handle(request):
        sends.append(request.method)
        assert not request.url.query
        if request.method == 'GET':
            rid = record.answer['id']
            assert request.url.path == '/v1/responses/' + rid
            return httpx.Response(200, json=record.retrieve(rid))
        assert request.method == 'POST' and request.url.path == '/v1/responses'
        body = json.loads(request.content)
        assert not body.get('q4t_replay_only')
        data = record.create(extra_body=body, stream=body['stream'],
                             extra_headers={'Idempotency-Key': request.headers['Idempotency-Key']})
        if not body['stream']:
            return httpx.Response(200, json=data)
        with data as stream:
            wire = ''.join(f"event: {e['type']}\r\ndata: {json.dumps(e)}\r\n\r\n" for e in stream)
        return httpx.Response(200, content=wire.encode(), headers={'Content-Type': 'text/event-stream'})

    def job():
        return lookup.ResponsesReleaseLookup(root, api, **record.options)

    with httpx.Client(transport=httpx.MockTransport(handle), trust_env=False) as http, \
            patch.object(lookup, '_read_revision', wraps=lookup._read_revision) as read:
        api = openai.OpenAI(api_key=record.api_key, base_url=record.base_url,
                            http_client=http, max_retries=2)
        try:
            if record.cut:
                try:
                    job().start(capabilities=record.caps)
                except lookup.responses.ResponseStreamProtocolError:
                    assert (root / 'answer-id').is_file() and not (root / 'final').exists()
                else:
                    raise AssertionError('premature proof')
                if case == 'child':
                    first['agent'] = dict(agent_name='worker')
                if case == 'change':
                    first['phase'] = 'final_answer'
                if case in ('update', 'two'):
                    record.answer['output'].append(final)
                result = job().resume(capabilities=record.caps)
            else:
                result = job().start(capabilities=record.caps)
        except lookup.responses.ResponseStreamProtocolError as error:
            assert case == 'change' and 'phase' in str(error)
            outcome = 'conflict'
        except ValueError as error:
            if case == 'mismatch':
                assert 'same source checkout' in str(error) and not root.exists()
                outcome = 'unmatched'
            else:
                assert 'pinned publication' in str(error)
                outcome = 'rejected'
        else:
            assert result['response_id'] == record.answer['id']
            assert result['previous_response_id'] == record.call['id']
            assert job().resume(capabilities=None) == result
            outcome = result['publication_revision']
        return [outcome, (root / 'final').is_file(), read.call_count, sends]


def main(directory):
    results = {}
    for version in ('old', 'new'):
        name = 'tools/serve_responses/stream_client.py'
        path = directory / version / name
        proof = HERE if version == 'new' else HERE.parent / 'serve-original-result-recovery-20261219'
        assert sha256(path.read_bytes()).hexdigest() == json.loads((proof / 'readback.json').read_bytes())['files'][name]
        spec = importlib.util.spec_from_file_location('reader', path)
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        cases = ('mismatch',) if version == 'old' else (
            'omitted', 'null', 'explicit', 'commentary', 'change', 'update', 'child', 'two')
        with patch.object(lookup, 'responses', reader):
            for case in cases:
                with tempfile.TemporaryDirectory(dir=directory) as tmp:
                    results[case] = exercise(Path(tmp), case)
    return {'python-' + openai.__version__: results}


if __name__ == '__main__':
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        print(json.dumps(main(Path(sys.argv[1]))))
