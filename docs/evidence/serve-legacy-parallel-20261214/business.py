"""One private TLS service. Check opt-in ID-based responses and real project reads."""
from contextlib import closing
from base64 import b64decode
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
from io import BytesIO
import json
from pathlib import Path
import ssl

from tools.examples import chat_client as client

CHAT = '/chat/completions'
NAME = 'read_project_record'
PATHS = ('docs/MODEL.md', 'docs/ARCHITECTURE.md')
LIVE = ('named', 'json', 'stream', 'answer')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def read_reply(body, wire, media):
    stream = body.get('stream', False)
    expected = 'text/event-stream' if stream else 'application/json'
    assert media.split(';')[0].strip() == expected
    value = (client.read_sse if stream else client.read_json)(BytesIO(wire))
    assert value.model == body['model'] and value.usage['completion_tokens'] > 0
    client.validate_tool_selection(body, value)
    return value


def requests(root, model):
    # Retain the prior real, single legacy call/result pair in the dialogue.
    archive = root/'docs/evidence/serve-legacy-strict-20261214/http.json.gz'
    rows = json.loads(gzip.decompress(archive.read_bytes()))['exchanges']
    previous = {r['name']: json.loads(b64decode(r['request'], validate=True)) for r in rows}
    named = dict(previous['json'], model=model, parallel_tool_calls=True)
    source = previous['migrate']
    assert source['messages'][1]['function_call']['name'] == NAME
    history = source['messages']
    entry = history[2]['content']
    assert history[2]['role'] == 'function' and entry == 'docs/MODEL.md:24 ' + (
        root/PATHS[0]).read_text().splitlines()[23]
    function = source['tools'][0]['function']
    batch = dict(model=model, enable_thinking=False, temperature=0, max_completion_tokens=512,
                 functions=[function], messages=history, function_call='auto', parallel_tool_calls=True)
    return named, batch


def workflow(exchange, model, root):
    named, batch = requests(root, model)
    first = exchange('named', CHAT, named)
    assert first.finish_reason == 'tool_calls' and 'function_call' not in first.message

    def check_name(args):
        assert args == dict(path=PATHS[0])

    single, = client.prepare_tool_calls(first, {NAME: check_name})
    assert single.call_id and single.call_id != NAME
    assert first.message['tool_calls'][0]['id'] == single.call_id

    def check_range(args):
        assert args['path'] in PATHS
        assert args == dict(path=args['path'], start_line=1, line_count=8)

    observed = {}
    for label, request in [('json', batch), ('stream', dict(batch, stream=True,
                                                        stream_options=dict(include_usage=True)))]:
        reply = exchange(label, CHAT, request)
        assert reply.finish_reason == 'tool_calls' and 'function_call' not in reply.message
        plans = client.prepare_tool_calls(reply, {NAME: check_range})
        assert len(plans) == len({plan.call_id for plan in plans}) == 2
        assert all(plan.call_id and plan.call_id != NAME for plan in plans)
        paths = [p.arguments['path'] for p in plans]
        assert set(paths) == set(PATHS)
        observed[label] = paths

    # Only dispatch the completed SSE batch. Supply results in reverse key
    # order so a positional or name-based join will not pass this check.
    results = {}
    for plan in reversed(plans):
        path = plan.arguments['path']
        lines = (root/path).read_text().splitlines()[:8]
        results[plan.call_id] = path + '\n' + '\n'.join(lines)
    follow = client.append_tool_results(batch['messages'], reply, results)
    for row, plan in zip(follow[-2:], plans, strict=True):
        assert row == dict(role='tool', tool_call_id=plan.call_id, content=results[plan.call_id])
        assert row['content'].splitlines()[0] == plan.arguments['path']
    follow.append(dict(role='user', content='Which two files did you just read? Reply with just both filenames.'))
    last = exchange('answer', CHAT, dict(batch, messages=follow, function_call='none', max_completion_tokens=96))
    assert last.finish_reason == 'stop' and not last.message.get('tool_calls')
    names = last.message['content'].strip()
    return dict(model=model, single=single.call_id, batch=observed, project_reads=len(results),
                citations=names, correct=all(Path(p).name in names for p in PATHS))


def run(port, ca, keys, model, issued, output):
    context = ssl.create_default_context(cafile=ca)
    with closing(HTTPSConnection('127.0.0.1', port, context=context, timeout=10)) as conn:
        conn.request('GET', '/v1/capabilities', headers={'Authorization': 'Bearer '+keys['alpha']})
        response = conn.getresponse()
        assert response.status == 200
        caps = json.loads(response.read(4 << 20))
        legacy = caps['chat']['legacy_tools']
        assert legacy['parallel'] is True and legacy['parallel_default'] is False
        assert legacy['parallel_response'] == 'tool_calls' and legacy['parallel_result_role'] == 'tool'
        (output/'legacy.json').write_text(json.dumps(legacy, indent=2))
    records = {}

    def exchange(label, path, request, status=200):
        assert path == CHAT and status == 200
        assert label == LIVE[len(records)]
        assert request['parallel_tool_calls'] is True and request['functions'][0]['strict']
        assert 'tools' not in request and 'tool_choice' not in request
        body = encode(request)
        (output/(label+'.request.gz')).write_bytes(gzip.compress(body, mtime=0))
        with closing(HTTPSConnection('127.0.0.1', port, context=context, timeout=80)) as conn:
            conn.request('POST', '/v1'+path, body, {'Authorization': 'Bearer '+keys['alpha'],
                                                    'Content-Type': 'application/json'})
            response = conn.getresponse()
            wire = response.read(4 << 20)
            assert not response.read(1)
            (output/(label+'.wire.gz')).write_bytes(gzip.compress(wire, mtime=0))
            media = response.getheader('Content-Type')
            records[label] = dict(status=response.status, path=path, media=media,
                                  wire_sha256=sha256(wire).hexdigest(), request_sha256=sha256(body).hexdigest())
            (output/'receipts.json').write_text(json.dumps(records, indent=2))
            print(label, response.status, flush=True)
            assert response.status == status, (label, wire[:220])
            return read_reply(request, wire, media)

    result = workflow(exchange, model, Path.cwd())
    (output/'quality.json').write_text(json.dumps(result, indent=2))
    assert tuple(records) == LIVE and result['correct'], result
    return dict(result, requests=len(records), capabilities=legacy)
