"""Read two projected pages and choose full input or ID references."""
import json
import sys
import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

pages = json.load(sys.stdin)
full = sys.argv[1] == "visible"
seen = []
writes = []


def handle(request):
    if request.method == 'GET':
        assert request.url.path == '/v1/conversations/conv_history/items'
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=pages[len(seen)-1])
    assert request.method == 'POST' and request.url.path == '/v1/responses'
    assert not request.url.query
    writes.append(json.loads(request.content))
    return httpx.Response(200, json=dict(object='response', id='resp_test', output=[], status='completed'))


with openai.OpenAI(base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(handle), trust_env=False)) as sdk:
    items = []
    for query in ({}, {'after': pages[0]['last_id']}):
        if full:
            query['include'] = ['message.input_image.image_url']
        page = sdk.conversations.items.list('conv_history', order='asc', limit=2, **query)
        items.extend(item.model_dump(mode='json', by_alias=True, exclude_unset=True) for item in page.data)
    rows = items if full else [dict(type='item_reference', id=r['id']) for r in items]
    sdk.responses.create(model='cpu', input=rows)
print(json.dumps(dict(version=openai.__version__, reads=seen, writes=writes, items=items)))
