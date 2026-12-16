"""Verify an explicit, same-ID GET retry with the real Python SDK."""
import json
import sys
from urllib.parse import parse_qsl

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

rows = json.load(sys.stdin)
calls = []
base = '/v1/chat/completions'


def handle(req):
    row = rows[len(calls)]
    assert req.url.host == 'q4t.invalid' and req.method == 'GET'
    path, _, query = row['path'].partition('?')
    assert req.url.path == path and sorted(req.url.params.multi_items()) == sorted(parse_qsl(query))
    assert req.headers['authorization'] == 'Bearer '+row['tenant']
    calls.append(row['status'])
    return httpx.Response(row['status'], content=row['wire'].encode(), headers={'content-type':'application/json'})


for index, row in enumerate(rows):
    with openai.OpenAI(api_key=row['tenant'], base_url='https://q4t.invalid/v1', max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(handle))) as sdk:
        path, _, query = row['path'].partition('?')
        try:
            if path == base:
                page = sdk.chat.completions.list(order='asc', limit=2)
                expected = json.loads(row['wire'])
                assert expected['has_more'] == page.has_more
                assert [item.id for item in page.data] == [item['id'] for item in expected['data']]
            else:
                item = sdk.chat.completions.retrieve(path.split('/')[-1])
                expected = json.loads(row['wire'])
                assert item.id == expected['id']
                assert item.choices[0].message.content == expected['choices'][0]['message']['content']
            assert row['status'] == 200
        except openai.APIStatusError as error:
            assert error.status_code == row['status'] in (503,404)
            assert error.code == json.loads(row['wire'])['error']['code']
        assert len(calls) == index + 1
print(json.dumps(dict(sdk='python-'+openai.__version__, gets=calls)))
