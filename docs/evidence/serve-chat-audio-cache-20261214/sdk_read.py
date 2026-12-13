"""Replay a real answer and the next request with the selected official Python SDK."""
import gzip
import io
import json
from pathlib import Path
import sys

import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'tools/examples'))
import chat_client


def main():
    capture = json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes()))
    wire = json.loads(capture['write']['response'])
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=wire)

    with openai.OpenAI(api_key='fixture', base_url='http://fixture.invalid/v1', max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
        user = {'role': 'user', 'content': '录音中的业务是什么？'}
        answer = sdk.chat.completions.create(model=wire['model'], messages=[user])
        sdk_message = answer.choices[0].message.model_dump()
        assert 'tool_calls' in sdk_message and sdk_message['tool_calls'] is None
        variant = json.loads(capture['write']['response'])
        variant['choices'][0]['message']['tool_calls'] = sdk_message['tool_calls']
        parsed = chat_client.read_json(io.BytesIO(json.dumps(variant).encode()))
        assert parsed.message['tool_calls'] is None
        history = chat_client.append_final([user], parsed)
        sdk.chat.completions.create(model=wire['model'], messages=history + [user])
        assert len(sent) == 2 and sent[1]['messages'][1] == wire['choices'][0]['message']
        print(json.dumps(dict(sdk='python-' + openai.__version__, source=wire['id'],
                              content=answer.choices[0].message.content, exposed_null=True,
                              next_omits=True, transport='recorded HTTP via SDK')))


if __name__ == '__main__':
    main()
