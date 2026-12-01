"""One installed Python SDK request, credentials via stdin and evidence via stdout."""
import hashlib
import json
import re
import ssl
import sys
from urllib.parse import urlsplit

import openai
try:
    import httpx2 as httpx
except ImportError:
    import httpx

a=json.load(sys.stdin)
op=a['action']; base=a['base']; uri=urlsplit(base)
assert uri.scheme=='https' and uri.hostname=='127.0.0.1' and uri.path=='/v1' and uri.port
assert op in ('create','refer','hangup') and a['sdk']=='python-'+openai.__version__
assert op=='create' or re.fullmatch(r'live_[0-9a-f]{32}',a['id'])
path='/live/sessions'+('' if op=='create' else '/'+a['id']+'/'+op)
rows=[]
def observe(r):
    req=r.request
    assert str(req.url)==base+path and req.method=='POST'
    assert req.headers['authorization']=='Bearer '+a['key']
    body=req.read()
    assert (json.loads(body) if body else {})==a['body']
    raw=r.read()
    assert len(raw)<8192 and a['key'].encode() not in raw
    rows.append(dict(method=req.method,path=req.url.path,query=req.url.query.decode(),
                     role=a['role'],action=op,lang=req.headers['x-stainless-lang'],
                     version=req.headers['x-stainless-package-version'],trace=r.headers['x-request-id'],
                     status=r.status_code,bytes=len(raw),reply_sha256=hashlib.sha256(raw).hexdigest(),
                     request_sha256=hashlib.sha256(body).hexdigest()))
    if raw: rows[-1]['reply']=json.loads(raw)
ctx=ssl.create_default_context(cafile=a['ca'])
http=openai.DefaultHttpxClient(verify=ctx,trust_env=False,event_hooks={'response':[observe]})
with openai.OpenAI(api_key=a['key'],base_url=base,http_client=http,max_retries=0,timeout=8) as client:
    live=getattr(client,'live',None); resource=live if op=='create' else getattr(live,'sessions',None)
    mode='resource' if hasattr(resource,op) else 'generic'
    try:
        if mode=='resource':
            method=getattr(resource,op)
            result=method(**a['body']) if op=='create' else method(a['id'],**a['body'])
            if op=='create':
                assert result.session.id==rows[-1]['reply']['session']['id'] and result.transport.type=='sip'
            else: assert result is None
        else:
            result=client.post(path,cast_to=httpx.Response,**({'body':a['body']} if a['body'] else {}))
            if op=='create': assert result.json()==rows[-1]['reply']
            else: assert result.content==b''
        assert a['expected'] in (200,201)
    except openai.APIStatusError as error:
        assert a['expected']==error.status_code==404
assert len(rows)==1 and rows[0]['status']==a['expected']
print(json.dumps(dict(sdk=a['sdk'],mode=mode,**rows[0])))
