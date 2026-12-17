"""A 409 on the keyed POST must reach the caller without an SDK retry."""
import json
import ssl
import sys

import openai

data = json.load(sys.stdin)
events = []


def observe(response):
    request = response.request
    events.append(dict(path=request.url.path, status=response.status_code,
                       retry=request.headers['X-Stainless-Retry-Count'],
                       should_retry=response.headers.get('X-Should-Retry')))


opts = dict(extra_headers={'Idempotency-Key': 'original'})
context = ssl.create_default_context(cafile=data['ca'])
transport = openai.DefaultHttpxClient(verify=context, trust_env=False, event_hooks={'response': [observe]})
with openai.OpenAI(base_url=data['url'], api_key=data['owner'], http_client=transport,
                   max_retries=2, timeout=8) as client:
    for call in (
        lambda: client.files.create(purpose='user_data', file=('a.txt', b'xxx', 'text/plain'), **opts),
        lambda: client.uploads.create(bytes=4, filename='a.txt', purpose='user_data', mime_type='text/plain', **opts),
        lambda: client.uploads.parts.create(data['id'], data=b'xxx', **opts),
        lambda: client.files.create(purpose='user_data', file=('a.txt', b'xxx', 'text/plain'),
                                    extra_headers={'Idempotency-Key': 'missing'},
                                    extra_query={'q4t_replay_only': 'true'}),
    ):
        try:
            call()
            raise AssertionError('Unexpected new resource')
        except openai.APIStatusError as error:
            assert error.status_code == 409
            events[-1]['error'] = error.response.json()['error']['code']
assert len(events) == 4
print(json.dumps(dict(version=openai.__version__, events=events)))
