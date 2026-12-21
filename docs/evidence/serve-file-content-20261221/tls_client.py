"""Observe actual SDK calls and the verified result without retaining file contents."""
import asyncio
import hashlib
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
    events.append([req.method,req.url.raw_path.decode(),req.headers.get('accept-encoding'),
                   req.headers.get('x-stainless-retry-count'),response.status_code])


async def observe(response):
    record(response)


async def main():
    results = []
    for other in (False,True):
        ca = ssl.create_default_context(cafile=cfg['ca'])
        transport = (openai.DefaultHttpxClient if sync else openai.DefaultAsyncHttpxClient)(
            verify=ca,trust_env=False,follow_redirects=True,event_hooks={'response':[record if sync else observe]})
        api = (openai.OpenAI if sync else openai.AsyncOpenAI)(base_url=cfg['url'],
            api_key=cfg['other' if other else 'owner'],http_client=transport,max_retries=2,timeout=6)
        try:
            for name in (['other'] if other else ['record','binary','empty','wrong']):
                entry = cfg['files']['record' if name in ('other','wrong') else name]
                check = name=='binary'
                method = 'verify_file_content' if check else 'read_verified_file'
                opts = dict(expected_bytes=entry['bytes'],sha256='0'*64 if name=='wrong' else entry['sha256'])
                if not check:
                    opts['max_bytes'] = entry['bytes']
                fn = getattr(writer,method+('' if sync else '_async'))
                try:
                    value = fn(api,entry['file_id'],**opts)
                    reply = value if sync else await value
                    assert name not in ('other','wrong')
                    if check:
                        assert reply==entry
                        sha = reply['sha256']
                    else:
                        assert len(reply)==entry['bytes']
                        sha = hashlib.sha256(reply).hexdigest()
                    assert sha==entry['sha256']
                    results.append([name,sha])
                except ValueError as exc:
                    assert name=='wrong' and 'SHA-256 mismatch' in str(exc)
                    results.append([name,'rejected'])
                except openai.APIStatusError as exc:
                    assert name=='other' and exc.status_code==404
                    results.append([name,exc.code])
        finally:
            if sync:
                api.close()
            else:
                await api.close()
    print(json.dumps(dict(version=openai.__version__,events=events,results=results)))


asyncio.run(main())
