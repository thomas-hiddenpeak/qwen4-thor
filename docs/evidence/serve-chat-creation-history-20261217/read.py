"""Replay public Thor bodies with no real keys or sockets. Read from the extracted package."""
from email.message import Message
import io,json,sys
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
client=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(client))
from tools.examples import chat_client as chat
assert Path(chat.__file__).is_relative_to(client)
data=json.load(sys.stdin)
calls=[]
def response(name, method, url, payload, retry_key):
    req=data['requests'][name]
    parts=urlsplit(str(url))
    assert parts.netloc=='q4t.invalid' and method==req['method']
    assert parts.path==req['path'].split('?')[0]
    if method=='GET':
        assert parse_qs(parts.query)['q4t_history_id']==req['history']
    else:
        assert json.loads(payload)==dict(json.loads(data['wire'][name+'.request']),cancel_token='a'*64)
        assert retry_key==('key-'+req['keyed'] if req['keyed'] else None)
    calls.append(name)
    headers={'Content-Type':req['media'],'X-Q4T-Chat-History':req['history'][0]}
    raw=data['wire'][name+'.wire'].encode()
    assert req['bytes']==len(raw)
    headers['Content-Length']=str(len(raw))
    return raw,headers

caps=json.loads(data['wire']['capabilities.wire'])
history={}
names=['create-a','lookup-a','create-b','create-c','lookup-c','create-d']
if len(sys.argv)==2:
    label='standalone'
    api=chat.ChatClient('https://q4t.invalid/v1')
    def opening(req,timeout):
        raw,headers=response(queue.pop(0),req.get_method(),req.full_url,req.data,req.get_header('Idempotency-key'))
        obj=io.BytesIO(raw)
        obj.status=200
        obj.headers=Message()
        for k,v in headers.items():obj.headers[k]=v
        return obj
    api.opener.open=opening
else:
    import openai
    label='python-'+openai.__version__
    if openai.__version__.startswith('2.'):
        import httpx
    else:
        import httpx2 as httpx
    sys.path.extend(sys.argv[2:])
    from tools.serve_chat_storage.python_client import restore_stored_turn, stored_messages_validator
    validator=stored_messages_validator()
    def send(req):
        raw,headers=response(queue.pop(0),req.method,req.url,req.content,req.headers.get('idempotency-key'))
        return httpx.Response(200,content=raw,headers=headers)
    api=openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=0,
                      http_client=httpx.Client(transport=httpx.MockTransport(send)))

for name in names:
    kind=name[-1]
    queue=[name]
    body=dict(json.loads(data['wire']['create-'+kind+'.request']),cancel_token='a'*64)
    replay=name.startswith('lookup')
    key=data['requests'][name]['keyed']
    if label=='standalone':
        opts=dict(with_history_id=True)
        if key:opts.update(key='key-'+key,capabilities=caps)
        if replay:
            info=api.recover_stored_completion(body,expected_history_id=history['create-'+kind],**opts)
        elif key:
            info=api.create_stored_completion(body,**opts)
        else:
            info=api.complete(body,**opts)
        tag=info['history_id']
        completion=info['completion']
        assert completion.id==body['request_id'] and completion.usage['completion_tokens']>0
    else:
        options=dict(body)
        extensions={k:options.pop(k) for k in ('request_id','cancel_token','chat_template_kwargs')}
        if replay:extensions['q4t_replay_only']=True
        received=api.chat.completions.with_raw_response.create(**options,extra_body=extensions,
                  extra_headers={'Idempotency-Key':'key-'+key} if key else {})
        tag=received.headers['x-q4t-chat-history']
        parsed=received.parse()
        if body['stream']:
            chunks=list(parsed)
            assert chunks[-1].usage.completion_tokens>0 and len([q for v in chunks for q in v.choices if q.finish_reason=='stop'])==body.get('n',1)
        else:
            assert parsed.id==body['request_id'] and parsed.choices[0].message.content.strip()=='42'
    assert not queue and [tag]==data['requests'][name]['history']
    history[name]=tag
    if kind in ('b','c') and not replay:
        queue=['detail-'+kind,'messages-'+kind]
        if label=='standalone':
            turn=api.stored_turn(body['request_id'],body,expected_history_id=tag)
        else:
            turn=restore_stored_turn(api,body['request_id'],body,validator=validator,expected_history_id=tag)
        assert not queue and turn['history_id']==tag and turn['messages']==body['messages']
if label!='standalone':api.close()
print(json.dumps({label:dict(calls=calls,history=history)}))
