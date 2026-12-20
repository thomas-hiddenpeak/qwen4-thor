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


def history_errors(first, last):
    fn = dict(type='function_call', id='fn', call_id='call', status='completed',
              name='read', arguments='{}')
    approval = dict(type='mcp_approval_response', id='r', approve=False, approval_request_id='original')
    invalid = [
        ('args-partial', [dict(fn, arguments='{')]),
        ('args-array', [dict(fn, arguments='[]')]),
        ('args-duplicate', [dict(fn, arguments='{"x":1,"x":2}')]),
        ('name', [dict(fn, name='')]),
        ('namespace', [dict(fn, namespace='<bad>')]),
        ('approval', [dict(approval, request_id='other')]),
        ('bad-utf8-text', [dict(first, content=[dict(type='input_text', text='\ud800')])]),
        ('bad-utf8-key', [dict(first, **{'\ud800': None})]),
    ]
    for name, media in (
        ('no-image', dict(type='input_image', detail='auto')),
        ('no-file', dict(type='input_file')),
        ('two-images', dict(type='input_image', image_url='https://example.org/img', detail='auto', file_id='f')),
        ('two-files', dict(type='input_file', file_id='f', file_data='QUJD')),
        ('bad-data', dict(type='input_file', file_data='AB==')),
    ):
        invalid.append((name+'-message', [dict(first, content=[media])]))
        for kind in ('function_call', 'custom_tool_call'):
            call = fn if kind == 'function_call' else dict(
                type=kind, id='custom', call_id='call', input='doc', name='read')
            output = dict(type=kind+'_output', id='result', call_id='call', output=[media])
            if kind == 'function_call':
                output['status'] = 'completed'
            invalid.append((name+'-'+kind, [first, call, output]))
    score = dict(token='a', bytes=[97], logprob=-1.0, top_logprobs=[])
    part = dict(type='output_text', text='a', annotations=[], logprobs=[score])
    assistant = dict(type='message', role='assistant', id='a', status='completed', content=[part])
    for name, bad in [('precision', dict(score, logprob=-9223372036854775808)),
                      ('positive', dict(score, logprob=1)),
                      ('byte', dict(score, bytes=[256])),
                      ('top', dict(score, top_logprobs=[dict(token='a', bytes=[97], logprob=1)]))]:
        invalid.append(('logprob-'+name, [dict(assistant, content=[dict(part, logprobs=[bad])])]))
    citation = dict(type='file_citation', file_id='f', filename='facts.txt', index=2)
    invalid.append(('citation', [dict(assistant, content=[dict(part, annotations=[citation])])]))
    invalid.append(('async-null', [dict(fn, **{'async':None})]))
    mcp = dict(type='mcp_call', id='m', name='read', server_label='project', arguments='{}',
               status='failed', error='%')
    invalid.append(('old-mcp', [mcp]))
    invalid.append(('completed-mcp', [dict(mcp, status='completed', error='{}')]))
    local = dict(type='local_shell_call', id='cmd', call_id='op', status='completed',
                 action=dict(type='exec', command=['read'], env={}))
    legacy = dict(type='local_shell_call_output', id='op', output='ok')
    attachment = dict(type='function_call_output', id='res', call_id='call', status='completed',
                      output=[dict(type='input_image', file_id='f', detail='auto')])
    yield 'review-local-alias', True, [first, fn, local, legacy, attachment, last]
    invalid.append(('local-null', [local, dict(legacy, call_id=None)]))
    invalid.append(('local-unknown', [local, dict(legacy, id='other')]))
    invalid.append(('local-wrong', [local, dict(legacy, call_id='missing')]))
    invalid.append(('local-repeat', [local, legacy, dict(legacy, id='other', call_id='op')]))
    yield 'review-score', True, [first, assistant, last]
    for name, items in invalid:
        yield 'review-'+name, False, [*items, last]
    yield 'review-space', True, [first, dict(fn, namespace='a b'), last]
    yield 'review-old-approval', True, [first, approval, last]
    yield 'review-approval-ok', True, [first, dict(approval, request_id='original'), last]


def input_projection(first, last):
    fn = dict(type='function_call', id='fn', call_id='call', status='completed', name='read',
              arguments='{"created_by":"data","encrypted_content":"data"}')
    reasoning = dict(type='reasoning', id='rs', summary=[], encrypted_content=None)
    shell = dict(type='shell_call', id='sh', call_id='run', status='completed', environment=None,
                 action=dict(commands=['read'], timeout_ms=None, max_output_length=None))
    line = dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))
    result = dict(type='shell_call_output', id='so', call_id='run', status='completed',
                  max_output_length=None, output=[line])
    yield 'input-marker', False, [first, dict(last, created_by='owner')]
    yield 'input-function', False, [first, dict(fn, created_by='owner'), last]
    yield 'input-reasoning', False, [first, dict(reasoning, encrypted_content='fixture'), last]
    yield 'input-command', False, [first, shell, dict(result, output=[dict(line, created_by='owner')]), last]
    yield 'input-open', True, [first, reasoning, last]
    yield 'input-arguments', True, [first, fn, last]
    yield 'input-shell', True, [first, shell, result, last]
    web = dict(type='web_search_call', id='web', status='completed')
    action = dict(type='search', query='q')
    result_image = dict(type='image_result', image_url='https://example.com/image',
                        source_website_url='https://example.com/', thumbnail_width=64,
                        image_height=720, thumbnail_url=None)
    pending = dict(fn, **{'async': True})
    for name, item, valid in [
        ('no-action', web, True), ('empty-results', dict(web, action=action, results=[]), True),
        ('empty-action', dict(web, action=None), False), ('null-results', dict(web, results=None), True),
        ('observed', dict(web, results=[result_image]), True),
        ('search', dict(web, action=action, results=[result_image]), True),
        ('bad-action', dict(web, action={'type':'other'}), False),
        ('bad-results', dict(web, action=action, results={}), False),
        ('bad-width', dict(web, results=[dict(result_image, thumbnail_width='64')]), False),
        ('bad-height', dict(web, action=action, results=[dict(result_image, image_height=1.5)]), False),
        ('bad-type', dict(web, action=action, results=[dict(result_image, type='unknown')]), False),
        ('extra', dict(web, action=action, results=[dict(result_image, url='unexpected')]), False),
        ('no-source', dict(web, action=action, results=[{'type':'image_result','image_url':'x'}]), False),
    ]:
        yield 'input-web-'+name, valid, [first, pending, item, last]


def web_actions(first, last):
    web = dict(type='web_search_call', id='ws', status='completed')
    url = 'https://example.org/a'
    source = dict(type='url', url=url)
    for state in ('completed', 'in_progress', 'searching', 'failed', 'incomplete', 'cancelled'):
        yield 'web-'+state, state != 'cancelled', [first, dict(web, status=state), last]
    for name, action, valid in [
        ('search', dict(type='search'), True),
        ('queries', dict(type='search', queries=['abc']), True),
        ('sources', dict(type='search', query='abc', sources=[source]), True),
        ('open', dict(type='open_page'), True),
        ('null', dict(type='open_page', url=None), True),
        ('url', dict(type='open_page', url=url), True),
        ('find', dict(type='find_in_page', url=url, pattern='abc'), True),
        ('old', dict(type='find', url=url, pattern='abc'), False),
        ('no-pattern', dict(type='find_in_page', url=url), False),
        ('no-url', dict(type='search', sources=[dict(type='url')]), False),
        ('bad-query', dict(type='search', query=None), False),
        ('bad-queries', dict(type='search', queries=[True]), False),
        ('bad-type', dict(type='open_page', url=1), False),
    ]:
        yield 'web-'+name, valid, [first, dict(web, action=action), last]


def variations(window):
    content = encode(window)
    usage = window['usage']
    first, *others, last = window['output']
    assert first['role'] == 'user'
    for key, valid, items in history_errors(first, last):
        yield key, valid, encode(dict(window, output=items)), 200, JSON
    for key, valid, items in input_projection(first, last):
        yield key, valid, encode(dict(window, output=items)), 200, JSON
    for key, valid, items in web_actions(first, last):
        yield key, valid, encode(dict(window, output=items)), 200, JSON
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
