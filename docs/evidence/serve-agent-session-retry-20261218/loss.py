"""Exercise the real session SDK through the native TLS gateway with lost replies."""
from pathlib import Path
import hashlib,json,ssl,sys,time,re
import httpx2 as httpx
import openai
cfg=json.load(sys.stdin)
assert openai.__version__=='3.55.1'
out=Path(cfg['out'])
ctx=ssl.create_default_context(cafile=cfg['ca'])
origin='https://127.0.0.1:'+str(cfg['port'])
base='/v1/agents/sessions'
result=dict(status='PENDING',sdk=openai.__version__,model_pid=cfg['model_pid'],
            ingress_pid=cfg['ingress_pid'],requests=[],attempts={},answers={})
keys=cfg['keys']
unknown='stored_write_outcome_unknown'
conflict='idempotency_key_conflict'
def save():
    (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
def record(name,tenant,req,res):
    raw=res.read()
    assert len(raw)==int(res.headers['content-length']) < 1<<20
    assert not (out/(name+'.wire')).exists()
    (out/(name+'.wire')).write_bytes(raw)
    row=dict(name=name,tenant=tenant,path=req.url.path,method=req.method,
             count=req.headers.get_list('x-stainless-retry-count'),key=req.headers.get('idempotency-key'),
             retry=res.headers.get_list('x-should-retry'),status=res.status_code)
    result['requests'].append(row)
    save()
    if req.method=='POST':
        (out/(name+'.request')).write_bytes(req.content)
    return res.json() if raw else None
def ask(name,method,path,status=200,data=None,tenant='alpha',count=None,key=None,err=None):
    assert len(result['requests'])<48
    headers={'Authorization':'Bearer '+keys[tenant]}
    if path.startswith(base):headers['OpenAI-Beta']='agents=v1'
    if count is not None:headers['X-Stainless-Retry-Count']=str(count)
    if key:headers['Idempotency-Key']=key
    with httpx.Client(verify=ctx,trust_env=False,timeout=30) as client:
        req=client.build_request(method,origin+path,headers=headers,json=data)
        res=client.send(req)
        value=record(name,tenant,req,res)
        assert res.status_code==status,(name,res.status_code)
        if err:
            assert value['error']['code']==err,(name,value['error']['code'])
            if err==unknown:assert res.headers.get_list('x-should-retry')==['false']
        return value
def retry(label,path,first,submit,key=None,later=None):
    attempts=[]
    expect=409 if label!='result' else 202
    class LostReply(httpx.HTTPTransport):
        def handle_request(self,req):
            assert len(result['requests'])<48
            assert req.method=='POST' and req.url.path==path
            assert req.headers.get('idempotency-key')==key
            count=int(req.headers['x-stainless-retry-count'])
            assert req.headers.get_list('x-stainless-retry-count')==[str(len(attempts))]
            assert count<2
            attempts.append(count)
            result['attempts'][label]=attempts
            save()
            if count==0 and not first:raise httpx.ReadError('first request lost before delivery',request=req)
            res=super().handle_request(req)
            value=record(label+'-'+str(count),'alpha',req,res)
            if count==0:
                assert res.status_code==first,(label,res.status_code)
                res.close()
                if later:later(value)
                raise httpx.ReadError('first acknowledgement lost',request=req)
            assert res.status_code==expect,(label,res.status_code)
            if expect==409:
                assert value['error']['code']==unknown and res.headers.get_list('x-should-retry')==['false']
            return res
    with httpx.Client(transport=LostReply(verify=ctx,trust_env=False),trust_env=False,timeout=35) as http:
        client=openai.OpenAI(api_key=keys['alpha'],base_url=origin+'/v1',http_client=http,max_retries=2)
        try:
            submit(client.beta.agents.sessions)
            assert expect==202
        except openai.ConflictError as exc:
            assert expect==409 and exc.code==unknown
    assert attempts==[0,1]
caps=ask('capabilities','GET','/v1/capabilities')
assert caps['agent_session_write_retry']==dict(header='X-Stainless-Retry-Count',create='reject',
       update='reject',events='receipt_only',event_key='Idempotency-Key',cancel='original_target',
       missing_receipt=unknown)
tool=dict(type='function',name='read_release_record',
          description='Look up the current actual q4t publication receipt.',
          parameters=dict(type='object',properties={},required=[],additionalProperties=False))
agent=dict(model=cfg['model'],reasoning=dict(effort='none'),tools=[tool],
    instructions='You are a q4t project records assistant. Call read_release_record first for a release query. After receiving the result, answer only with the requested field from that result.')
retry('create',base,201,lambda s:s.create(agent=agent,environment={'type':'openai_hosted'},metadata={'stage':'created'}))
created=json.loads((out/'create-0.wire').read_bytes())
assert created['status']=='idle'
sid=created['id']
result.update(session=sid)
path=base+'/'+sid
ep=path+'/events'
page=ask('check-one','GET',base)
assert not page['has_more'] and [s['id'] for s in page['data']]==[sid]
def newer(v):
    assert v['metadata']=={'stage':'old'}
    assert ask('newer','POST',path,200,dict(metadata=dict(stage='new')))['metadata']=={'stage':'new'}
retry('update',path,200,lambda s:s.update(sid,metadata={'stage':'old'}),later=newer)
assert ask('settings','GET',path)['metadata']=={'stage':'new'}
prompt='Call read_release_record now with {} to get the actual publication revision. After the tool returns, reply with the revision number.'
event=dict(type='agent.session.input.message',input=[dict(role='user',content=[dict(type='input_text',text=prompt)])])
ask('begin','POST',ep,202,dict(events=[event]),count=0,key='first-message')
def settle(stage,status):
    for i in range(13):
        time.sleep(.5 if i==0 else 2)
        state=ask(stage+str(i),'GET',path)
        if state['status']!='in_progress':
            assert state['status']==status,(stage,state['status'])
            return state
    raise TimeoutError(stage)
pending=settle('pending','requires_action')
action,=pending['required_actions']
assert action['type']=='function_call' and action['name']==tool['name'] and action['arguments']=={}
tid=action['turn_id']
cancel=dict(type='agent.session.input.cancel')
retry('cancel',ep,None,lambda s:s.events.create(sid,events=[cancel]))
retry('unknown-cancel',ep,None,lambda s:s.events.create(sid,events=[cancel],idempotency_key='unseen'),key='unseen')
record_path=Path(__file__).resolve().parents[2]/'docs/evidence/serve-combined-delivery-20261217/issued.json'
data=record_path.read_bytes()
revision=json.loads(data)['publication']['publication_revision']
assert revision==794
result.update(tool_reads=1,record_sha256=hashlib.sha256(data).hexdigest(),turn=tid,
              call=action['call_id'],revision=revision)
output=json.dumps(dict(publication_revision=revision))
ev=dict(type='agent.session.input.tool_result',turn_id=tid,call_id=action['call_id'],success=True,output=output)
for name,key in [('absent',None),('new-key','once')]:
    ask(name,'POST',ep,409,dict(events=[ev]),count=2,key=key,err=unknown)
kept=ask('preserved','GET',path)
assert kept['status']=='requires_action' and kept['required_actions']==[action]
retry('result',ep,202,lambda s:s.events.create(sid,events=[ev],idempotency_key='once'),key='once')
ask('conflict','POST',ep,409,dict(events=[dict(ev,output='other')]),count=1,key='once',err=conflict)
ask('cancel-conflict','POST',ep,409,dict(events=[cancel]),count=1,key='once',err=conflict)
ask('peer','POST',ep,404,dict(events=[ev]),tenant='beta',count=1,key='once')
final=settle('end','idle')
assert final['required_actions']==[] and final['metadata']=={'stage':'new'}
turns=ask('turns','GET',path+'/turns')
turn,=turns['data']
assert not turns['has_more'] and turn['id']==tid and turn['status']=='completed'
items=ask('items','GET',path+'/turns/'+tid+'/items?order=asc')
assert not items['has_more']
saved,=[i for i in items['data'] if i['type']=='function_call_output']
assert saved['output']==output
answered,=[i for i in items['data'] if i.get('role')=='assistant']
answer=''.join(p['text'] for p in answered['content'] if p['type']=='output_text').strip()
result['answers']['revision']=answer
result.update(status='PROTOCOL_PASS')
save()
assert re.search(r'\b794\b',answer),answer
result.update(status='PASS')
save()
