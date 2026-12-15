"""Check and capture a scored subagent on each primary capacity in the existing TLS lease."""
from copy import deepcopy
import gzip
import hashlib
from http.client import HTTPSConnection
import json
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/serve_responses'))
from stream_client import read_response_terminal


def body(model):
    text = ('First use multi_agent_spawn_agent with name "reader" and task '
            '"Reply only with the decimal integer equal to 19 plus 18. Do not delegate." '
            'Then use multi_agent_wait_agent for root/reader. Finally reply only with '
            'the number reported by that worker.')
    return dict(model=model, reasoning=dict(effort='none'), input=text,
                multi_agent=dict(enabled=True, max_concurrent_subagents=1),
                max_output_tokens=384, temperature=0, store=True, stream=True,
                include=['message.output_text.logprobs'], top_logprobs=2)


def parse(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]


def verify(snapshot):
    request = snapshot['request']
    assert request == body('qwen3.8-flash-next')
    batch = parse(snapshot['create'])
    answer = read_response_terminal(batch, request=request)
    assert answer['status'] == 'completed' and answer['usage']['output_tokens'] > 0
    first, queued, wait, child, receipt, last = answer['output']
    assert first['action'] == 'spawn_agent' and wait['action'] == 'wait_agent'
    assert first['call_id'] == queued['call_id'] != wait['call_id'] == receipt['call_id']
    assert child['agent']['agent_name'] == 'root/reader' and 'agent' not in last
    assert json.loads(receipt['output'][0]['text'])['output'].strip() == '37'
    original = deepcopy(answer)
    scores = []
    for message in (child, last):
        part, = message['content']
        assert part['text'].strip() == '37'
        rows = part['logprobs']
        assert b''.join(bytes(row['bytes']) for row in rows) == part['text'].encode()
        assert all(len(row['top_logprobs']) == 2 for row in rows)
        scores.append([row['logprob'] for row in rows])
    assert scores[0] != scores[1]
    projected = deepcopy(original)
    for i in (3, 5):
        projected['output'][i]['content'][0]['logprobs'] = []
    assert json.loads(snapshot['default']) == projected
    resumed = parse(snapshot['replayed'])
    assert read_response_terminal(resumed, request=request,
                                  retrieval_include=request['include']) == original
    assert json.loads(snapshot['other'])['error']['code'] == 'object_not_found'
    assert snapshot['statuses'] == [200, 200, 200, 404]
    return dict(id=answer['id'], message_scores=scores, create_events=len(batch),
                replayed_events=len(resumed), foreign=404, requests=4, generations=1)


def capture(front, cert, keys, model, folder):
    frames = {'request': body(model), 'statuses': []}

    def send(name, path, payload=None, client='alpha'):
        conn = HTTPSConnection('127.0.0.1', front, timeout=140,
                               context=ssl.create_default_context(cafile=cert))
        try:
            headers = {'Authorization': 'Bearer ' + keys[client],
                       'OpenAI-Beta': 'responses_multi_agent=v1',
                       'Content-Type': 'application/json', 'Connection': 'close'}
            conn.request('POST' if payload else 'GET', path,
                         json.dumps(payload).encode() if payload else None, headers)
            r = conn.getresponse()
            raw = r.read(2**21)
            assert len(raw) < 2**21 and not any(k.encode() in raw for k in keys.values())
            frames[name] = raw.decode()
            frames['statuses'].append(r.status)
            assert r.status == (404 if name == 'other' else 200), (name, r.status, raw[:180])
        finally:
            conn.close()

    saved = folder / 'delegated.json.gz'
    try:
        send('create', '/v1/responses?beta=true', frames['request'])
        rid = parse(frames['create'])[-1]['response']['id']
        assert rid.startswith('resp_') and rid.replace('_', '').isalnum()
        path = '/v1/responses/' + rid
        send('default', path)
        send('replayed', path + '?stream=true&include%5B%5D=message.output_text.logprobs')
        send('other', path, client='beta')
    finally:
        saved.write_bytes(gzip.compress(json.dumps(frames).encode(), mtime=0))
    return dict(verify(frames), wire_sha256=hashlib.sha256(saved.read_bytes()).hexdigest())
