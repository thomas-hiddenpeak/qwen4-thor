"""In-memory Python SDK attempts. Only record synthetic identity fields."""
import asyncio
import importlib
import json
import os
from pathlib import Path
import sys

import openai

http=importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
modules=Path(sys.argv[1])
sys.path.insert(0,str(modules.resolve()))
if (modules/'stream_client.py').is_file():
    import stream_client as reader

if (modules/'write_client.py').is_file():
    import write_client as writer
if (modules/'eval_client.py').is_file():
    import eval_client as evaluations

config=json.load(sys.stdin)


async def run(sync,op,beta,fault):
    for name in ('OPENAI_ORG_ID','OPENAI_PROJECT_ID','OPENAI_CUSTOM_HEADERS'):
        os.environ.pop(name,None)
    sent=[]
    issued=[]
    suffix='' if sync else '_async'
    rid='resp_a'
    body=dict(input='Q',store=True)
    cursor=reader.ResponseStreamCursor(rid,0) if op!='eval' else None
    lookup=dict(key='chosen',capabilities=config['capabilities'])
    flags=dict(beta=beta,multi_agent=beta)
    route='/responses'+('?beta=true' if beta else '')

    def capture(req):
        assert not sent and req.url.host=='fixture.invalid' and not req.url.fragment
        content=json.loads(req.content) if req.content else None
        sent.append([req.method,req.url.raw_path.decode(),content,
                     req.headers.get_list('idempotency-key'),req.headers.get_list('openai-beta'),
                     req.headers.get_list('x-stainless-retry-count'),
                     req.headers.get('authorization')=='Bearer fixture',
                     req.headers.get('openai-organization'),req.headers.get('openai-project'),
                     req.headers.get('x-scope'),req.headers.get('x-extra')])
        if fault=='lost':
            raise http.ReadError('lost',request=req)
        return http.Response(404,json={'error':{'message':'fixture'}},headers={'x-should-retry':'true'})

    def key():
        issued.append(True)
        if fault=='defaults':
            original._custom_headers['X-Scope']='other'
            original.base_url='https://fixture.invalid/changed/v1'
            original.organization=original.project='other'
        if fault=='transport':
            transport.headers['x-extra']='other'
        return 'fixture'

    async def async_key():
        await asyncio.sleep(0)
        return key()

    transport=(http.Client if sync else http.AsyncClient)(transport=http.MockTransport(capture),trust_env=False)
    auth='fixture' if fault=='static' else key if sync else async_key
    original=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://fixture.invalid/record/v1',api_key=auth,max_retries=2,http_client=transport,
        **({} if fault=='absent' else dict(organization='one',project='original',default_headers={'X-Scope':'first'})))
    if fault=='absent':
        os.environ.update(OPENAI_ORG_ID='other',OPENAI_PROJECT_ID='other')
    if fault=='environment':
        os.environ['OPENAI_CUSTOM_HEADERS']='X-Extra: other'
    reserved={'key':'Idempotency-Key: global','count':'X-Stainless-Retry-Count: 7',
              'beta':'OpenAI-Beta: assistants=v2'}
    if fault in reserved:
        os.environ['OPENAI_CUSTOM_HEADERS']=reserved[fault]
    try:
        if op=='write':
            extra={'Idempotency-Key':'chosen'}
            if beta:
                extra['OpenAI-Beta']='responses_multi_agent=v1'
            call=writer.single_write_client(original).post(route,body=body,cast_to=object,options={'headers':extra})
        elif op=='delete':
            target='/v1/responses/'+rid+('?beta=true' if beta else '')
            call=getattr(writer,'delete_response_once'+suffix)(original,target,multi_agent=beta)
        elif op=='recover':
            call=getattr(reader,'recover_stored_response'+suffix)(original,body,**flags,**lookup)
        elif op=='get':
            call=getattr(reader,'retrieve_stored_response'+suffix)(original,body,response_id=rid,**flags)
        elif op=='cancel':
            call=getattr(reader,'cancel_background_response'+suffix)(
                original,dict(body,background=True),response_id=rid,**flags)
        elif op=='resume':
            call=getattr(reader,'resume_stored_response'+suffix)(
                original,dict(body,stream=True),cursor=cursor,**flags)
        elif op=='stored':
            call=getattr(reader,'recover_stored_write'+suffix)(original,'/v1/conversations',{},**lookup)
        elif op=='eval':
            call=getattr(evaluations,'recover_eval_write'+suffix)(original,'/v1/evals',{},**lookup)
        else:
            raise AssertionError(op)
        if not sync:
            await call
        raise AssertionError('Expected a controlled failure')
    except openai.NotFoundError:
        assert fault!='lost' and sent
        result='404'
    except openai.APIConnectionError:
        assert fault=='lost' and sent
        result='lost'
    except ValueError as exc:
        if fault in reserved:
            assert not sent and ('OpenAI-Beta' if fault=='beta' else 'operation headers') in str(exc)
            result='reserved'
        else:
            assert not sent and fault=='transport' and 'Shared HTTP headers changed' in str(exc),(op,fault,repr(exc))
            result='stopped'
    finally:
        if sync:
            original.close()
        else:
            await original.close()
    assert original.max_retries==2
    if cursor is not None:
        assert cursor.sequence_number==0 and not cursor.terminal
    assert len(issued)==int(fault!='static' and result!='reserved'),(op,fault,issued)
    return [result,sent]


async def suite(sync):
    return {op+('/beta/' if beta else '/ordinary/')+fault:await run(sync,op,beta,fault)
            for op in config['routes'] for beta in ([False] if op in ('eval','stored') else [False,True])
            for fault in config['modes']}


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(suite(True)),async_=asyncio.run(suite(False)))))
