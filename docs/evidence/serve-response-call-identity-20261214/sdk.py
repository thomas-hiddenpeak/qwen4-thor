"""Read native tool calls through the exact local SDK distributions without network I/O."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ROOT, cases
sys.path.insert(0, str(ROOT))
from tools.serve_responses.stream_client import (
    ResponseStreamCursor, ResponseStreamProtocolError,
    read_response_resource, read_response_terminal)


def fixtures():
    rows = {}
    for name, case in cases().items():
        if 'wire' not in case and name not in (
                'bad-suffix', 'wrong-name', 'async-swap', 'bad-caller', 'lookup', 'bad-lookup',
                'namespace-swap', 'duplicate-call_id', 'custom-changed', 'review-mismatch'):
            continue
        resource = case['resource']
        calls = [item['call_id'] for item in resource['output']
                 if item['type'] in ('function_call', 'custom_tool_call')]
        if 'wire' in case:
            raw = case['wire']
        elif case['events']:
            raw = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                          for e in case['events'])
        else:
            raw = json.dumps(resource)
        rows[name] = dict(id=resource['id'], request=case['request'], wire=raw, start=case['start'],
            stream=bool(case['events']), valid=case['valid'], status=resource['status'],
            calls=calls, last=case['events'][-1]['sequence_number'] if case['events'] else None,
            lookup=json.dumps(resource) if case['lookup'] else None)
    return rows


def python_client(rows, version):
    import openai
    if version.startswith('3.'):
        import httpx2 as httpx
    else:
        import httpx
    assert openai.__version__ == version
    calls = []

    def dispatch(request):
        assert request.url.host == 'q4t.invalid' and request.method == 'GET'
        assert request.url.path == '/v1/responses/' + row['id']
        stream = request.url.params.get('stream') == 'true'
        if row['start'] is not None:
            assert request.url.params['starting_after'] == str(row['start'])
        calls.append(stream)
        mime = 'text/event-stream' if stream else 'application/json'
        raw = row['lookup'] if len(calls) == 2 else row['wire']
        return httpx.Response(200, content=raw.encode(), headers={'content-type': mime})

    results = {}
    with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
        for name, row in rows.items():
            calls.clear()
            body = {'extra_body': row['request']}
            cursor = ResponseStreamCursor(row['id'], row['start'])
            try:
                if row['stream']:
                    opts = {} if row['start'] is None else dict(starting_after=row['start'])
                    with sdk.responses.retrieve(row['id'], stream=True, **opts) as events:
                        result = read_response_terminal(events, request=body, cursor=cursor,
                                                        retrieve_stored=sdk.responses.retrieve)
                else:
                    item = sdk.responses.retrieve(row['id'])
                    result = read_response_resource(item, response_id=row['id'], request=body)
                    assert result is item
                assert row['valid'] and result.status == row['status'] and result.id == row['id'], name
                actual = [it.call_id for it in result.output
                          if it.type in ('function_call', 'custom_tool_call')]
                assert actual == row['calls'], name
                results[name] = True
            except ResponseStreamProtocolError as error:
                assert not row['valid'] and error.response_id == row['id'], (name, error)
                results[name] = False
            if row['stream'] and not row['valid']:
                assert cursor.sequence_number < row['last']
            assert calls == ([True, False] if row['lookup'] else [row['stream']]), (name, calls)
    return results


def run(plan, rows):
    def check(pair):
        sdk, directory = pair
        language, version = sdk.split('-')
        cmd = ([directory, '-IB', __file__, '--python', version] if language == 'python'
               else [plan['node'], HERE / 'sdk.mjs', directory, version])
        result = json.loads(subprocess.check_output(cmd, timeout=60, input=json.dumps(rows).encode()))
        assert result == {k: row['valid'] for k, row in rows.items()}
        return sdk, result
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(check, plan['sdks'].items()))


if __name__ == '__main__':
    if sys.argv[1] == '--python':
        summary = python_client(json.load(sys.stdin), sys.argv[2])
    else:
        summary = run(json.loads(Path(sys.argv[1]).read_bytes()), fixtures())
    print(json.dumps(summary, indent=2))
