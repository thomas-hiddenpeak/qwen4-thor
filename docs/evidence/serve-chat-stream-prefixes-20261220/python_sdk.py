"""Decode both sides with one installed SDK. No network and no retry."""
import json
import sys

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx


def respond(request):
    assert request.method == 'POST' and str(request.url) == 'https://q4t.invalid/v1/chat/completions'
    assert request.headers['idempotency-key'] == pair['key']
    assert json.loads(request.content) == expected
    sent.append(1)
    return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=wire.encode())


counts = {}
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
    for name, pair in json.load(sys.stdin).items():
        counts[name] = []
        for side in ('original', 'replay'):
            wire, sent = pair[side], []
            expected = dict(pair['body'])
            if side == 'replay':
                expected['q4t_replay_only'] = True
            args = dict(pair['body'])
            extra = {k: args.pop(k) for k in ('enable_thinking', 'chat_template_kwargs') if k in args}
            if side == 'replay':
                extra['q4t_replay_only'] = True
            with sdk.chat.completions.create(**args, extra_body=extra,
                                             extra_headers={'Idempotency-Key': pair['key']}) as stream:
                decoded = [event.model_dump(exclude_unset=True) for event in stream]
            assert sent == [1]
            assert decoded == [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: {')], (name, side)
            counts[name].append(len(decoded))
print(json.dumps(dict(version=openai.__version__, events=counts)))
