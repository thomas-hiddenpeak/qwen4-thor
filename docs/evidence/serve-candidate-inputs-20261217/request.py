"""Exercise the SDK's own request encoding and API error decoding in memory."""
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

rows = json.load(sys.stdin)
out = {}
calls = []
missing = []


def dispatch(request):
    assert request.method == 'POST' and request.url.host == 'q4t.invalid'
    assert request.url.path == case['path']
    calls.append(json.loads(request.content))
    return httpx.Response(case['status'], json=case['error'])


with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for name, case in rows.items():
        data = case['body'].copy()
        if name.startswith('chat-'):
            data['extra_body'] = dict(enable_thinking=data.pop('enable_thinking'))
            call = sdk.chat.completions.create
        else:
            call = sdk.completions.create
            if 'prompt' not in data:
                try:
                    call(**data)
                except TypeError as error:
                    assert 'prompt' in str(error) and not calls
                    missing.append(name)
                else:
                    raise AssertionError('Expected SDK to require a prompt argument')
                data['prompt']=None
        try:
            call(**data)
        except openai.APIStatusError as exc:
            assert len(calls) == 1
            out[name] = dict(body=calls.pop(), status=exc.status_code, code=exc.code, param=exc.param)
        else:
            raise AssertionError(name)
print(json.dumps(dict(version='python-'+openai.__version__, cases=out, missing=missing)))
