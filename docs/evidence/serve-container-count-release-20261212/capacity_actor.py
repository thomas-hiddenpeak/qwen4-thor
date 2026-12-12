"""One real Python tool call with stored read, SSE replay, container and tenant checks."""
import gzip
import hashlib
import json
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
import secrets
import ssl

def frames(raw):
    events=[]
    for block in raw.replace(b'\r\n',b'\n').split(b'\n\n'):
        if not block.strip() or block==b': keep-alive': continue
        name,data=block.splitlines()
        assert data.startswith(b'data: ')
        event=json.loads(data[6:])
        assert name==('event: '+event['type']).encode()
        events.append(event)
    return events

def run(port, ca, keys, model, capacity, out):
    context=ssl.create_default_context(cafile=ca) if ca else None
    captured,requests={},[]
    private=secrets.token_urlsafe(32)
    def request(label,method,path,body=None,media='application/json',role='alpha',want=200):
        conn=(HTTPSConnection('127.0.0.1',port,context=context,timeout=120) if ca else HTTPConnection('127.0.0.1',port,timeout=120))
        try:
            headers={'Authorization':'Bearer '+keys[role]}
            if body is not None:
                headers['Content-Type']=media
                if not isinstance(body,bytes):body=json.dumps(body).encode()
            conn.request(method,'/v1'+path,body,headers)
            resp=conn.getresponse()
            raw=resp.read(8 << 20)
            assert len(raw)<8 << 20 and all(k.encode() not in raw for k in (*keys.values(),private))
            assert b'"domain_secrets"' not in raw
            (out/(label+'.wire.gz')).write_bytes(gzip.compress(raw,mtime=0))
            if resp.status!=want:raise ValueError(f'{label} status {resp.status}, expected {want}')
            requests.append(dict(name=label,http_status=resp.status,sha256=hashlib.sha256(raw).hexdigest()))
            captured[label]=raw.decode()
            return raw
        finally:conn.close()
    phrase='rev766-'+secrets.token_hex(6)
    boundary='q4t'+secrets.token_hex(12)
    upload=(f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
            f'Content-Type: text/plain\r\n\r\n{phrase}\n\r\n--{boundary}--\r\n').encode()
    file=json.loads(request('file','POST','/files',upload,media='multipart/form-data; boundary='+boundary))
    public_policy=dict(type='allowlist',allowed_domains=['release.test'])
    policy=dict(public_policy,domain_secrets=[dict(name='RELEASE_KEY',domain='release.test',value=private)])
    tool=dict(type='code_interpreter',container=dict(type='auto',network_policy=policy,file_ids=[file['id']]))
    prompt=("Call the Python code interpreter once with this exact code:\n"
            "print(open('/mnt/data/release.txt').read().strip())\nThen answer only with the printed text.")
    body=dict(model=model,input=prompt,tools=[tool],tool_choice={'type':'code_interpreter'},temperature=0,
              reasoning={'effort':'none'},max_tool_calls=1,max_output_tokens=320,store=True,stream=True,
              include=['code_interpreter_call.outputs'],stream_options={'include_obfuscation':False})
    stream=frames(request('python','POST','/responses',body))
    assert stream[-1]['type']=='response.completed' and [e['sequence_number'] for e in stream]==list(range(len(stream)))
    response=stream[-1]['response']
    assert response['tools'][0]['container']['network_policy']==public_policy
    py,=[i for i in response['output'] if i['type']=='code_interpreter_call']
    msg,=[i for i in response['output'] if i['type']=='message']
    answer=''.join(part['text'] for part in msg['content'] if part['type']=='output_text').strip()
    assert py['status']=='completed' and py['outputs'][0]['logs'].strip()==answer==phrase
    route='/responses/'+response['id']
    assert json.loads(request('stored','GET',route+'?include[]=code_interpreter_call.outputs'))==response
    replay=frames(request('replay','GET',route+'?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false'))
    assert replay==stream
    request('foreign','GET',route,role='beta',want=404)
    container=json.loads(request('container','GET','/containers/'+py['container_id']))
    assert container['network_policy']==public_policy
    (out/'http.json.gz').write_bytes(gzip.compress(json.dumps(captured,separators=(',',':')).encode(),mtime=0))
    return dict(model_requests=1,requests=len(requests),endpoint_receipts=requests,capacity=capacity,
                caller='direct',id=response['id'],call_id=py['id'],container=py['container_id'],file=file['id'],
                proof=phrase,answer=answer,stored_tools_private=True,events=len(stream),replay_matches=True,foreign_status=404)
