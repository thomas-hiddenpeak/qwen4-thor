"""Observe generated methods with HTTPX dispatch confined to memory."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
guarded = sys.argv[2]!='base'
if guarded:
    from write_client import single_write_client

other = '/gateway/v1/files/unrelated'
base = 'https://q4t.invalid/gateway/v1'
cases = {
    'receipt': lambda c:c.files.create(purpose='user_data', file=('release.txt',b'rev794','text/plain'),
                                        extra_headers={'Idempotency-Key':'example'},
                                        extra_query={'q4t_replay_only':'true'}),
    'create': lambda c:c.containers.create(name='records'),
    'copy': lambda c:c.containers.files.create('cntr_1',file=('release.txt',b'rev794','text/plain')),
    'delete': lambda c:c.files.delete('file_1'),
    'update': lambda c:c.vector_stores.update('vs_1',name='records'),
    'chat': lambda c:c.chat.completions.create(
        model='q4t',messages=[{'role':'user','content':'revision'}]),
    'generic': lambda c:c.post('/agents/sessions',body={'agent':'agent_1'},cast_to=object),
}


if sys.argv[2]=='batch':
    original = dict(input_file_id='file_1',endpoint='/v1/chat/completions',completion_window='24h')
    cases = {'batch':lambda c:c.batches.create(**original, extra_headers={'Idempotency-Key':'example'},
                                               extra_body={'q4t_replay_only':True})}


async def exercise(sync):
    results = []
    sent = []

    def dispatch(request):
        assert request.url.host=='q4t.invalid'
        path = request.url.raw_path.decode()
        count = request.headers.get('x-stainless-retry-count')
        sent.append([request.method,path,count])
        assert len(sent)<=2 and (len(sent)==1 or path==other)
        if len(sent)==1:
            if kind=='batch':
                assert request.headers['idempotency-key']=='example'
                assert json.loads(request.content)==dict(original,q4t_replay_only=True)
            if kind=='receipt':
                assert request.headers['idempotency-key']=='example'
                assert request.url.query==b'q4t_replay_only=true'
            if kind in ('copy','receipt'):
                assert b'release.txt' in request.content and b'rev794' in request.content
            elif request.method=='POST':
                assert isinstance(json.loads(request.content),dict)
            if scenario=='lost':
                raise httpx.ReadError('lost response', request=request)
            if scenario!=200:
                return httpx.Response(scenario, json={'error':{'code':'test'}},
                                      headers={'location':other,'x-should-retry':'true'})
        return httpx.Response(200,json={'id':'retained','deleted':True})

    cls = httpx.Client if sync else httpx.AsyncClient
    http = cls(transport=httpx.MockTransport(dispatch),follow_redirects=True,trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url=base,max_retries=2,http_client=http)
    original_request = client.request
    try:
        for kind,call in cases.items():
            if not guarded and kind=='receipt':
                continue
            for scenario in ([200,301,302,303,307,308,429,503,'lost'] if guarded else [307,308]):
                sent.clear()
                scoped = single_write_client(client) if guarded else client.with_options(max_retries=0)
                if guarded:
                    for clone in (scoped.copy,scoped.with_options):
                        try:
                            clone(max_retries=2)
                            raise AssertionError('unguarded clone')
                        except ValueError as exc:
                            assert 'Configure options' in str(exc)
                    assert not sent
                try:
                    result = call(scoped)
                    if not sync:
                        result = await result
                    assert (result['id'] if isinstance(result,dict) else result.id)=='retained'
                    outcome = 'ok'
                except openai.APIStatusError as exc:
                    outcome = exc.status_code
                except openai.APIConnectionError:
                    outcome = 'network'
                twice = False
                if guarded:
                    try:
                        reply = scoped.files.delete('second')
                        if not sync:
                            await reply
                    except ValueError as exc:
                        assert 'already used' in str(exc)
                        twice = True
                assert client.request==original_request and client.max_retries==2 and http.follow_redirects
                results.append([kind,scenario,outcome,list(sent),twice])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__,sync=await exercise(True),
                          async_=await exercise(False))))


asyncio.run(main())
