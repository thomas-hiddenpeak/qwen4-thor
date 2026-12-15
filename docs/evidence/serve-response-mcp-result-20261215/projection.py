"""Observe only the decoded status field of the invalid boolean control."""
import json
from pathlib import Path
import runpy

import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

row = runpy.run_path(str(Path(__file__).with_name('replay.py')))['cases']()['stored/bad_status']
assert json.loads(row['raw'])['output'][0]['error']['code'] is True


def mock(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    return httpx.Response(200, content=row['raw'].encode(), headers={'content-type': 'application/json'})


with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(mock))) as client:
    error = client.responses.retrieve(row['id']).output[0].error
    code = error['code'] if isinstance(error, dict) else error.code
    print(json.dumps(dict(sdk='python-' + openai.__version__, type=type(code).__name__, value=code)))
