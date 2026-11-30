import hashlib,json,ssl,sys
import openai
try:import httpx2 as httpx
except ImportError:import httpx
p=json.load(sys.stdin);sent=[]
def observe(request):
    assert request.method=='GET' and request.url.path=='/v1/live/sessions/'+p['id']+'/content'
    sent.append(1)
with openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=p['certificate']),trust_env=False,event_hooks={'request':[observe]}) as transport:
    with openai.OpenAI(api_key=p['key'],base_url=p['base'],http_client=transport,max_retries=0) as client:
        if p['mode']=='resource':res=client.live.sessions.download_recording(p['id']).response
        else:res=client.get('/live/sessions/'+p['id']+'/content',cast_to=httpx.Response)
        data=res.content
        assert len(sent)==1 and res.status_code==200 and res.headers['content-type']=='audio/wav'
        assert int(res.headers['content-length'])==len(data)==p['bytes'] and 'retry-after' not in res.headers
        assert hashlib.sha256(data).hexdigest()==p['sha256'] and res.headers['x-request-id']
        print(json.dumps(dict(language='python',sdk=openai.__version__,mode=p['mode'],status=200,bytes=len(data),sha256=p['sha256'],trace=res.headers['x-request-id'])))
