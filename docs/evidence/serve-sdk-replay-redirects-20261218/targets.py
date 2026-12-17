"""SDK redirect tests. HTTPX only dispatches to this in-memory handler."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
fixture = json.load(sys.stdin)
if fixture.get('evals'):
    import eval_client as reader
else:
    import stream_client as reader
sent, results = [], []
other = '/gateway/v1/responses/resp_other/cancel'


def send(request):
    assert request.url.host == 'q4t.invalid'
    assert request.headers['x-stainless-retry-count'] == '0'
    sent.append([request.method, request.url.raw_path.decode()])
    if len(sent)==1:
        if 'target' in row or row['name'] in ('recover', 'stream'):
            assert request.headers['idempotency-key']==row.get('key', 'test-recovery')
            assert json.loads(request.content)==dict(row['body'], q4t_replay_only=True)
        else:
            assert not request.content
        if status:
            return httpx.Response(status, headers={'location':other, 'x-should-retry':'true'})
    else:
        assert status and len(sent)==2 and sent[1][1]==other
    if 'target' in row:
        return httpx.Response(200, json=row['reply'])
    mime = 'text/event-stream' if row['name']=='stream' else 'application/json'
    return httpx.Response(200, content=row['raw'].encode(), headers={'content-type': mime})


async def check(client, mode):
    global row, status
    original = client.request
    http = client._client
    for status in (0,301,302,303,307,308):
        for row in fixture['rows']:
            name = row['name']
            sent.clear()
            args = [client]
            if 'target' in row:
                func = 'recover_eval_write' if fixture.get('evals') else 'recover_stored_write'
                args.append(row['target'])
                options = dict(key=row['key'], capabilities=fixture['writes'])
            elif name in ('recover', 'stream'):
                func = 'recover_stored_response'
                options = dict(key='test-recovery', capabilities=fixture['capabilities'])
            else:
                func = 'cancel_background_response' if name=='cancel' else 'retrieve_stored_response'
                options = dict(response_id=row['response_id'])
                if name=='project':
                    options['retrieval_include']=['file_search_call.results','web_search_call.results']
            try:
                call = getattr(reader, func+('_async' if mode=='async' else ''))
                result = call(*args, row['body'], **options)
                if mode=='async':
                    result = await result
                if fixture.get('evals'):
                    assert result.to_dict()==row['reply']
                elif 'target' in row:
                    assert result==row['reply']
                else:
                    assert result.id==row['response_id'] and result.output_text.strip()=='42'
                outcome = 'accepted'
            except openai.APIStatusError as error:
                assert status and error.status_code==status
                outcome = 'redirect_error'
            assert client.max_retries==2 and http.follow_redirects and client.request==original
            assert client._client is http
            results.append([mode, status, name, outcome, sent.copy()])


async def main():
    args = dict(api_key='fixture', max_retries=2, base_url='https://q4t.invalid/gateway/v1')
    def opts():
        return dict(transport=httpx.MockTransport(send), follow_redirects=True)
    with openai.OpenAI(http_client=httpx.Client(**opts()), **args) as client:
        await check(client, 'sync')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(**opts()), **args) as client:
        await check(client, 'async')
    print(json.dumps({'python-'+openai.__version__:results}))


asyncio.run(main())
