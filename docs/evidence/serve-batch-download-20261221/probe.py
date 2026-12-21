"""Real Python SDK, in-memory Batch metadata and two streamed files."""
import asyncio
import hashlib
import importlib
import json
import sys
from pathlib import Path
import openai
assert sys.argv[1] == 'python-' + openai.__version__
http=importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0,str(Path.cwd()))
from tools.serve_responses import batch_results as w
from tools.serve_responses.test_batch_results import fixture,read_batch_generation,ranges

batch,options=fixture()
files=list(reversed(options['files']))
prefix='/receipt/v1'
sequence=[prefix+'/batches/'+batch['id']]
sequence+=[prefix+'/files/'+f['file']['id'] for f in files]
sequence+=[p+'/content' for p in sequence[1:]]
def digest(data):return hashlib.sha256(data).hexdigest()
async def run(sync):
    out={}
    class Bytes(http.SyncByteStream,http.AsyncByteStream):
        def __init__(self,i): self.i=i
        def __iter__(self):
            i=self.i
            raw=files[i]['chunks']
            if i==1:
                if fault=='truncated': raw=raw[:-1]
                if fault=='malformed': raw=raw.replace(b'chat-1',b'chat-0',1)
                if fault=='digest': raw=raw[:-5]+bytes([raw[-5]^1])+raw[-4:]
            yield raw[:13]
            yield raw[13:]
            if i==1 and fault=='late':raise http.ReadError('late loss')
        async def __aiter__(self):
            for chunk in self: yield chunk
        def close(self):closed.append(self.i)
        async def aclose(self):self.close()
    def dispatch(req):
        idx=len(sent)
        sent.append([req.method,req.url.raw_path.decode()])
        assert req.url.host=='fixture.invalid'
        assert req.headers.get('idempotency-key') is None
        if idx>=5: raise AssertionError('replayed')
        if idx==2 and fault=='missing' or idx==4 and fault=='expired':
            return http.Response(404 if idx==2 else 410,json={'error':{'message':'gone'}},headers={'x-should-retry':'true'})
        if idx<3:return http.Response(200,json=batch if idx==0 else files[idx-1]['file'])
        assert req.headers.get('accept-encoding')=='identity'
        return http.Response(200,headers={'Content-Type':'application/octet-stream','Content-Length':str(len(files[idx-3]['chunks']))},stream=Bytes(idx-3))
    transport=(http.Client if sync else http.AsyncClient)(transport=http.MockTransport(dispatch),trust_env=False,follow_redirects=True)
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://fixture.invalid/receipt/v1',http_client=transport,max_retries=2)
    async def call(name,*args,**kw):
        fn=getattr(w,name+('' if sync else '_async'))
        return fn(client,*args,**kw) if sync else await fn(client,*args,**kw)
    for fault,count in [('ok',5),('missing',3),('expired',5),('truncated',5),('digest',5),('late',5),('limit',3),('partial',3),('extra',3),('wrong-input',0),('bad-mode',0),('malformed',5),('first',5),('again',5)]:
        sent=[];closed=[];downloads=[]
        try:
            pins={f['file']['id']:digest(f['chunks']) for f in files}
            first=fault in ('first','malformed','late','expired','truncated','missing')
            if first:pins='from_origin'
            if fault=='partial':pins.pop(files[1]['file']['id'])
            if fault=='extra':pins['file_'+'a'*32]=pins.pop(files[1]['file']['id'])
            if fault=='bad-mode':pins=None
            source=options['input_bytes']
            size=sum(len(f['chunks']) for f in files)
            snap=await call('read_batch_results',options['request'],batch_id=batch['id'],input_bytes=source,
                           input_sha256=digest(source) if fault!='wrong-input' else '0'*64,
                           file_digests=pins,max_bytes=size-int(fault=='limit'))
            downloads=snap['files']
            assert snap['verification']==('from_origin' if first else 'pinned')
            assert [f['sha256'] for f in downloads]==[digest(f['chunks']) for f in files]
            fresh=dict(options,files=downloads)
            refs=snap['rows']
            value=read_batch_generation(refs[0],**ranges(refs[0],fresh))
            assert value.message['content']=='42' and refs[1]['status_code']==502
            result='ok'
        except Exception as exc:result=type(exc).__name__
        out[fault]=[result,len(sent),len(downloads),len(closed)]
        assert sent==[['GET',p] for p in sequence[:count]],(fault,out[fault],sent)
        assert (result=='ok')==(fault in ('ok','first','again')),(fault,result)
    if sync:client.close()
    else:await client.close()
    return out

print(json.dumps({'sync':asyncio.run(run(True)),'async':asyncio.run(run(False))}))
