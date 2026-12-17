"""Drop each first successful TLS response before returning it to the SDK."""
import asyncio
import base64
import json
import ssl
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

settings = json.load(sys.stdin)
assert settings['sdk']=='python-'+openai.__version__
assert settings['url'].startswith('https://127.0.0.1:')
context = ssl.create_default_context(cafile=settings['ca'])


async def exercise(mode):
    sync = mode=='sync'
    data = settings['modes'][mode]
    results = {}

    def record(response):
        request = response.request
        count = request.headers.get_list('x-stainless-retry-count')
        assert count == [str(len(attempts))] and len(attempts)<2
        attempt = dict(method=request.method, path=request.url.raw_path.decode(),
                       count=count[0], content_type=request.headers.get('content-type',''),
                       body=base64.b64encode(request.content).decode(),
                       status=response.status_code, stop=response.headers.get_list('x-should-retry'),
                       reply=response.json())
        attempts.append(attempt)
        if len(attempts)==1:
            assert response.status_code==200,(action,response.status_code,response.text[:250])
            raise httpx.ReadError('lost first acknowledgement', request=request)

    def after(response):
        response.read()
        record(response)

    async def received(response):
        await response.aread()
        record(response)

    async def read(request):
        await request.aread()

    hooks = dict(request=[(lambda req:req.read()) if sync else read],
                 response=[after if sync else received])
    peer = (httpx.Client if sync else httpx.AsyncClient)(
        event_hooks=hooks,verify=context,trust_env=False,follow_redirects=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key=settings['key'],base_url=settings['url']+'/v1',max_retries=2,timeout=8,http_client=peer)
    skill = getattr(client, 'skills', None)
    assert bool(skill)==settings['skill_resource']

    async def write(name, submit):
        nonlocal action, attempts
        action, attempts = name, []
        try:
            result = submit()
            if not sync:
                await result
            raise AssertionError('unexpected successful retry '+name)
        except openai.APIStatusError as err:
            assert err.status_code==409 and err.code=='stored_write_outcome_unknown',(name,err)
            assert len(attempts)==2 and attempts[-1]['stop']==['false']
            assert attempts[0]["status"]==200,(name,attempts[0]["reply"])
            results[name]=dict(code=err.code,attempts=attempts)
            return attempts[0]['reply']

    action, attempts = None, []
    try:
        def archive(index):
            upload = ('records.zip',base64.b64decode(data['archives'][index]),'application/zip')
            # Python 2.33 drops a bare tuple during extraction.
            return [upload] if settings['sdk']=='python-2.33.0' else upload

        def posting(path,body):
            return client.post(path,body=body,cast_to=object)

        def removing(path):
            return client.delete(path,cast_to=object)

        s = await write('skill',lambda:skill.create(files=archive(0)) if skill else
                        posting('/skills',dict(files=data['archives'][0])))
        ident = s['id']
        path = '/skills/'+ident
        await write('version',lambda:skill.versions.create(ident,files=archive(1)) if skill else
                    posting(path+'/versions',dict(files=data['archives'][1])))
        await write('default',lambda:skill.update(ident,default_version='2') if skill else
                    posting(path,dict(default_version='2')))
        await write('remove_version',lambda:skill.versions.delete('1',skill_id=ident) if skill else
                    removing(path+'/versions/1'))
        await write('remove_skill',lambda:skill.delete(ident) if skill else removing(path))
        box = await write('container',lambda:client.containers.create(name=data['name']))
        cid = box['id']
        f = await write('copy',lambda:client.containers.files.create(
            cid,file=('release.txt',data['text'].encode(),'text/plain')))
        await write('remove_copy',lambda:client.containers.files.delete(f['id'],container_id=cid))
        await write('remove_container',lambda:client.containers.delete(cid))
        await write('remove_file',lambda:client.files.delete(data['file']))
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    reports = {mode:await exercise(mode) for mode in settings['modes']}
    print(json.dumps(dict(version=openai.__version__,reports=reports)))


asyncio.run(main())
