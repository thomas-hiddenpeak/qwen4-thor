"""One private TLS service. Complete legacy replies before any project reads."""
from contextlib import closing
from copy import deepcopy
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
from io import BytesIO
import json
from pathlib import Path
import ssl

from tools.examples import chat_client as client

CHAT = '/chat/completions'
CHECK = '/chat/preflight'
NAME = 'read_project_record'
PATHS = ('docs/MODEL.md', 'docs/ARCHITECTURE.md')
LIVE = ('json', 'stream', 'answer', 'migrate', 'both')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def read_reply(body, wire, media):
    stream = body.get('stream', False)
    expected = 'text/event-stream' if stream else 'application/json'
    assert media.split(';')[0].strip() == expected
    value = (client.read_sse if stream else client.read_json)(BytesIO(wire))
    assert value.model == body['model'] and value.usage['completion_tokens'] > 0
    return value


def overview(lines):
    section = lines.index('## 总览')
    end = next(i for i in range(section + 1, len(lines)) if lines[i].startswith('## '))
    (number, entry), = [(i + 1, lines[i]) for i in range(section + 1, end)
                        if lines[i].startswith('| hidden_size |')]
    expected = entry.split('|')[2].strip()
    assert expected.isdigit()
    return f'{PATHS[0]}:{number} {entry}', expected


def declaration(model):
    function = dict(name=NAME, description='Read the hidden_size entry of the model architecture table.',
                    strict=True, parameters=dict(type='object', required=['path'],
                    properties=dict(path=dict(type='string', enum=[PATHS[0]])), additionalProperties=False))
    task = 'Use read_project_record to look up hidden_size in docs/MODEL.md. After the result, answer with the integer only.'
    base = dict(model=model, enable_thinking=False, temperature=0, max_completion_tokens=160,
                messages=[dict(role='user', content=task)], functions=[function], function_call=dict(name=NAME))
    return base


def diagnostics(exchange, model, root):
    base = declaration(model)
    function, = base['functions']
    bad = deepcopy(function)
    bad['parameters']['additionalProperties'] = True
    other = dict(name='other')
    errors = {}
    for label, target, item, field in [
        ('schema', CHECK, dict(base, functions=[other, bad]), 'functions[1].parameters.additionalProperties'),
        ('type', CHAT, dict(base, functions=[dict(function, strict='true')]), 'functions[0].strict'),
        ('parallel', CHECK, dict(base, parallel_tool_calls=True), 'parallel_tool_calls')]:
        reply = exchange(label, target, dict(request=item) if target == CHECK else item, 400)
        assert reply['error']['param'] == field and reply['error']['type'] == 'invalid_request_error'
        errors[label] = field

    history, _ = read_record(exchange, base, root)
    return dict(errors=errors, pending=history)


def read_record(exchange, base, root):
    def validate(args):
        assert args == dict(path=PATHS[0])

    legacy = []
    for label, request in [('json', base),
                           ('stream', dict(base, stream=True, stream_options=dict(include_usage=True)))]:
        reply = exchange(label, CHAT, request)
        assert reply.finish_reason == 'function_call'
        assert 'tool_calls' not in reply.message and set(reply.message['function_call']) == {'name', 'arguments'}
        plan, = client.prepare_tool_calls(reply, {NAME: validate})
        assert plan.call_id == NAME
        legacy.append(reply)

    # Execute just the streamed plan. The JSON control never dispatches.
    lines = (root/PATHS[0]).read_text().splitlines()
    result, expected = overview(lines)
    history = client.append_tool_results(base['messages'], legacy[1], {NAME: result})
    assert history[-1] == dict(role='function', name=NAME, content=result)
    return history, expected


def workflow(exchange, model, root):
    base = dict(declaration(model), parallel_tool_calls=False, stop='END_OF_RECORD')
    history, expected = read_record(exchange, base, root)
    result = history[-1]['content']
    after = history + [dict(role='user', content='Return only the integer value of hidden_size from that record.')]
    final = exchange('answer', CHAT, dict(base, messages=after, function_call='none'))
    assert final.finish_reason == 'stop'
    answer = final.message['content'].strip()

    # Keep the same legacy assistant and function messages. Explicitly request
    # current output for the next turn, so neither call can be lost.
    modern = json.loads((root/'docs/evidence/serve-tool-stream-20261108/business-01/parallel.request.json').read_bytes())
    modern['model'] = model
    modern['messages'] = history + modern['messages']
    batch = exchange('migrate', CHAT, modern)
    assert batch.finish_reason == 'tool_calls' and 'function_call' not in batch.message

    def check_range(args):
        assert args['path'] in PATHS
        assert args == dict(path=args['path'], start_line=1, line_count=8)

    plans = client.prepare_tool_calls(batch, {NAME: check_range})
    assert len(plans) == len({plan.call_id for plan in plans}) == 2
    assert {p.arguments['path'] for p in plans} == set(PATHS)
    results = {}
    for plan in plans:
        path = plan.arguments['path']
        lines = (root/path).read_text().splitlines()[:8]
        results[plan.call_id] = path + '\n' + '\n'.join(lines)
    follow = client.append_tool_results(modern['messages'], batch, results)
    assert [r['tool_call_id'] for r in follow[-2:]] == [p.call_id for p in plans]
    follow.append(dict(role='user', content='Which two files did you just read? Reply with just both filenames.'))
    last = exchange('both', CHAT, dict(model=model, messages=follow, temperature=0, enable_thinking=False,
                                        max_completion_tokens=96))
    assert last.finish_reason == 'stop'
    names = last.message['content'].strip()
    return dict(model=model, legacy_reads=1, legacy_result=result, answer=answer,
                paths=[p.arguments['path'] for p in plans], citations=names,
                correct=answer == expected and all(Path(path).name in names for path in PATHS))


def run(port, ca, keys, model, issued, output):
    context = ssl.create_default_context(cafile=ca)
    records = {}

    def exchange(label, path, request, status=200):
        assert path == CHAT and status == 200
        assert label == LIVE[len(records)]
        if label in ('json', 'stream', 'answer'):
            assert request['parallel_tool_calls'] is False and request['stop'] == 'END_OF_RECORD'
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
    return dict(result, requests=len(records))
