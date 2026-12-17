"""One authenticated, bounded, native TLS check with a private object store."""
from pathlib import Path
import json,ssl,sys,time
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
    assert len(result['requests'])<56
    headers={'Authorization':'Bearer '+keys[tenant]}
    if beta:headers['OpenAI-Beta']=beta
    if count is not None:headers['X-Stainless-Retry-Count']=str(count)
    time.sleep(.07)
    with httpx.Client(verify=ctx,trust_env=False,timeout=35) as client:
        req=client.build_request(method,origin+path,headers=headers,json=data)
        res=client.send(req)
        raw=res.read()
        assert len(raw)<1<<20 and not (out/(name+'.wire')).exists()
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
assert caps['application_write_retry']['code']==unknown
for index,r in enumerate(routes):
    ask('guard-'+str(index),r['method'],r['uri'],409,{} if r['method']=='POST' else None,
        count=1,beta=r['beta'],err=unknown)
beta='assistants=v2'
base='/v1/threads'
ask('missing-beta','POST',base,400,{},count=1,err='beta_required')
create=ask('create','POST',base,200,dict(metadata=dict(stage='created')),count=0,beta=beta)
if create.get('id','').startswith('thread_'):
    path=base+'/'+create['id']
    ask('updated','POST',path,200,dict(metadata=dict(stage='newer')),beta=beta)
    ask('late-edit','POST',path,409,dict(metadata=dict(stage='stale')),count=2,beta=beta,err=unknown)
    ask('late-delete','DELETE',path,409,count=2,beta=beta,err=unknown)
    current=ask('current','GET',path,200,count=1,beta=beta)
    if current.get('metadata',{}).get('stage')!='newer':result['errors'].append(['lost-revision'])
    ask('foreign','GET',path,404,tenant='beta',beta=beta)
    ask('delete','DELETE',path,200,count=0,beta=beta)
    ask('gone','GET',path,404,beta=beta)
else:
    result['errors'].append(['missing-thread'])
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
assert len(result['requests'])==51 and not result['errors'],result['errors']
result['status']='PASS'
save()
