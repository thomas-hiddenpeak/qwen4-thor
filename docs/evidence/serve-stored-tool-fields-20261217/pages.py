"""Compare row-only validation with the Python SDK's page reader on the same wire bodies."""
import gzip
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())
sys.path.append(sys.argv[1])
sys.path.insert(0, str(ROOT))
from jsonschema import ValidationError
from tools.ci.selected_unit import schema_versions_match
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator

assert schema_versions_match()
wire = ROOT / 'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'
record = json.loads(gzip.decompress(wire.read_bytes()))[3]
completion = record['path'].split('/')[4]
initial = json.loads(record['body'])
first, second = initial['data']
fn = dict(name='search', arguments='{}')
call = dict(id='c', type='function', function=fn)
other = dict(id='d', type='custom', custom=dict(name='find', input='book'))
legacy = dict(role='function', name='search', content=None)
text = [dict(type='text', text='x')]
cases = {
    'plain': dict(role='user'),
    'empty-call-list': dict(role='assistant', tool_calls=[], function_call=None),
    'modern': dict(role='assistant', tool_calls=[call, other], content=None),
    'legacy': dict(role='assistant', function_call=fn, content=None),
    'empty-tool': dict(role='tool', content=''),
    'parts-tool': dict(role='tool', content_parts=text),
    'null-function': legacy,
    'name-limit': dict(legacy, name='a_' * 32),
    'user-calls': dict(role='user', tool_calls=[call]),
    'system-calls': dict(role='system', tool_calls=None),
    'developer-call': dict(role='developer', function_call=None),
    'tool-call': dict(role='tool', function_call=fn),
    'result-id': dict(role='assistant', tool_call_id='c'),
    'missing-result': dict(role='tool', content=None),
    'name-absent': dict(role='function'),
    'name-invalid': dict(legacy, name='bad name'),
    'name-long': dict(legacy, name='A' * 65),
    'function-audio': dict(legacy, audio=None),
    'function-annotations': dict(legacy, annotations=None),
    'function-parts': dict(legacy, content='x', content_parts=text),
    'duplicate-id': dict(role='assistant', tool_calls=[call, dict(other, id='c')]),
}

responses, calls = {}, []


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == record['path'].partition('?')[0]
    assert dict(request.url.params) == dict(limit='1', order='asc', after=first['id'])
    calls.append(label)
    return httpx.Response(200, json=page)


validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    for label, fields in cases.items():
        row = dict(dict(id=second['id'], content='x', content_parts=None), **fields)
        page = dict(initial, data=[row], first_id=row['id'], last_id=row['id'])
        try:
            validator.validate(page)
        except ValidationError as exc:
            check = list(exc.absolute_path)
        else:
            check = True
        try:
            result = list_stored_messages(client, completion, validator=validator, expected_count=6,
                                          order='asc', after=first['id'], limit=1)
        except ValueError as exc:
            sdk = str(exc)
        else:
            assert result == page
            sdk = True
        responses[label] = [check, sdk]
assert calls == list(cases)
print(json.dumps(dict(version=openai.__version__, gets=len(calls), decisions=responses)))
