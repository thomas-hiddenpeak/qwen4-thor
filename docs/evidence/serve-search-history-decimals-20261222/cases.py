"""Restore a search declaration and check a saved result against it."""
from copy import deepcopy
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DEVICE = HERE.parent/'serve-file-search-business-20261112'
CPU = HERE.parent/'serve-responses-file-search-cpu-20261112/native-file-search-sdk'
TOKENS = dict(precise='0.70000000000000001', rounded='0.99999999999999999',
              native='0.69999999999999996', over='1.00000000000000001')


def wire(value):
    text = json.dumps(value, separators=(',', ':'))
    for name, token in TOKENS.items():
        text = text.replace('"token_'+name+'"', token)
    return text


def scenarios():
    hits = json.loads((DEVICE/'included.wire').read_bytes())
    request = json.loads((DEVICE/'included.request.json').read_bytes())['request']
    events = [json.loads(line[5:]) for line in (CPU/'included.wire').read_bytes().splitlines()
              if line.startswith(b'data: {')]
    cpu = json.loads((CPU/'included.request.json').read_bytes())
    assert len(hits['output'][0]['results']) == 2
    assert len(events) == 15 and events[6]['item'] == events[-1]['response']['output'][0]
    assert len(events[6]['item']['results']) == 1
    for seed, select, resource, frames in [('thor', request, hits, []),
                                            ('cpu', cpu, events[-1]['response'], events)]:
        assert select['tools'] == resource['tools']
        yield seed, select, resource, frames


def rules(seed):
    def floor(value):
        return dict(ranking_options=dict(score_threshold=value))

    def condition(op, value):
        return dict(type=op, key='rank', value=value)

    yield 'control', {}, None, True
    yield 'floor', floor(0.7), None, True
    yield 'boundary', floor(0.7), 0.7, True
    yield 'below', floor(0.71), 0.7, False
    yield 'limit', dict(max_num_results=1.0), None, seed == 'cpu'
    yield 'strict-floor', floor('token_precise'), 0.7, False
    yield 'native-score', floor(0.7), 'token_native', True
    yield 'rounded-score', floor(1), 'token_rounded', False
    yield 'over-score', {}, 'token_over', False
    yield 'absent', dict(filters=condition('ne', 0.7)), None, False
    yield 'eq', dict(filters=condition('eq', 0.7)), None, True
    yield 'larger', dict(filters=condition('gte', 'token_precise')), None, False
    yield 'smaller', dict(filters=condition('lt', 'token_precise')), None, True
    yield 'member', dict(filters=condition('in', [0.7, 'a'])), None, True
    yield 'nonmember', dict(filters=condition('nin', [0.7])), None, False
    yield 'nested', dict(filters=dict(type='and', filters=[
        condition('gte', 0.7), dict(type='or', filters=[condition('in', [0.5, 0.7])])])), None, True


def plans():
    for seed, request, resource, frames in scenarios():
        for kind, patch, score, valid in rules(seed):
            for source in ('conversation', 'previous', 'search'):
                for beta in (True, False):
                    name = '/'.join((seed, kind, source, 'beta' if beta else 'ordinary'))
                    origin = dict(conversation='conv_docs') if source == 'conversation' else dict(
                        previous_response_id='resp_earlier')
                    tool = dict(request['tools'][0], **patch)
                    items = [dict(type='additional_tools', role='developer', tools=[tool], id='tools_a')]
                    if source == 'search':
                        items = [dict(type='tool_search_call', call_id='s', arguments={}, execution='client',
                                      status='completed', id='ts_a'),
                                 dict(type='tool_search_output', call_id='s', execution='client',
                                      status='completed', tools=[tool], id='tools_a')]
                    question = dict(role='user', content='Find PLE storage details')
                    plan = dict(name=name, beta=beta, request=dict(origin, input=[question],
                                model='qwen3.8-flash-next', tools=request['tools']), resolved=items+[question])
                    yield plan, origin, request, resource, frames, score, valid


def capture(binary, path):
    jobs = [p for p, *_ in plans()]
    data = ''.join(wire(p)+'\n' for p in jobs).encode()
    proc = subprocess.run([binary], input=data, stdout=subprocess.PIPE, timeout=30, check=True)
    rows = {p['name']: [sha256(wire(p).encode()).hexdigest(), raw.decode()]
            for p, raw in zip(jobs, proc.stdout.splitlines(), strict=True)}
    path.write_bytes(gzip.compress(json.dumps(rows, sort_keys=True).encode(), mtime=0))


def cases():
    native = json.loads(gzip.decompress((HERE/'native.json.gz').read_bytes()))
    for plan, origin, request, saved, events, score, valid in plans():
        name, items = plan['name'], plan['resolved'][:-1]
        seed, kind, *_ = name.split('/')
        digest, raw = native[name]
        assert sha256(wire(plan).encode()).hexdigest() == digest
        out = json.loads(raw, parse_float=Decimal)
        assert out['name'] == name and out['initial'] == request['tools']
        assert out['active'] == json.loads(wire(items[-1]['tools']), parse_float=Decimal)
        context = dict(conversation=dict(id=origin['conversation'])) if 'conversation' in origin else origin
        resource = dict(deepcopy(saved), **context)
        rows = resource['output'][0]['results']
        for hit in rows:
            if score is not None:
                hit['score'] = score
            if kind in ('eq', 'larger', 'smaller', 'member', 'nonmember', 'nested'):
                hit['attributes']['rank'] = 0.7
        frames = deepcopy(events)
        for frame in frames:
            if 'response' in frame:
                frame['response'].update(context)
        if frames:
            frames[6]['item'] = resource['output'][0]
            frames[-1]['response'] = resource
        page = dict(object='list', data=items, first_id=items[0]['id'], last_id=items[-1]['id'], has_more=False)
        body = dict(request, model=saved['model'], store=True, stream=True, **origin)
        for mode in (['get'] if seed == 'thor' else ['stream', 'numeric', 'lookup']):
            flow = frames[-1:] if mode == 'numeric' else frames[:2] if mode == 'lookup' else frames
            stream = ''.join('event: '+e['type']+'\r\ndata: '+wire(e)+'\r\n\r\n' for e in flow)
            yield name+'/'+mode, dict(body=body, rid=resource['id'], origin=origin, mode=mode,
                                      after=13 if mode == 'numeric' else None, page=wire(page),
                                      saved=wire(resource), wire=stream, beta=plan['beta'], valid=valid)


if __name__ == '__main__':
    capture(sys.argv[1], Path(sys.argv[2]))
