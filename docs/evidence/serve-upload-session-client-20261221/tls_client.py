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
    assert response.status_code==200, (response.status_code, body.get('error'))
    creation = req.url.path.endswith('/uploads')
    if creation or req.url.path.endswith('/complete'):
        data = json.loads(req.content)
        expected = cfg['spec'] if creation else {'part_ids':[events[7][4],events[6][4]]}
        if creation and len(events) in (3,5,9):
            expected = dict(expected,q4t_replay_only=True)
        assert data==expected, data
    drop = len(events) in (4,8)
    events.append([req.url.raw_path.decode(),req.headers.get('idempotency-key'),
                   req.headers['x-stainless-retry-count'],response.status_code,body['id'],
                   body.get('status'),body.get('file',{}).get('id'),drop,req.method])
    if drop:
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
        spec = cfg['spec']
        async def call(name, **kw):
            return await invoke(api,name,spec,**kw)

        create = dict(capabilities=cfg['caps'],key=cfg['tag']+'-unused')
        a = await call('create_upload_once',**create)
        assert a['status']=='pending'
        cancelled = await call('cancel_upload_once',upload_id=a['id'])
        assert cancelled['status']=='cancelled'
        # Deliberately resubmit an already acknowledged, now cancelled key.
        # Business clients only use the explicit lookup after an unknown result.
        try:
            await call('create_upload_once',**create)
            raise AssertionError('Reused terminal key')
        except ValueError as e:
            assert 'no longer pending' in str(e)
        assert cancelled==await call('recover_upload_write',upload_id=a['id'],**create)

        async def lost(name, **kw):
            try:
                await call(name,**kw)
                raise AssertionError('Expected dropped reply')
            except openai.APIConnectionError:
                pass

        opts = dict(create,key=cfg['tag']+'-use')
        await lost('create_upload_once',**opts)
        pending = await call('recover_upload_write',upload_id=None,**opts)
        uid = pending['id']
        assert uid!=a['id'] and uid==events[4][4] and pending['status']=='pending'
        ids = []
        for index,chunk in [(1,payload[5:]),(0,payload[:5])]:
            part = await invoke(api,'add_upload_part_once',chunk,upload_id=uid,
                                key=cfg['tag']+'-part-'+str(index),capabilities=cfg['caps'])
            ids.insert(0,part['id'])
        await lost('complete_upload_once',upload_id=uid,completion=dict(part_ids=ids))
        restored = await call('recover_upload_write',upload_id=uid,**opts)
        assert restored['status']=='completed' and restored['file']['id']==events[8][6]
        print(json.dumps(dict(version=openai.__version__,events=events)))
    finally:
        if sync:
            api.close()
        else:
            await api.close()


asyncio.run(main())
