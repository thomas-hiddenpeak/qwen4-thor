"""Record the project, selected SDK key and cursor for each list GET."""
import asyncio
import importlib
import json
import os
from pathlib import Path
import sys

import openai

http=importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path.cwd()))
from tools.serve_responses import files_client as files, write_client as api

data=json.load(sys.stdin)


async def exercise(sync,route,case):
    os.environ.pop('OPENAI_CUSTOM_HEADERS',None)
    trace,seen,issued=[],[],[]
    row=data[route]
    fault=case.removeprefix('reduce-')

    def provider():
        issued.append(1)
        return 'value-'+str(len(issued))

    async def async_provider():
        return provider()

    def handle(req):
        number=len(trace)+1
        assert req.method=='GET' and not req.content and 'idempotency-key' not in req.headers
        assert number<=len(row['plan']) and req.headers['x-stainless-retry-count']=='0'
        expected='value-'+str(number) if fault=='dynamic' else 'fixture'
        trace.append([req.url.host,req.url.raw_path.decode(),req.headers['authorization']=='Bearer '+expected,
                      req.headers['openai-project'],req.headers['openai-organization'],
                      req.headers['x-scope'],req.headers.get('x-late')])
        if number==(2 if case.startswith('reduce-') else 1):
            if fault in ('key','all'):
                client.api_key='other'
            if fault in ('base','all','dynamic'):
                client.base_url='https://other.invalid/next/v1'
            if fault in ('owner','all'):
                client.project=client.organization='other'
            if fault in ('headers','all'):
                client._custom_headers['x-scope']='other'
            if fault=='environment':
                os.environ['OPENAI_CUSTOM_HEADERS']='X-Late: other'
            if fault=='transport':
                transport.headers['x-late']='other'
        if number==2 and fault=='lost':
            raise http.ReadError('lost',request=req)
        code,body,*_=row['plan'][number-1]
        return http.Response(code,headers={'content-type':'application/json','x-should-retry':'true'},
                             stream=http.ByteStream(body.encode()))

    transport=(http.Client if sync else http.AsyncClient)(transport=http.MockTransport(handle),trust_env=False)
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key=(provider if sync else async_provider) if fault=='dynamic' else 'fixture',
        base_url='https://q4t.invalid/record/v1',project='original',organization='one',
        default_headers={'x-scope':'first'},max_retries=2,http_client=transport)
    if fault=='initial':
        os.environ['OPENAI_CUSTOM_HEADERS']='X-Late: other'
    status='ok'
    try:
        if route=='container':
            result=(api.read_container_visibility(client,row['key']) if sync else
                    await api.read_container_visibility_async(client,row['key']))
            assert result==row['expected']
            seen.append(result['id'])
        elif sync:
            for page in files.iter_file_pages(client,**row['query']):
                seen.append(page['last_id'])
        else:
            async for page in files.iter_file_pages_async(client,**row['query']):
                seen.append(page['last_id'])
    except openai.APIConnectionError:
        assert fault=='lost'
        status='lost'
    except ValueError as error:
        if fault!='transport' or 'Shared HTTP headers changed' not in str(error):
            raise
        status='stopped'
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return [status,seen,trace]


async def run(sync):
    cases=data['shared']+data['python']
    extra=data['reduce']+data['extra_python']
    return {route+'/'+case:await exercise(sync,route,case)
            for route in ('container','files') for case in cases+(extra if route=='files' else [])}


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
