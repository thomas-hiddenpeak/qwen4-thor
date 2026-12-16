"""Replay the native HTTP errors offline with one SDK retry available."""
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

cases = json.load(sys.stdin)
outcomes = []
def send(request):
    assert request.method == 'POST' and str(request.url) == 'https://q4t.invalid/v1/chat/completions'
    req = json.loads(request.content)
    assert req['store'] and req['stream'] == case['stream']
    attempts.append(request.headers.get('x-stainless-retry-count'))
    return httpx.Response(case['status'], headers=case['headers'], content=case['body'].encode())

with openai.OpenAI(max_retries=1, api_key='fixture', base_url='https://q4t.invalid/v1',
                   http_client=httpx.Client(transport=httpx.MockTransport(send))) as client:
    for case in cases:
        attempts = []
        try:
            client.chat.completions.create(model='q4t', store=True, stream=case['stream'],
                messages=[dict(role='user', content='test')])
        except openai.APIStatusError as exc:
            outcomes.append(dict(name=case['name'], attempts=attempts, status=exc.status_code,
                code=exc.code, param=exc.param, retry=exc.response.headers.get('x-should-retry')))
        else:
            raise AssertionError('Accepted an error response')
print(json.dumps(dict(sdk='python-'+openai.__version__,outcomes=outcomes)))
