"""Read real and mutated stored Chat pages through the unmodified SDK GET interface."""
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

# Use the checkout's existing validation dependencies only inside this worker.
sys.path.append(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from samples import ROOT, samples
sys.path.insert(0, str(ROOT))
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator
from tools.ci.selected_unit import schema_versions_match
from jsonschema import ValidationError

assert schema_versions_match()
pages = {name:page for name, page, _ in samples()}
calls = []


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/chatcmpl_local/messages'
    assert request.url.params.get('order') == 'asc'
    assert request.url.params.get('after') == options.get('after')
    calls.append(name)
    return httpx.Response(200, json=expected)


result = {}
validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for name, expected in pages.items():
        options = dict(order='asc')
        if name == 'last':
            options['after'] = pages['first']['last_id']
        try:
            actual = list_stored_messages(sdk,'chatcmpl_local',validator=validator,**options)
        except ValidationError:
            result[name] = False
        else:
            assert actual == expected
            result[name] = True
assert calls == list(pages)
print(json.dumps(dict(version=openai.__version__, gets=len(calls), decisions=result)))
