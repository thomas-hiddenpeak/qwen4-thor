"""One private ChatKit stream and real SDK retries against the same session."""
import json,ssl,sys,time
from pathlib import Path
import httpx2 as httpx
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from sdk import exercise

cfg=json.load(sys.stdin)
out=Path(cfg['out'])
origin='https://127.0.0.1:'+str(cfg['port'])
ctx=ssl.create_default_context(cafile=cfg['ca'])
project=cfg['keys']['alpha']
result=dict(status='PENDING',model_pid=cfg['model_pid'],ingress_pid=cfg['ingress_pid'],
            requests=[],answers={},errors=[])
def save():
    (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
def report(data):
    (out/'clients.json').write_text(json.dumps(data)+'\n')
def ask(name,path,body,credential,code=200,beta=None,count=None,method='POST',stream=False):
    assert len(result['requests'])<16
    headers={'Authorization':'Bearer '+credential}
    if beta:headers['OpenAI-Beta']=beta
    if count is not None:headers['X-Stainless-Retry-Count']=str(count)
    time.sleep(.08)
    with httpx.Client(verify=ctx,trust_env=False,timeout=45) as peer:
        response=peer.request(method,origin+path,json=body,headers=headers)
        if stream and response.status_code==200:
            value=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        else:
            value=response.json()
        clean=dict(value) if isinstance(value,dict) else value
        if isinstance(clean,dict):clean.pop('client_secret',None)
        text=json.dumps(clean)
        assert 'cksec_' not in text and 'Bearer ' not in text and project not in text
        (out/(name+'.wire')).write_text(text)
        if body is not None:(out/(name+'.request')).write_bytes(response.request.content)
        row=dict(name=name,method=method,path=path,count=response.request.headers.get_list('x-stainless-retry-count'),
            status=response.status_code,retry=response.headers.get_list('x-should-retry'),beta=beta)
        result['requests'].append(row)
        problem=clean.get('error',{}).get('code') if isinstance(clean,dict) else None
        if response.status_code!=code or (code==409 and
                (problem!='stored_write_outcome_unknown' or row['retry']!=['false'])):
            result['errors'].append([name,response.status_code,problem])
        save()
        return value

cap=ask('capabilities','/v1/capabilities',None,project,method='GET')
assert cap['chatkit']['write_retry']['direct_upload']
agent=ask('agent','/v1/agents',{'model':cfg['model']},project,201,'agents=v1')
grant=ask('session','/v1/chatkit/sessions',dict(user='retry-reader',workflow=dict(id=agent['id']),
          rate_limits={'max_requests_per_1_minute':60},chatkit_configuration={'file_upload':
            dict(enabled=True,max_files=10,max_file_size=1)}),project,200,'chatkit_beta=v1')
secret=grant.pop('client_secret')
assert secret.startswith('cksec_')
control='/v1/chatkit'
def op(kind,**params):return dict(type=kind,params=params)
pub=json.loads((here.parents[1]/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())['publication']
q='Return only the decimal revision from this q4t release record. '+json.dumps(
    dict(publication_revision=pub['publication_revision'],desired=pub['desired']))
start=op('threads.create',input=dict(content=[dict(type='input_text',text=q)],attachments=[],inference_options={}))
events=ask('create',control,start,secret,count=0,stream=True)
assert events and all(event['type']!='error' for event in events)
thread,=[e['thread']['id'] for e in events if e['type']=='thread.created']
assert thread.startswith('cthr_')
result['answers']['thread']=thread
messages=[e['item'] for e in events if e['type']=='thread.item.done' and e['item']['type']=='assistant_message']
result['answers']['revision']=''.join(part.get('text','') for msg in messages for part in msg['content']).strip()
if result['answers']['revision']!=str(pub['publication_revision']):result['errors'].append(['revision-answer'])
ask('duplicate-create',control,start,secret,409,count=1)
ask('bad-shape',control,op('threads.update',thread_id=thread,title=5),secret,400,count=1)
clients=exercise(origin,cfg['ca'],secret,thread,report)
ids={row['upload']['attempts'][0]['reply']['id'] for client in clients.values() for row in client['reports'].values()}
assert len(ids)==10 and all(s.startswith('file_') for s in ids)
result['sdk_requests']=sum(len(x['attempts']) for client in clients.values()
                        for row in client['reports'].values() for x in row.values())
assert result['sdk_requests']==40
original=op('threads.update',thread_id=thread,title='node-6.34.0-async')
ask('stale',control,original,secret,409,count=2)
current=ask('current',control,op('threads.get_by_id',thread_id=thread),secret,count=1)
listing=ask('listing',control,op('threads.list'),secret,count=1)
items=ask('items',control,op('items.list',thread_id=thread),secret,count=1)
if current.get('title')!='python-3.55.1-async' or [t['id'] for t in listing.get('data',[])]!=[thread]:
    result['errors'].append(['title-or-thread-count'])
if not any(item['type']=='assistant_message' for item in items.get('data',[])):
    result['errors'].append(['missing-item'])
ask('cancel','/v1/chatkit/sessions/'+grant['id']+'/cancel',{},project,200,'chatkit_beta=v1')
ask('revoked',control,original,secret,401,count=2)
ask('archive','/v1/agents/'+agent['id'],None,project,200,'agents=v1',method='DELETE')
assert len(result['requests'])==13 and not result['errors'],result['errors']
result['status']='PASS'
save()
