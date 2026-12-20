"""Observe default and per-operation headers, on the supported Python transports."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import eval_client as evaluations
import stream_client as reader
import write_client as writer

data = json.load(sys.stdin)


async def run(sync):
    result = {}
    suffix = '' if sync else '_async'

    def capture(req):
        assert req.url.host=='fixture.invalid' and req.headers.get('x-project')=='original'
        body = json.loads(req.content) if req.content else {}
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get_list('idempotency-key'),
                     req.headers.get_list('x-stainless-retry-count'),body.get('q4t_replay_only')])
        if row['lost']:
            raise httpx.ReadError('dropped',request=req)
        return httpx.Response(404,json={'error':{'message':'fixture'}})

    for mode in ('clean','sdk-key','sdk-count','transport-key','transport-count'):
        header = {} if mode=='clean' else ({'idempotency-key':'global'} if mode.endswith('-key') else
                                          {'X-Stainless-Retry-Count':'7'})
        transport = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(capture),trust_env=False,
            headers=header if mode.startswith('transport-') else {})
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            http_client=transport,base_url='https://fixture.invalid/gateway/v1',api_key='fixture',max_retries=2,
            default_headers={'X-Project':'original',**(header if mode.startswith('sdk-') else {})})
        try:
            for row in data['rows']:
                action,body,target,sent = row['action'],row['body'],row['target'],[]
                lookup = dict(key='chosen',capabilities=data['capabilities'])
                try:
                    if row['write']:
                        view = writer.single_write_client(client)
                        if action=='delete':
                            call = view.delete(target,cast_to=object)
                        else:
                            headers = {'Idempotency-Key':'chosen'} if row['keyed'] else {}
                            call = view.post(target,body=body,cast_to=object,options={'headers':headers})
                    elif action.startswith('recover'):
                        call = getattr(reader,'recover_stored_response'+suffix)(client,body,beta=row['beta'],**lookup)
                    elif action.startswith('cancel'):
                        call = getattr(reader,'cancel_background_response'+suffix)(
                            client,body,response_id='resp_a',beta=row['beta'])
                    elif action in ('stored','update'):
                        call = getattr(reader,'recover_stored_write'+suffix)(client,'/v1'+target,body,**lookup)
                    elif action=='batch':
                        call = getattr(writer,'recover_batch_write'+suffix)(client,body,**lookup)
                    elif action=='upload':
                        call = getattr(writer,'recover_upload_write'+suffix)(client,body,upload_id=None,**lookup)
                    else:
                        assert action=='eval'
                        call = getattr(evaluations,'recover_eval_write'+suffix)(client,'/v1/evals',body,**lookup)
                    if not sync:
                        await call
                    raise AssertionError('Expected a controlled error')
                except openai.NotFoundError:
                    assert not row['lost'] and len(sent)==1
                except openai.APIConnectionError:
                    assert row['lost'] and len(sent)==1
                except ValueError as error:
                    assert not sent and 'operation header' in str(error), (row['name'], repr(error))
                assert client.max_retries==2
                if header:
                    defaults = transport.headers if mode.startswith('transport-') else client._custom_headers
                    assert all(defaults[k]==v for k,v in header.items())
                result[mode+'/'+row['name']] = sent
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return result


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
