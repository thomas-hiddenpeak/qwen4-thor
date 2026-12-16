"""Inject misleading success headers only. No sockets, tool execution or live credentials."""
from email.message import Message
from pathlib import Path
from unittest.mock import patch
import hashlib, io, json, subprocess, sys
here=Path(__file__).resolve().parent
root=here.parents[1]
library=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(library/'tools/examples'))
import chat_client as chat
cfg=json.loads(Path(sys.argv[2]).read_bytes())
model='qwen3.8-flash-next'
ident='operation-1'
call=dict(id='call-0',type='function',function=dict(name='lookup',arguments='{"key":"audit"}'))
message=dict(role='assistant', content=None, tool_calls=[call])
usage=dict(prompt_tokens=10,completion_tokens=4,total_tokens=14)
token='a'*64
request=dict(model=model,messages=[dict(role='user',content='q')],request_id=ident,cancel_token=token,
             tools=[dict(type='function',function=dict(name='lookup'))])
def event(delta, finish=None):
    return dict(id=ident,model=model,created=42,object='chat.completion.chunk',
                choices=[dict(index=0,delta=delta,finish_reason=finish,logprobs=None)],usage=None)
events=[event(dict(role='assistant',content='')),event(dict(tool_calls=[dict(index=0,**call)])),
        event({},'tool_calls'),dict(event({}),choices=[],usage=usage)]
whole=dict(id=ident,model=model,created=42,object='chat.completion',usage=usage,
           choices=[dict(index=0,message=message,finish_reason='tool_calls',logprobs=None)])
cid='chatcmpl_a'
mid='chatmsg_'+hashlib.sha256((cid+':0').encode()).hexdigest()
page=dict(object='list',first_id=mid,last_id=mid,has_more=False,
          data=[dict(id=mid,role='user',content='q',content_parts=None)])
bodies={'json':json.dumps(whole),'sse':''.join('data: '+json.dumps(v)+'\n\n' for v in events)+'data: [DONE]\n\n',
        'cancel':json.dumps(dict(cancel_requested=True)),'history':json.dumps(page)}
cases=[]
for mode,raw in bodies.items():
    mime='text/event-stream' if mode=='sse' else 'application/json'
    base=[['Content-Type',mime+'; charset=utf-8']]
    for label,headers in {'complete':base,'range':base+[['Content-Range','bytes 0-9/2000']],
                          'second-type':base+[['Content-Type','text/plain']],
                          'folded-type':[['Content-Type',base[0][1]+', text/plain']]}.items():
        cases.append(dict(name=mode+'-'+label,mode=mode,status=202 if mode=='cancel' else 200,
                          headers=headers,raw=raw))
observed={}
api=chat.ChatClient('https://q4t.invalid/v1')
for case in cases:
    response=io.BytesIO(case['raw'].encode())
    response.status=case['status']
    response.headers=Message()
    for k,v in case['headers']:response.headers[k]=v
    mode=case['mode']
    with patch.object(api,'_open',return_value=response) as opened:
        try:
            if mode=='cancel':assert api.cancel(request)=={'cancel_requested':True}
            elif mode=='history':assert api.stored_messages(cid)==request['messages']
            else:
                got=api.complete(dict(request,stream=mode=='sse'))
                assert got.message['tool_calls']==[call]
            observed[case['name']]=True
        except chat.ProtocolError as exc:
            observed[case['name']]=str(exc)
        opened.assert_called_once()
result={'python':observed}
for name,location in cfg['sdks'].items():
    if not name.startswith('node-'):continue
    res=subprocess.check_output([cfg['node'],here/'replay.mjs',root,library,location,name[5:]],
        input=json.dumps(dict(cases=cases,request=request,cid=cid,call=call)).encode(),timeout=30)
    result[name]=json.loads(res)
for name,table in result.items():
    print(name,sum(x is True for x in table.values()),[(k,v) for k,v in table.items() if k.endswith('complete')])
Path(sys.argv[3]).open('x').write(json.dumps(dict(cases=cases,results=result),indent=2)+'\n')
