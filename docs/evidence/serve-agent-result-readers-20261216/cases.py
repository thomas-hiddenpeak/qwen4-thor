"""Replay retained child answers and alter one observable fact at a time."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

CAPTURE = Path(__file__).resolve().parent.parent / 'serve-agent-probabilities-20261215/http.json.gz'


def cases():
    records = json.loads(gzip.decompress(CAPTURE.read_bytes()))
    rows = {}

    def add(name, request, response, events=None, *, valid=True, fallback=False, resume=False):
        assert name not in rows
        get = ['message.output_text.logprobs'] if request.get('include') or request.get('top_logprobs') else []
        rows[name] = deepcopy(dict(request=request, response=response, events=events, get=get,
                                   valid=valid, fallback=fallback, resume=resume))

    for name in ['top', 'include', 'ordinary']:
        q = json.loads(records[name + '-request.json'])
        response = json.loads(records[name + '-visible.wire'])
        events = [json.loads(line[6:]) for line in records[name + '-stream.wire'].splitlines()
                  if line.startswith('data: {')]
        assert events[15]['item']['output'][0]['text'] == response['output'][4]['output'][0]['text']
        assert events[15]['item']['action'] == 'wait_agent'
        add(name + '-json', q, response)
        add(name + '-stream', q, response, events)
        add(name + '-resume', q, response, events[2:], resume=True)
        add(name + '-fallback', q, response, events[:16], fallback=True)
        for tag, idx in [('open', 14), ('done', 15)]:
            modified = deepcopy(events)
            original = modified[idx]['item']['output'][0]
            original['text'] = original['text'].replace('"37"', '"88"')
            assert '88' in original['text']
            add(name + '-' + tag, q, response, modified, valid=False)
            add(name + '-' + tag + '-resume', q, response, modified[2:], valid=False, resume=True)
            add(name + '-' + tag + '-fallback', q, response, modified[:16], valid=False, fallback=True)
    for number in (2, 3, 4, 5, 6, 7, 14, 15):
        modified = deepcopy(events)
        modified[number]['agent']['agent_name'] = 'root/other'
        add('speaker-' + str(number), q, response, modified, valid=False)
    for tag in ['disabled', 'missing', 'none']:
        changed = deepcopy(q)
        if tag == 'disabled':
            changed['multi_agent']['enabled'] = False
        elif tag == 'missing':
            del changed['multi_agent']
        else:
            changed['tool_choice'] = 'none'
        add('policy-' + tag, changed, response, valid=False)
    add('policy-none-echo', dict(q, tool_choice='none'), dict(response, tool_choice='none'), valid=False)
    changed = deepcopy(response)
    changed['output'][3]['agent']['agent_name'] = 'root/other'
    add('wrong-child', q, changed, valid=False)
    changed = deepcopy(response)
    changed['output'].pop(3)
    add('missing-child', q, changed, valid=False)
    for field in ['parent', 'target', 'status', 'output', 'arguments', 'duplicate', 'scores',
                  'annotations', 'invalid', 'extra', 'error', 'spawn', 'spawn-name']:
        changed = deepcopy(response)
        spawn, queued, wait, message, result = changed['output'][:5]
        part = result['output'][0]
        value = json.loads(part['text'])
        if field in ['parent', 'target', 'status', 'output']:
            value['agent_name' if field == 'target' else field] = {
                'parent': 'other', 'target': 'root/other', 'status': 'queued', 'output': '88'}[field]
            part['text'] = json.dumps(value)
        elif field == 'arguments':
            wait['arguments'] = '{"target":"root/other"}'
        elif field == 'duplicate':
            wait['arguments'] = '{"target":"root/other","target":"root/reader"}'
        elif field == 'scores':
            part['logprobs'] = [{'token': 'leak'}]
        elif field == 'annotations':
            part['annotations'] = [{'type': 'file_citation'}]
        elif field == 'invalid':
            part['text'] = 'not-json'
        elif field == 'extra':
            part['text'] = json.dumps(dict(value, extra=True))
        elif field == 'error':
            part['text'] = json.dumps(dict(value, error='failure'))
        elif field == 'spawn':
            queued['output'][0]['text'] = queued['output'][0]['text'].replace('queued', 'running')
        else:
            spawn['arguments'] = '{"name":"other","task":"read"}'
        add('agent-' + field, q, changed, valid=False)
    return rows
