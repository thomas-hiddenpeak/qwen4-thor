"""Drive the Python SDK messages endpoint and re-submit restored inputs in memory."""
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.examples.chat_client import restore_stored_messages, make_request


def capture(request):
    url = urlsplit(str(request.url))
    assert url.scheme == 'https' and url.netloc == 'q4t.invalid'
    if request.method == 'GET':
        assert url.path == '/v1/chat/completions/' + key + '/messages'
        i = len(gets)
        assert i < len(pages)
        expected = dict(order=['asc'], limit=['100'])
        if i:
            expected['after'] = [pages[i-1]['last_id']]
        assert parse_qs(url.query) == expected
        gets.append(url.query)
        return httpx.Response(200, json=pages[i])
    assert request.method == 'POST' and url.path == '/v1/chat/completions'
    posts.append(json.loads(request.content))
    return httpx.Response(400, json={'error': {'message': 'capture only'}})


def read():
    after = {}
    for _ in range(len(pages)):
        response = sdk.chat.completions.messages.with_raw_response.list(
            key, order='asc', limit=100, **after).http_response
        assert response.status_code == 200
        value = response.json()
        yield value
        if not value['has_more']:
            return
        after = {'after': value['last_id']}


rows = {}
with openai.OpenAI(api_key='capture', base_url='https://q4t.invalid/v1', max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(capture), trust_env=False)) as sdk:
    for name, case in json.load(sys.stdin).items():
        if case['expected'] is None:
            continue
        key, pages = case['key'], case['pages']
        gets, posts = [], []
        messages = restore_stored_messages(key, read(), expected_count=case['count'])
        assert messages == case['expected']
        request = make_request(messages, [])
        try:
            sdk.chat.completions.create(model=request['model'], messages=request['messages'])
        except openai.BadRequestError as error:
            assert error.status_code == 400
        else:
            raise AssertionError('unexpected network success')
        assert len(gets) == len(pages) and len(posts) == 1
        rows[name] = dict(gets=gets, sent=posts[0])
print(json.dumps(dict(version='python-' + openai.__version__, rows=rows)))
