"""Exercise late query changes using each SDK's supported key provider and mock transport."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

root = Path.cwd()
sys.path.insert(0,str(root))
# Use the extracted reader in the source helper that imports it too.
sys.path.insert(0,sys.argv[1])
import write_client as writer
import stream_client as reader
import eval_client as evaluations
sys.modules['tools.serve_responses.stream_client'] = reader
import files_client as files
assert files._recovery_client is reader._recovery_client

data = json.load(sys.stdin)


async def run(sync):
    result = {}
    suffix = '' if sync else '_async'
    def capture(req):
        assert req.url.host=='fixture.invalid'
        body = json.loads(req.content) if req.content else {}
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get_list('openai-beta'),
                     req.headers.get_list('idempotency-key'),req.headers.get_list('x-stainless-retry-count'),
                     body.get('q4t_replay_only')])
        if mode=='lost':
            raise httpx.ReadError('dropped',request=req)
        return httpx.Response(404,json={'error':{'message':'fixture'}})

    def auth():
        if mode=='late':
            transport.params = extra
        return 'fixture'

    async def async_auth():
        await asyncio.sleep(0)
        return auth()

    for row in data['rows']:
        action,beta,multi = row
        label = action+('/beta' if beta else '/ordinary')+('/multi' if multi else '/plain')
        extra = {'include[]':'reasoning.encrypted_content'} if beta else {'beta':'true'}
        for mode in ('clean','lost','pre','late'):
            sent = []
            transport = (httpx.Client if sync else httpx.AsyncClient)(
                transport=httpx.MockTransport(capture),trust_env=False,params=extra if mode=='pre' else {})
            client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
                http_client=transport,base_url='https://fixture.invalid/gateway/v1',
                api_key=auth if sync else async_auth,max_retries=2)
            lookup = dict(key='chosen',capabilities=data['capabilities'])
            selectors = dict(beta=beta,multi_agent=multi)
            body = dict(input='Q',store=True)
            rid = 'resp_a'
            target = '/v1/responses/'+rid+('?beta=true' if beta else '')
            cursor = reader.ResponseStreamCursor(rid,0)
            try:
                if action=='delete':
                    call = getattr(writer,'delete_response_once'+suffix)(client,target,multi_agent=multi)
                elif action=='get':
                    call = getattr(reader,'retrieve_stored_response'+suffix)(client,body,response_id=rid,
                        retrieval_include=data['include'],**selectors)
                elif action=='recover':
                    call = getattr(reader,'recover_stored_response'+suffix)(client,body,**selectors,**lookup)
                elif action=='cancel':
                    call = getattr(reader,'cancel_background_response'+suffix)(
                        client,dict(body,background=True),response_id=rid,**selectors)
                elif action=='resume':
                    call = getattr(reader,'resume_stored_response'+suffix)(
                        client,dict(body,stream=True),cursor=cursor,**selectors)
                elif action=='eval':
                    call = getattr(evaluations,'recover_eval_write'+suffix)(client,'/v1/evals',{},**lookup)
                elif action=='stored':
                    call = getattr(reader,'recover_stored_write'+suffix)(client,'/v1/conversations',{},**lookup)
                elif action=='files':
                    page = getattr(files,'iter_file_pages'+suffix)(client,limit=4,after='file_a')
                    call = next(page) if sync else anext(page)
                else:
                    raise AssertionError(action)
                if not sync:
                    await call
                raise AssertionError('Expected a controlled error')
            except openai.NotFoundError:
                assert len(sent)==1 and mode!='lost'
                status = '404'
            except openai.APIConnectionError:
                assert mode=='lost' and len(sent)==1
                status = 'lost'
            except ValueError as error:
                assert not sent and 'query' in str(error).lower(),(label,mode,repr(error))
                status = 'blocked'
            finally:
                if sync:
                    client.close()
                else:
                    await client.close()
            assert cursor.sequence_number==0 and client.max_retries==2
            assert dict(transport.params)==(extra if mode in ('pre','late') else {})
            result[label+'/'+mode] = [status,sent]
    return result


async def main():
    print(json.dumps(dict(version=openai.__version__,sync=await run(True),async_=await run(False))))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    asyncio.run(main())
