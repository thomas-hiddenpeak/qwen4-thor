"""Private TLS checks of source admission, durable membership and generation."""
import base64
import json
from pathlib import Path
import ssl
import sys
import time

import httpx2 as httpx

here=Path(__file__).resolve().parent
cfg=json.load(sys.stdin)
out=Path(cfg['out'])
origin='https://127.0.0.1:'+str(cfg['port'])
ctx=ssl.create_default_context(cafile=cfg['ca'])
result=dict(status='PENDING',requests=[],sdk_requests=0,answers={},errors=[],
            model_pid=cfg['model_pid'],ingress_pid=cfg['ingress_pid'])


def save():
    (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')


def ask(name,method,path,status,data=None,tenant='alpha',param=None):
    assert len(result['requests']) < 21
    time.sleep(.14)
    with httpx.Client(verify=ctx,trust_env=False,timeout=40,follow_redirects=False) as client:
        request=client.build_request(method,origin+path,json=data,headers={
            'Authorization':'Bearer '+cfg['keys'][tenant]})
        response=client.send(request)
        raw=response.read()
        assert len(raw)<65536 and not any(v.encode() in raw for v in cfg['keys'].values())
        assert not (out/(name+'.wire')).exists()
        (out/(name+'.wire')).write_bytes(raw)
        if data is not None:
            (out/(name+'.request')).write_bytes(request.content)
        payload=response.json()
    error=payload.get('error') or {}
    result['requests'].append(dict(name=name,path=path,method=method,tenant=tenant,
                                   status=response.status_code,code=error.get('code'),
                                   param=error.get('param')))
    if response.status_code!=status or (param is not None and (
            error.get('param')!=param or error.get('code')!='invalid_request')):
        result['errors'].append([name,response.status_code,error,status,param])
    save()
    return payload


model=cfg['model']
root='/v1/conversations'
image=dict(type='input_image', detail='auto')
file=dict(type='input_file')
inline='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPYoiECAAKEAPFkHeRLAAAAAElFTkSuQmCC'
def user(part):
    return dict(role='user',content=[part])


bad=dict(image,image_url=inline,file_id='file_x')
ask('create-invalid','POST',root,400,dict(items=[user(bad)]),param='items[0].content[0]')
conversation=ask('create','POST',root,200,dict(items=[dict(role='user',content='Initial note')]))
cid=conversation['id']
items=root+'/'+cid+'/items'
start=ask('start','GET',items,200)
assert len(start['data'])==1
for name,part,param in [
    ('no-image',image,''),('two-sources',bad,''),
    ('bad-id',dict(file,file_id='bad/file'),'.file_id'),
    ('credentials',dict(image,image_url='https://user@example.invalid/a'),'.image_url'),
    ('bad-file',dict(file,file_data='data:text/plain;base64,AB=='),'.file_data'),
    ('bad-image',dict(image,image_url='data:image/png;base64,AB=='),'.image_url')]:
    batch=[dict(role='user',content='must never be committed'),user(part)]
    ask(name,'POST',items,400,dict(items=batch),param='items[1].content[0]'+param)
unchanged=ask('unchanged','GET',items,200)
assert unchanged==start
ask('foreign','GET',items,404,tenant='beta')
for name,path in [('response','/v1/responses'),('count','/v1/responses/input_tokens'),
                  ('compact','/v1/responses/compact')]:
    ask(name+'-invalid','POST',path,400,dict(model=model,input=[user(bad)]),
        param='input[0].content[0]')
record=json.loads((here.parents[1]/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())['publication']
text=json.dumps(dict(publication_revision=record['publication_revision'],desired=record['desired']))
source='data:text/plain;base64,'+base64.b64encode(text.encode()).decode()
document=user(dict(file,file_id=None,filename='release.txt',file_data=source))
saved=ask('append-file','POST',items,200,dict(items=[document]))
assert saved['data'][0]['content'][0]['file_data']==source
question='Return only the decimal publication_revision from release.txt.'
answer=ask('use-file','POST','/v1/responses',200,dict(model=model,
    input=[dict(type='item_reference',id=saved['first_id']),dict(role='user',content=question)],
    temperature=0,reasoning=dict(effort='none'),max_output_tokens=64))
result['answers']['file']=''.join(part.get('text','') for row in answer.get('output',[])
    if row['type']=='message' for part in row['content'] if part['type']=='output_text').strip()
save()
posted=ask('append-image','POST',items,200,dict(items=[user(dict(image,file_id=None,image_url=inline))]))
link=items+'/'+posted['first_id']
masked=ask('masked','GET',link,200)
visible=ask('include','GET',link+'?include%5B%5D=message.input_image.image_url',200)
assert masked['content'][0]['image_url'] is None
assert visible['content'][0]['image_url']==inline
ask('delete','DELETE',root+'/'+cid,200)
chat=ask('chat','POST','/v1/chat/completions',200,dict(model=model,temperature=0,seed=42,
    messages=[dict(role='user',content='Return only the decimal revision from this q4t release record. '+text)],
    max_tokens=32,stream=False,chat_template_kwargs=dict(enable_thinking=False)),tenant='beta')
result['answers']['chat']=chat['choices'][0]['message']['content'].strip()
save()
assert chat['choices'][0]['finish_reason']=='stop' and answer.get('status')=='completed'
assert set(result['answers'].values())=={str(record['publication_revision'])},result['answers']
assert len(result['requests'])==21 and not result['errors'],result['errors']
result['status']='PASS'
save()
