"""Standard and beta window fixtures. No synthetic history is sent to a server."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
HISTORY = runpy.run_path(str(HERE.parent/'serve-node-compact-tools-20261220/cases.py'))['cases']
JSON = {'content-type': 'application/json'}
BASE = {'partial', 'range', 'duplicate', 'wrong-total', 'empty', 'no-marker', 'original'}


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def variations(window):
    content = encode(window)
    usage = window['usage']
    first, *others, last = window['output']
    assert first['role'] == 'user'
    prefix = [first, *others]
    yield 'partial', False, content, 206, JSON
    yield 'range', False, content, 200, {**JSON, 'content-range': 'bytes 1-2/2'}
    yield 'length', False, content, 200, {**JSON, 'content-length': '4'}
    yield 'media', False, content, 200, {'content-type': 'text/plain'}
    yield 'duplicate', False, content.replace(b'"object":', b'"object":"other","object":'), 200, JSON
    yield 'nested', False, content.replace(b'"total_tokens":', b'"total_tokens":0,"total_tokens":'), 200, JSON
    yield 'truncated', False, content[:-1], 200, JSON
    yield 'utf8', False, b'\xff', 200, JSON
    yield 'number', False, content.replace(b'"input_tokens":', b'"input_tokens":NaN,' + b'"n":'), 200, JSON
    total = b'"total_tokens":' + str(usage['total_tokens']).encode()
    yield 'rounded', False, content.replace(total, total+b'.00000000000000001'), 200, JSON
    yield 'exponent', True, content.replace(total, total+b'e0'), 200, JSON
    yield 'mime-case', True, content, 200, {'content-type': 'Application/JSON; charset=UTF-8'}
    for status in (307, 400, 401, 429, 502):
        yield str(status), False, b'{"error":{"message":"fixture"}}', status, {
            **JSON, 'location': 'https://q4t.invalid/v1/redirect'}
    details = usage['input_tokens_details']
    local = dict(type='local_shell_call', id='cmd', call_id='op', status='completed',
                 action=dict(type='exec', command=['read'], env={}))
    result = dict(type='local_shell_call_output', id='out', call_id='op', output='ok')
    search = dict(type='tool_search_call', id='find', execution='client', call_id='s',
                  status='incomplete', arguments={'n': 1.25})
    other = dict(type='custom_tool_call', id='custom', call_id='t', name='read', input='version',
                 status='completed')
    for name, change in (
        ('wrong-id', dict(id='cmp_wrong')), ('created', dict(created_at=True)), ('extra', dict(extra=None)),
        ('wrong-image', dict(image={'context_compression': 'auto'})), ('wrong-object', dict(object='response')),
        ('missing-usage', dict(usage=None)), ('wrong-total', dict(usage=dict(usage, total_tokens=-1))),
        ('written', dict(usage=dict(usage, input_tokens_details=dict(details, cache_write_tokens=usage['input_tokens']+1)))),
        ('reasoning', dict(usage=dict(usage, output_tokens_details={'reasoning_tokens': usage['output_tokens']+1}))),
        ('empty', dict(output=[])), ('no-marker', dict(output=prefix)),
        ('wrong-marker', dict(output=[*prefix, dict(last, id='other')])),
        ('middle', dict(output=[last, *prefix, dict(last, id='other', encrypted_content='q4tc1:other:q4t1:test')])),
        ('phase', dict(output=[dict(first, phase='commentary'), last])),
        ('orphan-local', dict(output=[result, last])),
        ('local-incomplete', dict(output=[local, dict(result, status='incomplete'), last])),
        ('internal-status', dict(output=[other, last])),
    ):
        yield name, False, encode(dict(window, **change)), 200, JSON
    def history(*items):
        return encode(dict(window, output=[*prefix, *items, last]))
    yield 'local', True, history(local, result), 200, JSON
    yield 'fraction', True, history(search), 200, JSON
    yield 'large-integer', True, history(dict(search, arguments={'n': 9007199254740993})), 200, JSON
    yield 'loss', False, history(search).replace(b'"n":1.25', b'"n":1.25000000000000001'), 200, JSON
    yield 'image', True, encode(dict(window, image={'context_compression':'disabled'})), 200, JSON


def cases(tag, previous=False):
    for row in HISTORY(tag):
        name = row['key'].split('/')[1]
        if previous and name != 'original':
            continue
        if row['valid'] and '/native-' not in row['key']:
            # All public custom items use the #976 projection. Keep invalid
            # controls and the actual Thor records unchanged.
            row = deepcopy(row)
            for item in row['window']['output']:
                if item['type'] in ('custom_tool_call', 'custom_tool_call_output'):
                    item.pop('status', None)
        yield row, encode(row['window']), 200, JSON
        if name != 'original':
            continue
        for key, valid, content, status, headers in variations(row['window']):
            if previous and key not in BASE:
                continue
            # A count written as 123e0 has the original integer value. Compare
            # against that exact integer instead of json.loads' float.
            expected = row['window'] if key == 'exponent' else json.loads(content) if valid else None
            yield dict(row, key=row['key'].replace('/original', '/'+key), valid=valid,
                       window=expected), content, status, headers


def resume(row):
    return row.get('resume', dict(model=row['request']['model'], input=row['window']['output'], store=False))
