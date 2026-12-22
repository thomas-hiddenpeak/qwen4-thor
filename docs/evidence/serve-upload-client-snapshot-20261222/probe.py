"""Trace the two requests through an in-memory SDK transport."""
import asyncio
import base64
import importlib
import json
from pathlib import Path
import sys
import openai
import os

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path.cwd()))
from tools.serve_responses import write_client as api, batch_results as batches

data = json.load(sys.stdin)
upload = data['original']


async def verify(sync,case):
    trace = []
    for name in ('OPENAI_CUSTOM_HEADERS','OPENAI_PROJECT_ID','OPENAI_ORG_ID'):
        os.environ.pop(name,None)
    batch = case.startswith('batch-')
    fault = case.removeprefix('batch-')
    job, files = data['job'], data['files']
    issued = []
    def provider():
        issued.append(1)
        return f'issued-{len(issued)}'
    async def async_provider():
        return provider()
    def handle(req):
        number = len(trace)+1
        expected = f'issued-{number}' if fault=='dynamic' else 'fixture'
        trace.append([req.method,req.url.host,req.url.raw_path.decode(),
                      req.headers.get('authorization')=='Bearer '+expected,req.headers.get('x-scope'),
                      req.headers.get('idempotency-key'),json.loads(req.content) if req.content else None,
                      req.headers.get('openai-project'),req.headers.get('openai-organization'),
                      req.headers.get('x-scope-extra')])
        if fault.startswith('env') and number==(4 if fault.endswith('last') else 1):
            os.environ['OPENAI_CUSTOM_HEADERS']='X-Scope-Extra: next'
            os.environ['OPENAI_PROJECT_ID']=os.environ['OPENAI_ORG_ID']='next'
        if number==(4 if fault=='second' else 1):
            if fault in ('key','all','second','first'):
                client.api_key = 'other'
            if fault in ('base','all','second','first','dynamic'):
                client.base_url = 'https://other.invalid/next/v1'
            if fault in ('header','all','second','first'):
                defaults['x-scope'] = 'next'
                client._custom_headers['x-scope'] = 'next'
            if fault in ('owner','all','second','first'):
                client.project = client.organization = 'next'
            if fault=='transport':
                transport.headers['x-scope-extra'] = 'next'
        if number==1:
            return http.Response(200,json=job if batch else upload)
        if batch and number<=3:
            return http.Response(200,json=files[number-2]['file'])
        assert number<=(5 if batch else 2) and req.headers.get('accept-encoding')=='identity'
        raw = base64.b64decode(files[number-4]['data'] if batch else data['data'])
        return http.Response(200,headers={'content-type':'application/octet-stream',
                             'content-length':str(len(raw))},stream=http.ByteStream(raw))

    defaults = {'x-scope':'original'}
    transport = (http.Client if sync else http.AsyncClient)(
        transport=http.MockTransport(handle),trust_env=False,follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key=(provider if sync else async_provider) if fault=='dynamic' else 'fixture',
        project=None if fault.startswith('env') else 'one',organization=None if fault.startswith('env') else 'original',base_url='https://fixture.invalid/record/v1',default_headers=defaults,
        http_client=transport,max_retries=2)
    opts = dict(key='receipt',upload_id=upload['id'],file_id=upload['file']['id'],
                sha256=data['digest'],capabilities=data['caps'])
    status = 'ok'
    try:
        if batch:
            plan = dict(input_bytes=base64.b64decode(data['input']),input_sha256=data['input_sha256'],
                        batch_id=job['id'],max_bytes=data['max_bytes'],file_digests=(
                            'from_origin' if fault=='first' else data['digests']))
            value = (batches.read_batch_results(client,data['batch_request'],**plan) if sync else
                     await batches.read_batch_results_async(client,data['batch_request'],**plan))
            assert [x['status_code'] for x in value['rows']]==[200,502]
            assert {x['file']['id']:x['sha256'] for x in value['files']}==data['digests']
        else:
            value = (api.verify_completed_upload(client,data['request'],**opts) if sync else
                     await api.verify_completed_upload_async(client,data['request'],**opts))
            assert value==dict(upload=upload,content=dict(bytes=upload['bytes'],sha256=opts['sha256'],
                                                         file_id=opts['file_id']))
    except ValueError as error:
        if fault!='transport' or str(error)!='Shared HTTP headers changed during file verification':
            raise
        status = 'stopped'
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    assert not issued or len(issued)==len(trace)
    return status,trace


async def run(sync):
    return {case:await verify(sync,case) for case in data['cases']+['transport','batch-transport']}


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
