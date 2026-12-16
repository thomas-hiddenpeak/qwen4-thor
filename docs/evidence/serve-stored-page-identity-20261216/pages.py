"""Exercise real SDK methods with recorded and intentionally changed replies."""
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.append(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import ROOT, samples, encoded, counted
check_total = len(sys.argv) == 3
sys.path.insert(0, str(ROOT))
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator
from tools.ci.selected_unit import schema_versions_match
assert schema_versions_match()
calls = []


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/' + key + '/messages'
    assert dict(request.url.params) == {k: str(v) for k,v in query.get('extra_query', query).items()}
    calls.append(name)
    if name == 'unknown-id':
        return httpx.Response(404, json=dict(error=dict(code='object_not_found',message='Missing')))
    return httpx.Response(200, headers={'content-type': 'application/json'},
                          content=encoded(name, page).encode())


decisions = {}
validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    for name, key, query, page, _ in (counted() if check_total else samples()):
        try:
            kwargs = dict(query, expected_count=6) if check_total else query
            result = list_stored_messages(client, key, validator=validator, **kwargs)
        except ValueError as exc:
            decisions[name] = str(exc)
        else:
            assert result == page
            decisions[name] = True
    name, key, query = 'unknown-id', 'chatcmpl_missing', {}
    try:
        list_stored_messages(client, key, validator=validator)
    except openai.NotFoundError as exc:
        assert exc.status_code == 404
        decisions[name] = 404
    assert calls == list(decisions)
print(json.dumps(dict(version=openai.__version__, gets=len(calls), decisions=decisions)))
