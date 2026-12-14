"""Reproduce five planned requests and a recorded two-tool round trip offline."""
from base64 import b64decode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples.chat_client import append_tool_results, prepare_tool_calls, read_sse_chunks
from tools.examples.legacy_tools import migrate_legacy_functions


def load(filename):
    return json.loads(gzip.decompress((HERE.parent/filename).read_bytes()))


def plans():
    rows = load('serve-chat-tool-presence-20261214/observed.json.gz')
    legacy = rows['legacy/modern.strict']['request']
    expected = {}
    for name, fields in [
        ('serial', {}), ('auto', dict(parallel_tool_calls=True)),
        ('named', dict(parallel_tool_calls=True, function_call=dict(name='read_project_record'))),
        ('none', dict(parallel_tool_calls=True, function_call='none')),
        ('stream', dict(parallel_tool_calls=True, stream=True, stream_options=dict(include_usage=True))),
    ]:
        body = migrate_legacy_functions(dict(legacy, **fields))
        actual = rows['migrate/'+name]
        assert body == actual['request'] and actual['schema'] and actual['bundle']
        assert 'error' not in actual['native'] and not actual['native']['legacy']
        assert actual['native']['parallel'] is (name != 'serial')
        expected[name] = body
    return expected


def capture():
    rows = load('serve-legacy-strict-20261214/http.json.gz')['exchanges'][-2:]
    assert [r['name'] for r in rows] == ['migrate', 'both']
    for row in rows:
        assert sha256(b64decode(row['response'])).hexdigest() == row['wire_sha256']
        assert sha256(b64decode(row['request'])).hexdigest() == row['request_sha256']
    return rows


def requests(rows):
    batch, final = [json.loads(b64decode(row['request'])) for row in rows]
    policy = batch['tool_choice']
    assert policy['allowed_tools'] == dict(mode='required', tools=[
        dict(type='function', function=dict(name='read_project_record'))])
    # This restriction was a separate operator choice, with no legacy spelling.
    # Apply it to the migrated request before the only SDK submission.
    legacy = {k: v for k, v in batch.items() if k not in ('tools', 'tool_choice')}
    legacy['functions'] = [t['function'] for t in batch['tools']]
    modern = migrate_legacy_functions(legacy)
    modern['tool_choice'] = policy
    assert modern == batch
    stream = b64decode(rows[0]['response'])
    reply = read_sse_chunks([stream])
    calls = prepare_tool_calls(reply, {'read_project_record':lambda args: None})
    assert len(calls) == len({c.call_id for c in calls}) == 2
    results = {m['tool_call_id']:m['content'] for m in final['messages'] if m['role'] == 'tool'}
    history = append_tool_results(modern['messages'], reply, results)
    assert history == final['messages'][:-1]
    return modern, dict(final, messages=history + [final['messages'][-1]]), calls


def run(version):
    if version.startswith("3."):
        import httpx2 as httpx
    else:
        import httpx
    import openai
    assert openai.__version__ == version
    rows = capture()
    batch, final, calls = requests(rows)
    sent = []

    def respond(request):
        assert request.method == 'POST' and request.url.path == '/v1/chat/completions'
        row = rows[len(sent)]
        assert json.loads(request.content) == json.loads(b64decode(row['request']))
        sent.append(row['request_sha256'])
        return httpx.Response(200, headers={'content-type':row['media']}, content=b64decode(row['response']))

    def send(sdk, body):
        supplied = dict(body)
        thinking = supplied.pop('enable_thinking')
        return sdk.chat.completions.create(**supplied, extra_body={'enable_thinking':thinking})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http, openai.OpenAI(
            base_url='https://offline.invalid/v1', api_key='fixture', max_retries=0,
            http_client=http, _strict_response_validation=True) as sdk:
        chunks = list(send(sdk,batch))
        assert chunks[-1].usage.completion_tokens > 0
        assert [c.finish_reason for row in chunks for c in row.choices if c.finish_reason] == ['tool_calls']
        deltas = [d for row in chunks for c in row.choices for d in (c.delta.tool_calls or [])]
        assert {d.index for d in deltas} == {0,1}
        for i, call in enumerate(calls):
            pieces = [d for d in deltas if d.index == i]
            assert [p.id for p in pieces if p.id] == [call.call_id]
            assert ''.join(p.function.name or '' for p in pieces if p.function) == call.name
            assert json.loads(''.join(p.function.arguments or '' for p in pieces if p.function)) == call.arguments
        answer, = send(sdk, final).choices
        assert answer.finish_reason == 'stop'
    assert len(sent) == 2
    return dict(version=version, requests=sent, calls=[c.call_id for c in calls],
                answer=answer.message.content, strict_sdk=True)


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1]), indent=2))
