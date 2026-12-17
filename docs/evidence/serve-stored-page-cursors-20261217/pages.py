"""Compare raw extension validation and single-page SDK validation across cursors and aliases."""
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
last_page = json.loads(json.loads(gzip.decompress(wire.read_bytes()))[4]['body'])
history = initial['data'] + last_page['data']
assert len(history) == 6 and not last_page['has_more']
empty = dict(initial, data=[], first_id=None, last_id=None, has_more=False)
whole = dict(initial, data=history, last_id=history[-1]['id'], has_more=False)
descending = dict(whole, data=history[::-1], first_id=whole['last_id'], last_id=whole['first_id'])
single = dict(initial, data=[first], last_id=first['id'])
cases = {
    'first': (initial, dict(limit=2)),
    'whole': (whole, dict(limit=6)),
    'reverse': (descending, dict(order='desc', limit=6)),
    'single': (single, dict(limit=1)),
    'exhausted': (empty, dict(after=history[-1]['id'], limit=2)),
    'wrong-first': (dict(initial, first_id=second['id']), dict(limit=2)),
    'wrong-last': (dict(initial, last_id=first['id']), dict(limit=2)),
    'null-first': (dict(initial, first_id=None), dict(limit=2)),
    'null-last': (dict(initial, last_id=None), dict(limit=2)),
    'empty-more': (dict(empty, has_more=True), dict(after=history[-1]['id'], limit=2)),
    'empty-first': (dict(empty, first_id=first['id']), dict(after=history[-1]['id'], limit=2)),
    'empty-last': (dict(empty, last_id=first['id']), dict(after=history[-1]['id'], limit=2)),
    'duplicate': (dict(initial, data=[first,dict(second,id=first['id'])], last_id=first['id']),dict(limit=2)),
    'interior-repeat': (dict(whole, data=history[:3]+[dict(history[3],id=first['id'])]+history[4:]), dict(limit=6)),
    'duplicate-desc': (dict(descending, data=descending['data'][:2]+[dict(history[3],id=history[-1]['id'])]+history[2::-1]),dict(order='desc', limit=6)),
}
responses, calls = {}, []


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == record['path'].partition('?')[0]
    assert dict(request.url.params) == {k:str(v) for k,v in options.items()}
    calls.append(label)
    return httpx.Response(200, json=page)


validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    for label, (page,options) in cases.items():
        try:
            validator.validate(page)
        except ValidationError as exc:
            check = list(exc.absolute_path)
        else:
            check = True
        try:
            result = list_stored_messages(client, completion, validator=validator, expected_count=6, **options)
        except ValueError as exc:
            sdk = str(exc)
        else:
            assert result == page
            sdk = True
        responses[label] = [check, sdk]
assert calls == list(cases)
print(json.dumps(dict(version=openai.__version__, gets=len(calls), decisions=responses)))
