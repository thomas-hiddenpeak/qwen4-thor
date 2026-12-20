"""Exercise one Python SDK mode on the isolated Files TLS fixture."""
import asyncio
import importlib
import inspect
import json
from pathlib import Path
import ssl
import sys

import openai
http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path.cwd()/'tools/serve_responses'))
import write_client as writer

cfg = json.load(sys.stdin)
sync = cfg['mode']=='sync'
events = []


def record(response):
    req = response.request
    body = response.json()
    code = body.get('error',{}).get('code')
    events.append([req.method,req.url.raw_path.decode(),req.headers['idempotency-key'],
                   req.headers['x-stainless-retry-count'],response.status_code,code or body['id'],
                   response.headers.get('x-should-retry')])
    if not req.url.query and response.status_code==200:
        raise http.ReadError('Drop one committed reply',request=req)


def observe(response):
    response.read()
    record(response)


async def observe_async(response):
    await response.aread()
    record(response)


async def invoke(api, name, data, **opts):
    fn = getattr(writer,name+('' if sync else '_async'))
    result = fn(api,data,**opts)
    return await result if inspect.isawaitable(result) else result


async def main():
    ca = ssl.create_default_context(cafile=cfg['ca'])
    transport = (openai.DefaultHttpxClient if sync else openai.DefaultAsyncHttpxClient)(
        verify=ca,trust_env=False,event_hooks={'response':[observe if sync else observe_async]})
    api = (openai.OpenAI if sync else openai.AsyncOpenAI)(base_url=cfg['url'],api_key=cfg['owner'],
        http_client=transport,max_retries=2,timeout=6)
    try:
        payload = bytes.fromhex(cfg['hex'])
        file = dict(filename='answer.txt',mime_type='text/plain',purpose='user_data',data=payload)
        for create, lookup, data, opts in [
            ('create_file_once','recover_file_write',file,{}),
            ('add_upload_part_once','recover_upload_part',payload,dict(upload_id=cfg['upload']))]:
            key = cfg['tag']+'-'+create
            opts['capabilities'] = cfg['caps']
            try:
                await invoke(api,lookup,data,key=key+'-missing',**opts)
                raise AssertionError('Unexpected receipt')
            except openai.APIStatusError as error:
                assert error.status_code==409 and error.code=='stored_write_outcome_unknown'
            try:
                await invoke(api,create,data,key=key,**opts)
                raise AssertionError('Expected dropped response')
            except openai.APIConnectionError:
                pass
            restored = await invoke(api,lookup,data,key=key,**opts)
            assert restored['id']==events[-2][5]==events[-1][5]
        print(json.dumps(dict(version=openai.__version__,events=events)))
    finally:
        if sync:
            api.close()
        else:
            await api.close()


asyncio.run(main())
