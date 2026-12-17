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
    choice=dict(input='q',tools=[dict(type='function',name='read',strict=True)],
                tool_choice=dict(type='allowed_tools',mode='required',tools=[]),model=jobs['tool']['model'])
    reject('allowlist-create',lambda:a.responses.create(**choice),400,'invalid_request','tool_choice')
    reject('allowlist-count',lambda:a.responses.input_tokens.count(**choice),400,'invalid_request','tool_choice')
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
    def page(name):
        global label
        label=name
        rows=a.conversations.items.list(ident,order='asc')
        assert not rows.has_more
        data=[x.to_dict() for x in rows.data]
        result.setdefault('pages',{})[name]=data
        save()
        return data
    prior=page('pending')
    assert any(row.get('id')==call.id for row in prior)
    broken=dict(type='function_call_output',call_id=call.call_id,output='{"ok":false,"source":{}}')
    key={'Idempotency-Key':'contract-check'}
    def send(client, item, replay=False):
        return client.conversations.items.create(ident,items=[item],extra_headers=key,
            **({'extra_body':{'q4t_replay_only':True}} if replay else {}))
    reject('foreign',lambda:send(b,broken),404)
    reject('bad',lambda:send(a,broken),400,'invalid_tool_output','items[0].output')
    reject('missing-receipt',lambda:send(a,broken,True),409,'stored_write_outcome_unknown')
    assert prior==page('unchanged')
    good=dict(broken,output=json.dumps(real,ensure_ascii=False))
    label='repair'
    written=send(a,good)
    label='replay'
    replayed=send(a,good,True)
    assert len(written.data)==1 and written.data[0].id==replayed.data[0].id
    stored=page('corrected')
    assert stored[:-1]==prior and stored[-1]['id']==written.data[0].id
    assert stored[-1]['call_id']==call.call_id and json.loads(stored[-1]['output'])==real
    label='resume'
    follow=dict(jobs['follow'],conversation=ident,input='Now return the title and citation from that result.')
    value=a.responses.create(**follow)
    assert value.status=='completed' and value.conversation.id==ident
    result['answers']['resume']=json.loads(value.output_text)
    title=real['source']['text'].splitlines()[0].split(': ',1)[1]
    answer=result['answers']['resume']
    result['quality']=answer['title'] in (title,title.lstrip('# ')) and answer['citation']==real['source']['citation']
    save()
    assert page('completed')[:len(stored)]==stored
    label='health'
    value=b.responses.create(**dict(jobs['plain'],store=False))
    result['answers']['second_client']=value.output_text.strip()
    save()
    assert value.status=='completed' and result['answers']['second_client']=='42'
    assert result['quality'],answer
