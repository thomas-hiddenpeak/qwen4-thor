"""Read stored Chat messages with a real SDK and offline, read-only transport."""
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
sys.path[:0] = [str(here), str(here.parents[2])]
from turns import key, cuts, page, full
from tools.serve_chat_storage import python_client as reader
from tools.ci.selected_unit import schema_versions_match
from jsonschema import ValidationError

assert schema_versions_match()
validator = reader.stored_messages_validator()
requests, decisions = [], {}


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/' + key + '/messages'
    query, payload = queue.pop(0)
    assert dict(request.url.params) == {k: str(v) for k, v in query.items()}
    requests.append(name)
    return httpx.Response(200, json=payload)


with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    if len(sys.argv) == 2:
        for desc in (False, True):
            for label, rows, start, stop, valid in cuts():
                query, payload = page(rows, start, stop, desc)
                name = query['order'] + '-' + label
                queue = [(query, payload)]
                try:
                    result = reader.list_stored_messages(client, key, validator=validator, expected_count=len(rows), **query)
                except (ValueError, ValidationError) as exc:
                    decisions[name] = type(exc).__name__
                else:
                    assert result == payload
                    decisions[name] = True
                assert not queue
    else:
        for label, rows, valid in full():
            for size in (1, 2, 6):
                name = label + '-' + str(size)
                queue = [page(rows, i, min(len(rows), i + size)) for i in range(0, len(rows), size)]
                for query, payload in queue:
                    query['limit'] = size
                try:
                    result = reader.restore_stored_history(client, key, validator=validator,
                                                           page_size=size, expected_count=len(rows))
                except (ValueError, ValidationError) as exc:
                    assert not valid, (name, exc)
                    decisions[name] = type(exc).__name__
                else:
                    assert valid and not queue and [r['role'] for r in result] == [r['role'] for r in rows]
                    assert all('id' not in row and 'content_parts' not in row for row in result)
                    decisions[name] = True
print(json.dumps(dict(version=openai.__version__, gets=len(requests), decisions=decisions, requests=requests)))
