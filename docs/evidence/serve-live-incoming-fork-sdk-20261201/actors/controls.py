"""Exercise exactly one operation with a stock Python SDK."""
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
uri=urlsplit(a['base'])
assert (uri.scheme,uri.hostname,uri.path)==('https','127.0.0.1','/v1') and uri.port and not uri.query
family,op=a['family'],a['action']
assert (family,op) in {('live','fork'),('live','accept'),('realtime','accept'),('realtime','refer')}
assert re.fullmatch(('live_' if family=='live' else 'rtc_')+'[a-zA-Z0-9_-]+',a['id'])
assert a['sdk']=='python-'+openai.__version__
route=('/live/sessions/' if family=='live' else '/realtime/calls/')+a['id']+'/'+op
rows=[]
def capture(response):
    req=response.request
    assert (req.method,str(req.url),req.headers['authorization'])==('POST',a['base']+route,'Bearer '+a['key'])
    request=req.read(); raw=response.read()
    assert json.loads(request)==a['body'] and len(raw)<=98304 and a['key'].encode() not in raw
    rows.append(dict(family=family,action=op,role=a['role'],method=req.method,path=req.url.path,query=req.url.query.decode(),
        lang=req.headers['x-stainless-lang'],version=req.headers['x-stainless-package-version'],trace=response.headers['x-request-id'],
        status=response.status_code,bytes=len(raw),request_sha256=hashlib.sha256(request).hexdigest(),
        reply_sha256=hashlib.sha256(raw).hexdigest(),data=json.loads(raw) if raw else None))
ctx=ssl.create_default_context(cafile=a['ca'])
http=openai.DefaultHttpxClient(verify=ctx,trust_env=False,event_hooks={'response':[capture]})
with openai.OpenAI(api_key=a['key'],base_url=a['base'],http_client=http,max_retries=0,timeout=15) as client:
    resource=getattr(getattr(client,'live',None),'sessions',None) if family=='live' else client.realtime.calls
    named=getattr(resource,op,None)
    mode='resource' if named else 'generic'
    try:
        response=(named(a['id'],**a['body']) if named else client.post(route,cast_to=httpx.Response,body=a['body']))
        assert rows[0]['status'] in (200,201)
        if op=='fork':
            data=rows[0]['data']
            if named: assert response.session.id==data['session']['id'] and response.transport.sdp==data['transport']['sdp']
            else: assert response.json()==data
        else:
            assert response is None if named else response.content==b''
    except openai.APIStatusError as exc:
        assert len(rows)==1 and exc.status_code==rows[0]['status'] and 400<=exc.status_code<600
assert len(rows)==1
row=rows[0]; data=row.pop('data')
error=data['error']['code'] if row['status']>=400 else None
assert error is None or re.fullmatch(r'[a-z0-9_]{1,80}',error)
row.update(sdk=a['sdk'],mode=mode,error=error)
print(json.dumps(dict(row=row,created=data if row['status']==201 else None)))
