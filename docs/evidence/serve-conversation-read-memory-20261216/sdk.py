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
            expected = json.loads(row['wire'])
            keys = path.split('/')
            if keys[2] == 'responses':
                actual = sdk.responses.retrieve(keys[-1])
                assert actual.id == expected['id'] and actual.status == expected['status']
                assert actual.output_text == ''.join(p['text'] for m in expected['output']
                    if m['type']=='message' for p in m['content'] if p['type']=='output_text') == '792'
                assert actual.conversation.id == expected['conversation']['id']
            elif keys[-1] == 'items':
                options = {k:int(v) if k=='limit' else v for k,v in parse_qsl(query)}
                page = sdk.conversations.items.list(keys[3], **options)
                assert (page.has_more, page.first_id, page.last_id) == (
                    expected['has_more'],expected['first_id'],expected['last_id'])
                assert [item.id for item in page.data] == [item['id'] for item in expected['data']]
                for value,original in zip(page.data,expected['data'],strict=True):
                    if original['type']=='message':
                        assert [p.text for p in value.content] == [p['text'] for p in original['content']]
            else:
                actual = sdk.conversations.items.retrieve(keys[-1],conversation_id=keys[3])
                assert actual.id == expected['id']
                assert [p.text for p in actual.content] == [p['text'] for p in expected['content']]
            assert row['status'] == 200
        except openai.APIStatusError as error:
            assert error.status_code == row['status'] in (400,503,404)
            assert error.code == json.loads(row['wire'])['error']['code']
        assert len(calls) == index + 1
print(json.dumps(dict(sdk='python-'+openai.__version__, gets=calls)))
