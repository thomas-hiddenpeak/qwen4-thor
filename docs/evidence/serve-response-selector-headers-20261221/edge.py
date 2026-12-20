"""Confirm canonical routes, mappings, and changes while awaiting credentials."""
import asyncio
from email.message import Message
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import stream_client as reader
import write_client as writer


async def check():
    records = {}
    header = {'OpenAI-Beta':'responses_multi_agent=v1'}
    body = dict(input='Q',background=True)
    rid = 'resp_a'
    modes = ['dot','prefix','message']
    if openai.__version__=='3.55.1':
        modes.extend(['key-provider','http-provider'])
    for mode in modes:
        for action in ['create','cancel','delete'] if mode in ('dot','prefix') else ['retrieve','cancel','delete','items']:
            sent = []
            base = 'https://fixture.invalid' + ('' if mode=='prefix' else '/v1')
            suffix = '/responses' + {'create':'','cancel':'/resp_a/cancel','delete':'/resp_a',
                                     'retrieve':'/resp_a','items':'/resp_a/input_items'}[action]
            method = 'DELETE' if action=='delete' else 'GET' if action in ('retrieve','items') else 'POST'

            def handle(req):
                assert req.url.host=='fixture.invalid' and req.url.path=='/v1'+suffix and req.method==method
                sent.append(req.headers.get_list('openai-beta'))
                return httpx.Response(404,json={'error': {'message':'fixture'}})

            defaults = Message() if mode=='message' else {'X-Project':'original'}
            transport = httpx.AsyncClient(transport=httpx.MockTransport(handle),trust_env=False)
            calls = []

            async def key():
                await asyncio.sleep(0)
                calls.append('resolved')
                (defaults if mode=='key-provider' else transport.headers).update(header)
                return 'fixture'

            dynamic = mode.endswith('provider')
            if not dynamic:
                defaults['OpenAI-Beta'] = header['OpenAI-Beta']
            async with openai.AsyncOpenAI(base_url=base, api_key=key if dynamic else 'fixture',
                                         default_headers=defaults,http_client=transport) as client:
                try:
                    if mode in ('dot','prefix'):
                        view = writer.single_write_client(client)
                        path = ('/.' if mode=='dot' else '/v1') + suffix
                        if action=='delete':
                            await view.delete(path,cast_to=object)
                        else:
                            await view.post(path,cast_to=object,body={})
                    elif action=='retrieve':
                        await reader.retrieve_stored_response_async(client,body,response_id=rid,beta=True)
                    elif action=='cancel':
                        await reader.cancel_background_response_async(client,body,response_id=rid,beta=True)
                    elif action=='delete':
                        await writer.delete_response_once_async(client,'/v1/responses/resp_a?beta=true')
                    else:
                        await writer.read_response_input_page_async(client,rid,beta=True)
                    raise AssertionError('Expected selector conflict or fixture 404')
                except openai.NotFoundError:
                    assert len(sent)==1
                except ValueError as error:
                    assert 'OpenAI-Beta' in str(error) and not sent, error
            assert len(calls)==int(dynamic), (mode,action,calls)
            records[mode+'/'+action] = sent
    return records


print(json.dumps(asyncio.run(check())))
