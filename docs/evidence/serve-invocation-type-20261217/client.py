"""Real Python SDK over loopback TLS. Never persist credentials or HTTP headers."""
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import ssl
import sys

import httpx2
import openai

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from tools.examples.project_records import ProjectRecords
out=Path(sys.argv[1])
spec=json.load(sys.stdin)
assert openai.__version__=='3.55.1'
jobs=spec['jobs']
result=dict(sdk=openai.__version__,requests=[],answers={},reads=0)
responses=result['requests']
def save():
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')

def client(group,who):
    def observe(resp):
        request=resp.request
        body=json.loads(request.content) if request.content else None
        row=dict(name=label,tenant=who,path=request.url.path,method=request.method,body=body,status=resp.status_code)
        if resp.status_code>=400:
            resp.read()
            row['error']=resp.json()['error']
        responses.append(row)
        save()
        assert len(responses)<=16
    http=httpx2.Client(verify=ssl.create_default_context(cafile=spec['ca']),trust_env=False,
                       event_hooks={'response':[observe]},timeout=65)
    return group.enter_context(openai.OpenAI(api_key=spec['keys'][who],max_retries=0,timeout=65,
        base_url=f"https://127.0.0.1:{spec['port']}/v1",http_client=http))

def reject(name, action,status,code=None,param=None):
    global label
    label=name
    try:
        action()
    except openai.APIStatusError as ex:
        assert ex.status_code==status and (not code or ex.code==code) and (
            not param or ex.param==param),(name,ex.status_code,ex.code,ex.param)
        assert responses[-1]['error']['code']==ex.code
    else:
        raise AssertionError(name)

with ExitStack() as group:
    a,b=client(group,'alpha'),client(group,'beta')
    # Compare ordinary and scoped slots, with no actual historical tool execution.
    jobs2=jobs['cases']
    model=jobs['tool']['model']
    counts={}
    for case in ('global-different','scoped-after-switch','scoped-discovered'):
        label='count-'+case
        counts[case]=a.responses.input_tokens.count(model=model,**jobs2[case]).input_tokens
        assert counts[case]>0
    result['counts']=counts
    bad=jobs2['scoped-before-switch']
    reject('invalid-count',lambda:a.responses.input_tokens.count(model=model,**bad),
           400,'invalid_tool_output','input[2].output')
    reject('invalid-create',lambda:a.responses.create(model=model,**bad),
           400,'invalid_tool_output','input[2].output')
    label='store-switched'
    historical=jobs2['scoped-after-switch']
    declarations=dict(type='additional_tools',role='developer',tools=historical['tools'])
    timeline=[declarations,*historical['input'][1:]]
    archived=a.conversations.create(items=timeline)
    label='read-switched'
    readback=a.conversations.items.list(archived.id,order='asc')
    saved=[v.to_dict() for v in readback.data]
    assert not readback.has_more and [v['type'] for v in saved]==[v['type'] for v in timeline]
    assert saved[-1]['output']=='ok'
    result['history']=saved
    save()
    label='create'
    ident=a.conversations.create().id
    result['conversation']=ident
    label='invoke'
    with a.responses.create(**jobs['tool'],conversation=ident) as stream:
        events=list(stream)
    result['events']=[event.type for event in events]
    assert events[-1].type=='response.completed' and result['events'].count('response.completed')==1
    response=events[-1].response
    assert response.status=='completed' and response.conversation.id==ident
    calls=[x for x in response.output if x.type=='function_call']
    assert len(calls)==1
    call=calls[0]
    assert call.name=='read_project_record' and call.namespace=='project'
    args=json.loads(call.arguments)
    assert args==dict(path='docs/MODEL.md',start_line=1,line_count=3)
    real=ProjectRecords(root).read(args)
    result.update(reads=1,source=real,call=call.to_dict())
    save()
    assert real['ok'] and real['source']['sha256']==spec['jobs']['sha256']
    broken=dict(type='function_call_output',call_id=call.call_id,output='{"ok":false,"source":{}}')
    key={'Idempotency-Key':'contract-check'}
    def send(client, item, replay=False):
        return client.conversations.items.create(ident,items=[item],extra_headers=key,
            **({'extra_body':{'q4t_replay_only':True}} if replay else {}))
    reject('foreign',lambda:send(b,broken),404)
    reject('bad',lambda:send(a,broken),400,'invalid_tool_output','items[0].output')
    reject('missing-receipt',lambda:send(a,broken,True),409,'stored_write_outcome_unknown')
    good=dict(broken,output=json.dumps(real,ensure_ascii=False))
    label='repair'
    written=send(a,good)
    label='replay'
    replayed=send(a,good,True)
    assert len(written.data)==1 and written.data[0].id==replayed.data[0].id
    result['receipt']=written.data[0].id
    assert written.data[0].call_id==call.call_id and json.loads(written.data[0].output)==real
    # The original call's schema was frozen before this new request uses a
    # custom declaration with the same public name.
    replacement=dict(type='namespace',name='project',description='Project records',
                     tools=[dict(type='custom',name=call.name)])
    label='resume'
    follow=dict(jobs['follow'],conversation=ident,input='Now return the title and citation from that result.',
                tools=[replacement])
    value=a.responses.create(**follow)
    assert value.status=='completed' and value.conversation.id==ident
    result['answers']['resume']=json.loads(value.output_text)
    title=real['source']['text'].splitlines()[0].split(': ',1)[1]
    answer=result['answers']['resume']
    result['quality']=answer['title'] in (title,title.lstrip('# ')) and answer['citation']==real['source']['citation']
    save()
    label='health'
    # Independent tenant, real decode with a historical custom result and
    # a different, identically named function declaration on this turn.
    history=jobs2['global-different']
    question=jobs['plain']['input']
    value=b.responses.create(**dict(jobs['plain'],tool_choice='none',tools=history['tools'],
        input=[*history['input'],dict(role='user',content=question)]))
    result['answers']['second_client']=value.output_text.strip()
    save()
    assert value.status=='completed' and result['answers']['second_client']=='42'
    assert result['quality'],answer
