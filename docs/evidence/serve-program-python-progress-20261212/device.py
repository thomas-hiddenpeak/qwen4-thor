"""Cancel a live Responses Python child from its public event, then continue and retry."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
from pathlib import Path
import ssl
import sys
import time

HERE = Path(__file__).resolve().parent
base = HERE.parent / 'serve-responses-audio-20261212' / 'device.py'
sys.path.insert(0, str(base.parent))
spec = importlib.util.spec_from_file_location('native_thor', base)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


def events(raw):
    return [json.loads(row[6:]) for row in raw.splitlines() if row.startswith(b'data: {')]


def one(response, kind):
    row, = (v for v in response['output'] if v['type'] == kind)
    return row


def business(port, ca, keys, sdks, out):
    context = ssl.create_default_context(cafile=ca)
    receipts = []
    times = {}
    start = time.monotonic_ns()
    limit = 8 << 20

    def mark(name):
        times[name] = (time.monotonic_ns() - start) // 1000

    def connect():
        return HTTPSConnection('127.0.0.1', port, context=context, timeout=120)

    def headers(owner):
        return {'Authorization': 'Bearer ' + keys[owner], 'Content-Type': 'application/json'}

    def record(name, status, raw):
        assert len(raw) < limit and all(value.encode() not in raw for value in keys.values())
        (out / (name + '.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
        receipts.append({'name': name, 'status': status, 'sha256': hashlib.sha256(raw).hexdigest()})

    def call(name, method, path, body=None, *, owner='alpha', expected=200):
        with closing(connect()) as conn:
            conn.request(method, '/v1' + path, None if body is None else json.dumps(body), headers(owner))
            reply = conn.getresponse()
            raw = reply.read(limit)
            record(name, reply.status, raw)
            assert reply.status == expected, (name, reply.status, raw[:350])
            return raw

    source = ("with open('/mnt/data/runs.txt','a') as f: f.write('X')\n"
              "sum(i % 97 for i in range(16000000))\nprint(open('/mnt/data/runs.txt').read())")
    js = 'const r=await tools.code_interpreter({code:' + json.dumps(source) + '}); text(r.logs.trim());'
    tools = [{'type': 'programmatic_tool_calling'},
             {'type': 'code_interpreter', 'container': {'type': 'auto'}, 'allowed_callers': ['programmatic']}]
    model = {'model': 'qwen3.8-flash-next', 'temperature': 0, 'reasoning': {'effort': 'none'}, 'store': True}
    want_logs = '?include[]=code_interpreter_call.outputs'
    body = dict(model, input='Use one program invocation with exactly this JavaScript, then report its result.\n' + js,
                tools=tools, tool_choice={'type': 'programmatic_tool_calling'}, background=True, stream=True,
                stream_options={'include_obfuscation': False}, include=['code_interpreter_call.outputs'],
                max_tool_calls=2, max_output_tokens=650)
    rid = None
    active = None
    with closing(connect()) as conn:
        conn.request('POST', '/v1/responses', json.dumps(body), headers('alpha'))
        stream = conn.getresponse()
        assert stream.status == 200 and stream.getheader('Content-Type').startswith('text/event-stream')
        live = bytearray()
        while line := stream.readline(limit):
            live.extend(line)
            assert len(live) < limit
            if not line.startswith(b'data: {'):
                continue
            event = json.loads(line[6:])
            if event['type'] == 'response.created':
                rid = event['response']['id']
            if event['type'] != 'response.code_interpreter_call.interpreting':
                continue
            assert rid and active is None
            mark('interpreting')
            route = '/responses/' + rid
            active = json.loads(call('running', 'GET', route + want_logs))
            child = one(active, 'code_interpreter_call')
            assert (active['status'], child['id'], child['status'], child['outputs']) == (
                'in_progress', event['item_id'], 'interpreting', None)
            mark('running_read')
            cancelled = json.loads(call('cancel', 'POST', route + '/cancel'))
            mark('cancelled')
            assert cancelled['status'] == 'cancelled'
        record('live', stream.status, bytes(live))
    assert active is not None and rid
    child = one(cancelled, 'code_interpreter_call')
    assert child['id'] == one(active, 'code_interpreter_call')['id'] and child['status'] == 'incomplete'
    timeline = events(live)
    assert [ev['sequence_number'] for ev in timeline] == list(range(len(timeline)))
    assert not any(ev['type'] == 'response.code_interpreter_call.completed' for ev in timeline)
    cursor = next(ev['sequence_number'] - 1 for ev in timeline if ev['type'].endswith('.interpreting'))
    replay = call('replay', 'GET', route + want_logs + '&stream=true&include_obfuscation=false&starting_after=' + str(cursor))
    assert events(replay) == timeline[cursor + 1:]
    files = '/containers/' + child['container_id'] + '/files'
    assert not json.loads(call('empty', 'GET', files))['data']
    assert call('foreign', 'GET', route, owner='beta', expected=404)

    next_turn = json.loads(call('next', 'POST', '/responses', dict(
        model, previous_response_id=rid, input='What is six times seven? Reply with only the integer.', max_output_tokens=50)))
    assert next_turn['status'] == 'completed' and all(v['type'] in {'reasoning', 'message'} for v in next_turn['output'])
    assert one(next_turn, 'message')['content'][0]['text'].strip() == '42'

    # Only an explicit retry of the original sealed program reacquires this child's workspace.
    parent = one(cancelled, 'program')
    retry = json.loads(call('retry', 'POST', '/responses', dict(
        model, input=[parent], tools=tools, tool_choice='none', include=['code_interpreter_call.outputs'],
        max_tool_calls=2, max_output_tokens=90)))
    actual = one(retry, 'code_interpreter_call')
    assert retry['status'] == 'completed' and actual['id'] == child['id'] and actual['status'] == 'completed'
    assert actual['container_id'] == child['container_id'] and actual['outputs'][0]['logs'].strip() == 'X'
    assert one(retry, 'program_output')['result'] == 'X'
    listed, = json.loads(call('committed', 'GET', files))['data']
    assert listed['path'] == '/mnt/data/runs.txt'
    assert call('content', 'GET', files + '/' + listed['id'] + '/content') == b'X'
    original = json.loads(call('original', 'GET', route + want_logs))
    assert original['status'] == 'cancelled' and one(original, 'code_interpreter_call') == child
    return dict(response=rid, child=child['id'], container=child['container_id'], retry=retry['id'],
                cursor=cursor, frames=len(timeline), observed_us=times, requests=receipts)


if __name__ == '__main__':
    driver.run = business
    driver.main()
