"""One authenticated, bounded, native TLS check with a private object store."""
from pathlib import Path
import json,ssl,sys,time
import openai
sys.path.insert(0,str(Path(__file__).resolve().parent))
from calls import exercise
import httpx2 as httpx

cfg=json.load(sys.stdin)
here=Path(__file__).resolve().parent
out=Path(cfg['out'])
routes=json.loads((here/'routes.json').read_bytes())
ctx=ssl.create_default_context(cafile=cfg['ca'])
origin='https://127.0.0.1:'+str(cfg['port'])
keys=cfg['keys']
result=dict(status='PENDING',model_pid=cfg['model_pid'],ingress_pid=cfg['ingress_pid'],
            requests=[],answers={},errors=[])
unknown='stored_write_outcome_unknown'
def save():
    (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')

def ask(name,method,path,status,data=None,tenant='alpha',count=None,beta=None,err=None):
    assert len(result['requests'])<43
    headers={'Authorization':'Bearer '+keys.get(tenant,'deliberate-invalid-key')}
    if beta:headers['OpenAI-Beta']=beta
    if count is not None:headers['X-Stainless-Retry-Count']=str(count)
    time.sleep(.07)
    with httpx.Client(verify=ctx,trust_env=False,timeout=35) as client:
        req=client.build_request(method,origin+path,headers=headers,json=data)
        res=client.send(req)
        raw=res.read()
        assert len(raw)<1<<20 and not (out/(name+'.wire')).exists()
        if name in ('cancel','recancel'):
            clean=json.loads(raw)
            if res.status_code==200:assert clean.pop('client_secret').startswith('cksec_')
            raw=json.dumps(clean).encode()
        assert b'cksec_' not in raw and b'ek_' not in raw and b'Bearer ' not in raw
        (out/(name+'.wire')).write_bytes(raw)
        if method=='POST':(out/(name+'.request')).write_bytes(req.content)
        value=res.json() if raw else {}
        row=dict(name=name,tenant=tenant,path=req.url.path,method=req.method,
                 count=req.headers.get_list('x-stainless-retry-count'),beta=beta,
                 retry=res.headers.get_list('x-should-retry'),status=res.status_code)
        result['requests'].append(row)
        ok=(res.status_code==status and (not err or value.get('error',{}).get('code')==err)
            and (err!=unknown or row['retry']==['false']))
        if not ok:
            result['errors'].append([name,res.status_code,value.get('error',{}).get('code'),status,err])
        save()
        return value

caps=ask('capabilities','GET','/v1/capabilities',200)
assert caps['session_resource_retry']['positive_count']==unknown
for index,r in enumerate(routes):
    ask('guard-'+str(index),r['method'],r['uri'],409,{} if r['method']=='POST' else None,
        count=1,beta=r['beta'],err=unknown)
beta='chatkit_beta=v1'
base='/v1/chatkit/sessions'
ask('missing-beta','POST',base,400,{},count=1,err='beta_required')
ask('unauthorized','POST','/v1/realtime/client_secrets',401,{},tenant='unknown',count=1)
agent=ask('agent','POST','/v1/agents',201,{'model':cfg['model']},beta='agents=v1')
assert agent['id'].startswith('agent_')

def observe(name,req,res,beta,public):
    assert len(result['requests'])<43
    content=json.dumps(public)
    assert 'cksec_' not in content and 'ek_' not in content and 'Bearer ' not in content
    (out/(name+'.wire')).write_text(content)
    (out/(name+'.request')).write_bytes(req.content)
    result['requests'].append(dict(name=name,method=req.method,path=req.url.path,tenant='alpha',
        count=req.headers.get_list('x-stainless-retry-count'),beta=beta,
        status=res.status_code,retry=res.headers.get_list('x-should-retry')))
    save()

with httpx.Client(verify=ctx,trust_env=False,timeout=12) as peer:
    def forward(req):
        time.sleep(.12)
        return peer.send(req)
    result['lost']=exercise(origin,keys['alpha'],agent['id'],forward,observe)
session=result['lost']['session']['session_id']
cancel=base+'/'+session+'/cancel'
first=ask('cancel','POST',cancel,200,{},beta=beta)
second=ask('recancel','POST',cancel,200,{},count=2,beta=beta)
assert first==second and first['status']=='cancelled' and first['id']==session
ask('threads','GET','/v1/chatkit/threads',200,count=2,beta=beta)
ask('archive','DELETE','/v1/agents/'+agent['id'],200,count=0,beta='agents=v1')
pub=json.loads((here.parents[1]/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())['publication']
question=('Return only the decimal revision from this q4t release record. '+
          json.dumps(dict(publication_revision=pub['publication_revision'],desired=pub['desired'])))
chat=ask('chat','POST','/v1/chat/completions',200,dict(
    model=cfg['model'],messages=[dict(role='user',content=question)],temperature=0,seed=42,
    max_tokens=32,stream=False,chat_template_kwargs=dict(enable_thinking=False)),tenant='beta')
if chat.get('choices'):
    choice=chat['choices'][0]
    result['answers']['revision']=choice['message']['content'].strip()
    if result['answers']['revision']!=str(pub['publication_revision']) or choice['finish_reason']!='stop':
        result['errors'].append(['revision-answer'])
assert len(result['requests'])==41 and not result['errors'],result['errors']
result['status']='PASS'
save()
