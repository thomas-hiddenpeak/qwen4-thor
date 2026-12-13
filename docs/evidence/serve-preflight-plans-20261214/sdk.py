"""Read actual HTTP responses through a pinned official SDK's custom route."""
import gzip
import json
from pathlib import Path
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

HERE = Path(__file__).resolve().parent


def capture(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def cases():
    old = capture('../serve-chat-audio-cache-20261214/http.json.gz')['preflight']
    return [dict(old, path=old['path'].removeprefix('/v1'), status=old['http']), *capture('audio-http.json.gz'), *capture('combined-http.json.gz')]


def main():
    results = []
    for row in cases():
        calls = []
        def reply(request):
            assert request.method == 'POST' and request.url.path == '/v1' + row['path']
            assert json.loads(request.content) == row['request']
            calls.append(request.url.path)
            return httpx.Response(row['status'], content=row['response'].encode(), headers={'Content-Type': 'application/json'})
        with openai.OpenAI(api_key='fixture', base_url='http://fixture.invalid/v1', max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
            raw = json.loads(row['response'])
            if row['status'] == 200:
                if row['path'] == '/chat/preflight':
                    value = sdk.post(row['path'], body=row['request'], cast_to=object)
                    assert value == raw
                    outcome = value['object']
                else:
                    request = dict(row['request'])
                    extra = {'enable_thinking': request.pop('enable_thinking')}
                    value = sdk.chat.completions.create(**request, extra_body=extra)
                    assert value.model == raw['model'] and value.choices[0].message.content == '交易'
                    outcome = value.choices[0].message.content
            else:
                try:
                    sdk.post(row['path'], body=row['request'], cast_to=object)
                except openai.APIStatusError as error:
                    assert error.status_code == row['status'] and error.response.json() == raw
                    outcome = raw['error']['code']
                else:
                    raise AssertionError('SDK accepted an HTTP failure')
            assert len(calls) == 1
            results.append([row['status'], outcome])
    print(json.dumps(dict(sdk='python-' + openai.__version__, results=results), ensure_ascii=False))


if __name__ == '__main__':
    main()
