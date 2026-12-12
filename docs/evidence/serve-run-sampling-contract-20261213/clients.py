"""Replay captured native Run replies through the stock Python and Node clients."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
from threading import Thread
import warnings

import openai


HERE = Path(__file__).resolve().parent


def exchanges(directory):
    thread = next(json.loads(line)['reply']
                  for line in (directory / 'thread-bodies.jsonl').read_text().splitlines()
                  if json.loads(line)['raw'] == '{}')
    cases = [dict(operation='thread', path='/v1/threads', request={}, status=200, reply=thread)]
    for line in (directory / 'run-sampling.jsonl').read_text().splitlines():
        row = json.loads(line)
        if row['case'] in {'default', 'inherit_null', 'override_temperature',
                           'override_top_p', 'top_p_above'}:
            cases.append(dict(operation=row['entry'], path=row['path'],
                              request=row['request'], status=row['status'],
                              reply=row['result']))
    tool = json.loads((directory / 'tool-sampling.jsonl').read_text())
    run = tool['action']
    path = '/v1/threads/' + run['thread_id'] + '/runs/' + run['id']
    call = run['required_action']['submit_tool_outputs']['tool_calls'][0]
    cases.extend([
        dict(operation='submit', path=path + '/submit_tool_outputs',
             request={'tool_outputs': [{'tool_call_id': call['id'], 'output': '772'}]},
             status=200, reply=tool['submitted']),
        dict(operation='retrieve', path=path, request=None, status=200,
             reply=tool['read']),
    ])
    return cases


def python_requests(client, cases):
    runs = client.beta.threads.runs
    for case in cases:
        parts = case['path'].split('/')
        body = case['request']
        try:
            match case['operation']:
                case 'thread':
                    run = client.beta.threads.create()
                case 'existing':
                    run = runs.create(parts[3], **body)
                case 'combined':
                    run = client.beta.threads.create_and_run(**body)
                case 'submit':
                    run = runs.submit_tool_outputs(parts[5], thread_id=parts[3], **body)
                case 'retrieve':
                    run = runs.retrieve(parts[5], thread_id=parts[3])
        except openai.BadRequestError as exc:
            assert case['status'] == exc.status_code == 400
            assert exc.param == case['reply']['error']['param']
            continue
        assert case['status'] == 200
        keys = ('id', 'object', 'metadata', 'tool_resources') if case['operation'] == 'thread' else (
            'id', 'thread_id', 'assistant_id', 'status', 'temperature', 'top_p')
        for key in keys:
            value = getattr(run, key)
            if hasattr(value, 'model_dump'):
                value = value.model_dump(exclude_unset=True)
            assert value == case['reply'][key]


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('node', type=Path)
    args.add_argument('node_package', type=Path)
    args.add_argument('--fixtures', type=Path, default=HERE)
    cfg = args.parse_args()
    cases = exchanges(cfg.fixtures)
    expected = iter([])
    served = []

    class Replay(BaseHTTPRequestHandler):
        def serve(self):
            case = next(expected)
            method = 'GET' if case['operation'] == 'retrieve' else 'POST'
            size = int(self.headers.get('Content-Length', '0'))
            payload = json.loads(self.rfile.read(size)) if size else None
            assert (self.command, self.path, payload) == (method, case['path'], case['request'])
            assert self.headers.get('OpenAI-Beta') == 'assistants=v2'
            served.append(case['operation'])
            data = json.dumps(case['reply']).encode()
            self.send_response(case['status'])
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = serve

        def log_message(self, *args):
            pass

    with HTTPServer(('127.0.0.1', 0), Replay) as http:
        url = f'http://127.0.0.1:{http.server_port}/v1'
        thread = Thread(target=http.serve_forever)
        thread.start()
        try:
            expected = iter(cases)
            with warnings.catch_warnings(), openai.OpenAI(
                    api_key='fixture', base_url=url, timeout=5, max_retries=0,
                    _strict_response_validation=True) as client:
                warnings.simplefilter('ignore', DeprecationWarning)
                python_requests(client, cases)
            assert served == [case['operation'] for case in cases]
            served.clear()
            expected = iter(cases)
            subprocess.run([cfg.node, HERE / 'client.mjs', cfg.node_package, url],
                           input=json.dumps(cases), text=True, check=True, timeout=30)
            assert served == [case['operation'] for case in cases]
        finally:
            http.shutdown()
            thread.join()
    print(json.dumps({'python': openai.__version__,
                      'node': json.loads((cfg.node_package/'package.json').read_text())['version'],
                      'requests_per_sdk': len(cases),
                      'rejected_per_sdk': sum(case['status'] == 400 for case in cases),
                      'operations': served}))


if __name__ == '__main__':
    main()
