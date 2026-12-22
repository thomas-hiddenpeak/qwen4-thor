"""Only local mock transports. Record the projection of the headers we set."""
import asyncio
import importlib
import json
import os
from pathlib import Path
import sys

import openai

http=importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path.cwd()))
sys.path.append(sys.argv[1])
from tools.serve_chat_storage import python_client as reader

validator=reader.stored_messages_validator()
data=json.load(sys.stdin)
ident=data['detail']['id']


async def run(sync,route,fault):
    for name in ('OPENAI_CUSTOM_HEADERS','OPENAI_PROJECT_ID','OPENAI_ORG_ID'):
        os.environ.pop(name,None)
    turn=route=='turn'
    pressure=route!='plain'
    plan=([[200,data['detail']]] if turn else [])+[row for row in data['pages'] if pressure or row[0]==200]
    if not pressure:
        last=plan.pop()[1]
        tail=plan[-1][1]
        plan[-1]=[200,dict(tail,data=tail['data']+last['data'],last_id=last['last_id'],has_more=False)]
    trace,issued=[],[]

    def key():
        issued.append(True)
        return 'rotating-'+str(len(issued))

    async def async_key():
        return key()

    def handle(req):
        i=len(trace)
        assert req.method=='GET' and not req.content and 'idempotency-key' not in req.headers
        assert i<len(plan) and req.headers['x-stainless-retry-count']=='0',(route,fault,i)
        expected='rotating-'+str(i+1) if fault=='dynamic' else 'fixture'
        trace.append([str(req.url),req.headers.get('authorization')=='Bearer '+expected,
                      req.headers.get('openai-organization'),req.headers.get('openai-project'),
                      req.headers.get('x-scope'),req.headers.get('x-late')])
        if i==(int(turn)+1 if fault=='reduce' else 0):
            if fault in ('shared','reduce'):
                transport.headers['x-late']='other'
            if fault in ('settings','dynamic'):
                client.base_url='https://fixture.invalid/other/v1'
                client._custom_headers['x-scope']='other'
                client.organization=client.project='other'
                if fault=='settings':
                    client.api_key='other'
        if fault=='lost' and i==len(plan)-1:
            raise http.ReadError('lost',request=req)
        status,value=plan[i]
        tag='b'*32 if fault=='wrong' and i==len(plan)-1 else data['tag']
        return http.Response(status,headers={'content-type':'application/json','x-q4t-chat-history':tag},
                             content=json.dumps(value,ensure_ascii=False).encode())

    transport=(http.Client if sync else http.AsyncClient)(transport=http.MockTransport(handle),trust_env=False)
    initial=fault=='environment'
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key=(key if sync else async_key) if fault=='dynamic' else 'fixture',
        base_url='https://fixture.invalid/project/v1',max_retries=2 if pressure else 0,http_client=transport,
        **({} if initial else dict(organization='one',project='original',default_headers={'x-scope':'first'})))
    if initial:
        os.environ.update(OPENAI_CUSTOM_HEADERS='X-Late: other',OPENAI_PROJECT_ID='other',OPENAI_ORG_ID='other')
    outcome='ok'
    options=dict(validator=validator,page_size=4,expected_count=6,expected_history_id=data['tag'],
                 shrink_on_pressure=pressure)
    try:
        if turn:
            args=(client,ident,data['body'])
            value=(reader.restore_stored_turn(*args,**options) if sync else
                   await reader.restore_stored_turn_async(*args,**options))
            assert value['history_id']==data['tag']
            value=value['messages']
        else:
            value=(reader.restore_stored_history(client,ident,**options) if sync else
                   await reader.restore_stored_history_async(client,ident,**options))
        assert value==data['body']['messages']
    except openai.APIConnectionError:
        assert fault=='lost'
        outcome='lost'
    except ValueError as error:
        if fault in ('shared','reduce') and 'Shared HTTP headers changed' in str(error):
            outcome='stopped'
        elif fault=='wrong' and 'history changed' in str(error):
            outcome='rejected'
        else:
            raise
    finally:
        client.close() if sync else await client.close()
    return [outcome,trace]


async def suite(sync):
    return {route+'/'+fault:await run(sync,route,fault)
            for route in ('turn','messages','plain')
            for fault in ('control','settings','dynamic','environment','shared','reduce','wrong','lost')
            if route!='plain' or fault!='reduce'}


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(suite(True)),async_=asyncio.run(suite(False)))))
