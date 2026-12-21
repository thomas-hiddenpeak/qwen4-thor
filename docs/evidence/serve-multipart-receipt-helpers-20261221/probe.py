"""Exercise generated multipart calls without opening a socket."""
import asyncio
from email.parser import BytesParser
from email.policy import default
from hashlib import sha256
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
        message = BytesParser(policy=default).parsebytes(
            ('Content-Type: '+req.headers['content-type']+'\r\n\r\n').encode()+req.read())
        assert message.is_multipart()
        fields = []
        for part in message.iter_parts():
            key = part.get_param('name',header='content-disposition')
            value = part.get_payload(decode=True)
            if key in ('file','data'):
                info = [len(value),sha256(value).hexdigest()]
                if key=='file':
                    info.extend([part.get_filename(),part.get('Content-Type')])
                fields.append([key,info])
            else:
                fields.append([key,value.decode()])
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get_list('idempotency-key'),
                     req.headers.get_list('x-stainless-retry-count'),sorted(fields)])
        if row['status']==0:
            raise http.ReadError('lost',request=req)
        return http.Response(row['status'],content=row['wire'].encode(),headers={
            'Content-Type':row['media'],'Location':'/v1/files'})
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
                file = row['kind']=='file'
                payload = bytes.fromhex(row['hex'])
                original = row['source']
                key = row['key']
                lookup = row['lookup']
                opts = dict(key=key,capabilities=row['caps'])
                try:
                    if raw:
                        view = writer.single_write_client(api)
                        headers = dict(extra_headers={'Idempotency-Key':key},
                            extra_query={'q4t_replay_only':'true'} if lookup else {})
                        if file:
                            expiry = {'expires_after':original['expires_after']} if 'expires_after' in original else {}
                            call = view.files.create(file=(original['filename'],payload,original['mime_type']),
                                purpose=original['purpose'],**expiry,**headers)
                        else:
                            call = view.uploads.parts.create(row['upload'],data=payload,**headers)
                    else:
                        method = ('recover_file_write' if lookup else 'create_file_once') if file else (
                            'recover_upload_part' if lookup else 'add_upload_part_once')
                        if lookup:
                            opts['file_id' if file else 'part_id'] = row['known']
                        issue = getattr(writer,method+('' if sync else '_async'))
                        call = (issue(api,dict(original,data=payload),**opts) if file else
                                issue(api,payload,upload_id=row['upload'],**opts))
                    value = call if sync else await call
                    if not raw:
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
