"""Check local page bodies through the raw HTTP adapter of one Python SDK."""
import json
from pathlib import Path
import sys
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.append(sys.argv[1])
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import ROOT, pages
sys.path.insert(0, str(ROOT))
from tools.serve_chat_storage import python_client
from tools.ci.selected_unit import schema_versions_match
from jsonschema import ValidationError

assert schema_versions_match()
validator = python_client.stored_messages_validator()
requests, decisions = [], {}


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/' + completion + '/messages'
    assert dict(request.url.params) == {'limit': '2', 'order': order}
    requests.append(name)
    return httpx.Response(200, json=payload)


with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    for label, completion, payload, valid in pages():
        order = 'asc'
        name = label
        try:
            result = python_client.list_stored_messages(
                client, completion, validator=validator, expected_count=6, limit=2, order=order)
        except ValidationError as exc:
            decisions[name] = list(exc.absolute_path)
        else:
            assert result == payload
            decisions[name] = True
assert requests == list(decisions)
print(json.dumps(dict(version=openai.__version__, gets=len(requests), decisions=decisions)))
