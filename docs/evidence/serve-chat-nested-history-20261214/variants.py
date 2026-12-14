"""Optional fields on already populated assistant histories."""
from copy import deepcopy
from itertools import combinations
import gzip
import json
from pathlib import Path

BASE = Path('docs/evidence/serve-chat-tool-presence-20261214/observed.json.gz')


def requests():
    previous = json.loads(gzip.decompress(BASE.read_bytes()))
    def source(name):
        return deepcopy(previous[name+'/base']['request'])
    def dialog(payload):
        return dict(model='qwen3.8-flash-next', messages=[
            dict(role='user', content='A prior user message.'),
            dict(role='assistant', **payload),
            dict(role='user', content='Continue.')])
    simple = 'Assistant history text.'
    refusal = 'Unable to answer.'
    rows = {}
    for name, body in [
        ('text', dialog(dict(content=simple))),
        ('parts', dialog(dict(content=[dict(type='text', text=simple)]))),
        ('refusal', dialog(dict(refusal=refusal))),
        ('refusal-parts', dialog(dict(content=[dict(type='refusal', refusal=refusal)]))),
        ('single', source('history')), ('parallel', source('parallel')), ('legacy', source('legacy'))
    ]:
        assistant = body['messages'][1]
        assert assistant['role'] == 'assistant'
        if assistant.get('content') is None:
            assistant.pop('content', None)
        optional = sorted({'content','refusal','function_call','audio','tool_calls'} - set(assistant))
        for length in range(len(optional)+1):
            for fields in combinations(optional, length):
                request = deepcopy(body)
                request['messages'][1].update(dict.fromkeys(fields))
                rows[name+'/('+','.join(fields)+')'] = request
    return rows


def histories():
    rows = requests()
    modern = rows['single/()']['messages'][1]['tool_calls']
    for shape in ('legacy', 'text', 'parts', 'refusal', 'refusal-parts'):
        for tag, calls in [('empty', []), ('invalid', {}), ('string', ''),
                           ('zero', 0), ('child', [None])]:
            body = deepcopy(rows[shape+'/()'])
            body['messages'][1]['tool_calls'] = calls
            rows[shape+'/'+tag] = body
    custom = dict(id='b', type='custom', custom=dict(name='read', input='hello'))
    for tag, calls in [('function', modern), ('custom', [custom])]:
        body = deepcopy(rows['legacy/()'])
        body['messages'][1]['tool_calls'] = calls
        rows['legacy/'+tag] = body
    for key, field in [('wrong-name', {'name':'wrong'}), ('wrong-result', {'content':17})]:
        body = deepcopy(rows['legacy/empty'])
        body['messages'][2].update(field)
        rows['legacy/'+key] = body
    return rows


def business_requests():
    from base64 import b64decode
    src = BASE.parent.parent/'serve-legacy-strict-20261214/http.json.gz'
    rows = {}
    for item in json.loads(gzip.decompress(src.read_bytes()))['exchanges']:
        if item['name'] not in ('answer', 'migrate', 'both'):
            continue
        body = json.loads(b64decode(item['request']))
        assert body['messages'][1]['function_call'] and 'tool_calls' not in body['messages'][1]
        rows['real/'+item['name']] = body
        changed = deepcopy(body)
        changed['messages'][1]['tool_calls'] = []
        rows['real/'+item['name']+'-empty'] = changed
    return rows


def fixtures():
    from tools.serve_protocol.cases import cases
    return {r['id']:r for r in cases() if r['id'].startswith('legacy-history')}


def combined():
    return {**histories(), **business_requests(), **{
        name:json.loads(row['fixture']['raw']) for name,row in fixtures().items()}}
