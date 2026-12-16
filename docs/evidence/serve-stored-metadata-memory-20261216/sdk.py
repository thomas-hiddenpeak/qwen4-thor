"""Check explicit same-ID metadata updates, rejection and readback in the Python SDK."""
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

rows = json.load(sys.stdin)
calls = []


def reply(req):
    row = rows[len(calls)]
    assert req.url.host == 'q4t.invalid' and req.method == row['method']
    assert req.url.path == row['path'] and not req.url.query
    assert req.headers['authorization'] == 'Bearer '+row['tenant']
    if req.method == 'POST':
        assert json.loads(req.content) == row['patch']
    calls.append(row['status'])
    return httpx.Response(row['status'], content=row['wire'].encode(), headers={'content-type':'application/json'})


for index, row in enumerate(rows):
    with openai.OpenAI(api_key=row['tenant'], base_url='https://q4t.invalid/v1', max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
        chat = row['path'].startswith('/v1/chat/')
        api = sdk.chat.completions if chat else sdk.conversations
        ident = row['path'].split('/')[-1]
        expected = json.loads(row['wire'])
        try:
            value = api.update(ident, **row['patch']) if row['method']=='POST' else api.retrieve(ident)
            assert value.id == ident == expected['id'] and row['status']==200
            assert value.metadata == expected['metadata']
            if chat:
                assert value.choices[0].message.content == expected['choices'][0]['message']['content']
                assert len(value.choices[0].logprobs.content[0].top_logprobs)==20
        except openai.APIStatusError as exc:
            assert exc.status_code == row['status'] in (404,503)
            assert exc.code == expected['error']['code']
        assert len(calls)==index+1
print(json.dumps(dict(sdk='python-'+openai.__version__, calls=calls)))
