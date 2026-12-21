"""Exercise initial Upload creation and explicit lookup without opening a socket."""
import asyncio
import importlib
import json
from pathlib import Path
import sys

import openai
http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import write_client as writer

data = json.load(sys.stdin)
raw = sys.argv[2]=='baseline'


async def run(sync):
    results = {}
    def capture(req):
        assert req.url.host=='fixture.invalid'
        assert req.headers['content-type'].startswith('application/json')
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get_list('idempotency-key'),
                     req.headers.get_list('x-stainless-retry-count'),json.loads(req.content)])
        if row['status']==0:
            raise http.ReadError('lost',request=req)
        return http.Response(row['status'],content=row['wire'].encode(),headers={
            'Content-Type':row['media'],'Location':'/v1/uploads'})
    for preset in (False,True):
        transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(capture),trust_env=False)
        api = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            api_key='fixture',base_url='https://fixture.invalid/receipt/v1',max_retries=2,http_client=transport,
            default_headers={'Idempotency-Key':'global'} if preset else {})
        try:
            for row in data['rows']:
                if preset!=row['preset']:
                    continue
                sent = []
                source = row['source']
                opts = dict(key=row['key'],capabilities=row['caps'])
                try:
                    if row['lookup']:
                        fn = writer.recover_upload_write if sync else writer.recover_upload_write_async
                        call = fn(api,source,upload_id=row['known'],**opts)
                    elif raw:
                        call = writer.single_write_client(api).uploads.create(
                            **source,extra_headers={'Idempotency-Key':row['key']})
                    else:
                        fn = writer.create_upload_once if sync else writer.create_upload_once_async
                        call = fn(api,source,**opts)
                    value = call if sync else await call
                    if not raw or row['lookup']:
                        assert value==json.loads(row['wire'])
                    result = 'returned'
                except openai.APIStatusError as error:
                    result = str(error.status_code)
                except openai.APIConnectionError:
                    assert row['status']==0
                    result = 'lost'
                except (ValueError,TypeError):
                    result = 'rejected' if sent else 'stopped'
                assert api.max_retries==2
                results[row['name']] = [result,sent]
        finally:
            if sync:
                api.close()
            else:
                await api.close()
    return results


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
