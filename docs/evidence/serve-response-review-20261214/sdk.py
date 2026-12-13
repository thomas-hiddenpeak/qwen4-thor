"""Read captured native responses through local SDK transports, offline."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ARCHIVE, NAMES, ROOT, cases

sys.path.insert(0, str(ROOT))
from tools.serve_responses.stream_client import (
    ResponseStreamCursor, ResponseStreamProtocolError,
    read_response_resource, read_response_terminal)


def fixtures():
    rows = cases()
    follow = json.loads((ARCHIVE / 'follow.request.json').read_bytes())['request']
    call = rows['tool']['resource']['output'][0]
    assert call['type'] == 'function_call'
    assert follow['input'][0]['type'] == 'function_call_output'
    assert call['call_id'] == follow['input'][0]['call_id']
    assert rows['tool']['resource']['id'] == follow['previous_response_id']
    result = {}
    for name in (*NAMES, 'dropped', 'filtered-tool', 'missing-score'):
        case = rows[name]
        if name in NAMES:
            wire = (ARCHIVE / (name + '.wire')).read_bytes().decode()
        else:
            wire = ''.join('event: ' + ev['type'] + '\r\ndata: ' + json.dumps(ev) + '\r\n\r\n'
                           for ev in case['events'])
        resource = case['resource']
        result[name] = dict(options=case['request'], wire=wire, events=len(case['events']),
            identifier=resource['id'], valid=case['valid'], status=resource['status'],
            usage=resource.get('q4t_moderation_usage'), output=len(resource['output']))
    result['tool']['call_id'] = call['call_id']
    return result


def python_client(rows, version):
    import openai
    if version.startswith('3.'):
        import httpx2 as httpx
    else:
        import httpx
    assert openai.__version__ == version

    def respond(request):
        assert request.url.host == 'q4t.invalid'
        if name == 'background':
            assert request.method == 'GET' and request.url.path == '/v1/responses/' + identifier
        else:
            assert request.method == 'POST' and request.url.path == '/v1/responses'
            submitted = json.loads(request.content)
            assert all(submitted[k] == v for k, v in options.items())
        count.append(name)
        mime = 'text/event-stream' if stream else 'application/json'
        return httpx.Response(200, content=row['wire'].encode(), headers={'content-type': mime})

    count = []
    verdicts = {}
    with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
        for name, row in rows.items():
            options = row['options']
            identifier = row['identifier']
            cursor = ResponseStreamCursor(identifier)
            stream = bool(row['events'])
            body = dict(model='qwen3.8-flash-next', input='offline', stream=stream, extra_body=options)
            try:
                if name == 'background':
                    response = read_response_terminal([], cursor=cursor, request=body,
                                                       retrieve_stored=sdk.responses.retrieve)
                    assert read_response_resource(response, request=body) is response
                else:
                    original = sdk.responses.create(**body)
                    if stream:
                        response = read_response_terminal(original, request=body, cursor=cursor)
                    else:
                        response = read_response_resource(original, request=body)
                        assert response is original
            except ResponseStreamProtocolError as error:
                assert not row['valid'] and error.response_id == identifier, (name, error)
                verdicts[name] = False
            else:
                assert row['valid'] and response.id == identifier and response.status == row['status'], name
                assert response.q4t_moderation_usage == row['usage'] and len(response.output) == row['output']
                if name == 'tool':
                    assert response.output[0].call_id == row['call_id']
                if name == 'follow':
                    assert response.previous_response_id == rows['tool']['identifier']
                verdicts[name] = True
            assert cursor.sequence_number == (
                row['events'] - (1 if row['valid'] else 2) if stream else None)
    assert count == list(rows)
    return verdicts


def run(plan, rows):
    from concurrent.futures import ThreadPoolExecutor
    def check(pair):
        sdk, directory = pair
        language, version = sdk.split('-')
        cmd = ([directory, '-IB', __file__, '--python', version] if language == 'python'
               else [plan['node'], HERE / 'sdk.mjs', directory, version])
        result = json.loads(subprocess.check_output(cmd, timeout=60, input=json.dumps(rows).encode()))
        assert result == {name: row['valid'] for name, row in rows.items()}
        return sdk, result
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(check, plan['sdks'].items()))


if __name__ == '__main__':
    if sys.argv[1] == '--python':
        summary = python_client(json.load(sys.stdin), sys.argv[2])
    else:
        summary = run(json.loads(Path(sys.argv[1]).read_bytes()), fixtures())
    print(json.dumps(summary, indent=2))
