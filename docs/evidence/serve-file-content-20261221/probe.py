"""Exercise real SDK streaming binary responses using an in-process transport."""
import asyncio
import hashlib
import importlib
import json
from pathlib import Path
import sys

import openai
http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import write_client as writer

rows = json.load(sys.stdin)
baseline = sys.argv[2]=='baseline'


async def run(sync):
    results = {}
    class Stream(http.SyncByteStream,http.AsyncByteStream):
        def __iter__(self):
            for block in row['chunks']:
                yield bytes.fromhex(block)
            if row['interrupt']:
                raise http.ReadError('late disconnect')
        async def __aiter__(self):
            for value in self:
                yield value
        def close(self):
            closed.append(1)
        async def aclose(self):
            self.close()

    def capture(request):
        assert request.url.host=='fixture.invalid'
        sent.append([request.method,request.url.raw_path.decode(),
                     request.headers.get('x-stainless-retry-count'),request.headers.get('accept-encoding')])
        if row['status']>=300:
            return http.Response(row['status'],json={'error':{'message':'fixture'}},
                                 headers={'Location':'/other','X-Should-Retry':'true'})
        return http.Response(row['status'],stream=Stream(),headers=row['headers'])

    transport = (http.Client if sync else http.AsyncClient)(
        transport=http.MockTransport(capture),trust_env=False,follow_redirects=not baseline)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://fixture.invalid/receipt/v1',http_client=transport,
        max_retries=0 if baseline else 2)
    try:
        for row in rows:
            sent,closed = [],[]
            file = row['file']
            options = dict(expected_bytes=row['size'],sha256=row['digest'])
            try:
                if baseline:
                    manager = client.files.with_streaming_response.content(file,extra_headers={'Accept-Encoding':'identity'})
                    if sync:
                        with manager as response:
                            data = b''.join(response.iter_bytes())
                    else:
                        async with manager as response:
                            data = b''.join([v async for v in response.iter_bytes()])
                    outcome = hashlib.sha256(data).hexdigest()
                else:
                    method = 'read_verified_file' if row['read'] else 'verify_file_content'
                    if row['read']:
                        options['max_bytes'] = row['limit']
                    fn = getattr(writer,method+('' if sync else '_async'))
                    reply = fn(client,file,**options)
                    answer = reply if sync else await reply
                    if row['read']:
                        assert type(answer) is bytearray and len(answer)==row['size']
                        outcome = hashlib.sha256(answer).hexdigest()
                    else:
                        assert answer==dict(file_id=file,bytes=row['size'],sha256=row['digest'])
                        outcome = answer['sha256']
            except openai.APIStatusError as exc:
                outcome = str(exc.status_code)
            except http.ReadError:
                assert row['interrupt']
                outcome = 'lost'
            except ValueError:
                outcome = 'rejected' if sent else 'stopped'
            results[row['name']] = [outcome,sent,len(closed)]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
