"""Run one bounded customer workflow against a program-authorized Python container."""
import gzip
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
from pathlib import Path
import secrets
import ssl
import sys

HERE=Path(__file__).resolve().parent
PREVIOUS=HERE.parent/'serve-responses-audio-20261212'
sys.path.insert(0,str(PREVIOUS))
spec=importlib.util.spec_from_file_location('native_thor',PREVIOUS/'device.py')
driver=importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)

def events(raw):
    result=[]
    for row in raw.replace(b'\r\n',b'\n').split(b'\n\n'):
        if not row.strip() or row.startswith(b':'):continue
        name,data=row.splitlines()
        assert data.startswith(b'data: ')
        event=json.loads(data[6:])
        assert name==('event: '+event['type']).encode() and event['sequence_number']==len(result)
        result.append(event)
    assert result[-1]['type']=='response.completed'
    return result

def business(port,ca,keys,sdks,out):
    receipts=[]
    context=ssl.create_default_context(cafile=ca)
    secret=secrets.token_urlsafe(30)
    proof='project-'+secrets.token_hex(9)
    def call(label,method,path,body=None,owner='alpha',status=200,content='application/json'):
        headers={'Authorization':'Bearer '+keys[owner]}
        if body is not None:
            headers['Content-Type']=content
            if not isinstance(body,bytes):body=json.dumps(body).encode()
        with_conn=HTTPSConnection('127.0.0.1',port,context=context,timeout=140)
        try:
            with_conn.request(method,'/v1'+path,body,headers);res=with_conn.getresponse(); raw=res.read(8<<20)
            assert len(raw)<8<<20 and all(x.encode() not in raw for x in (secret,*keys.values()))
            assert b'"domain_secrets"' not in raw
            (out/(label+'.wire.gz')).write_bytes(gzip.compress(raw,mtime=0))
            receipts.append(dict(name=label,status=res.status,sha256=hashlib.sha256(raw).hexdigest()))
            assert res.status==status,(label,res.status)
            return raw
        finally:with_conn.close()
    boundary='q4t'+secrets.token_hex(12)
    upload=(f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
            f'Content-Type: text/plain\r\n\r\n{proof}\n\r\n--{boundary}--\r\n').encode()
    file=json.loads(call('file','POST','/files',upload,content='multipart/form-data; boundary='+boundary))['id']
    policy=dict(type='allowlist',allowed_domains=['release.test'])
    declaration=dict(type='code_interpreter',allowed_callers=['programmatic'],container=dict(type='auto',file_ids=[file],
        network_policy=dict(policy,domain_secrets=[dict(name='RELEASE_KEY',domain='release.test',value=secret)])))
    tools=[dict(type='programmatic_tool_calling'),declaration]
    python="with open('/mnt/data/count','a') as f: f.write('X')\nprint(open('/mnt/data/release.txt').read().strip())"
    js='const r=await tools.code_interpreter({code:'+json.dumps(python)+'}); text(r.logs.trim());'
    envelope=dict(model='qwen3.8-flash-next',tools=tools,temperature=0,reasoning={'effort':'none'},max_output_tokens=550,
        max_tool_calls=2,store=True,include=['code_interpreter_call.outputs'],stream_options={'include_obfuscation':False},stream=True)
    start=events(call('initial','POST','/responses',dict(envelope,tool_choice={'type':'programmatic_tool_calling'},
        input='Use a single JavaScript program with exactly the following code. Then give only its result.\n'+js)))
    response=start[-1]['response']
    def one(output,kind):v,=[x for x in output if x['type']==kind];return v
    output=response['output']; program=one(output,'program'); child=one(output,'code_interpreter_call')
    assert not {'caller','call_id'}.intersection(child) and child['id'].startswith('ci_p_') and child['outputs'][0]['logs'].strip()==proof
    assert one(output,'program_output')['result']==proof and child['status']=='completed'
    assert one(output,'message')['content'][0]['text'].strip()==proof
    route='/responses/'+response['id']
    assert json.loads(call('stored','GET',route+'?include[]=code_interpreter_call.outputs'))==response
    assert events(call('replay','GET',route+'?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false'))==start
    call('foreign','GET',route,owner='beta',status=404)
    again=events(call('resume','POST','/responses',dict(envelope,tool_choice='none',input=[program])))
    following=again[-1]['response']['output']
    assert one(following,'code_interpreter_call')==child and one(following,'program_output')==one(output,'program_output')
    cid=child['container_id']; info=json.loads(call('container','GET','/containers/'+cid))
    assert info['network_policy']==policy
    files=json.loads(call('files','GET','/containers/'+cid+'/files'))['data']
    counter,=[v for v in files if v['path']=='/mnt/data/count']
    assert call('count','GET','/containers/'+cid+'/files/'+counter['id']+'/content')==b'X'
    assert len(receipts)==9
    return dict(proof=proof,response=response['id'],resume=again[-1]['response']['id'],file=file,container=cid,
                call=child['id'],program=program['call_id'],frames=len(start),resume_frames=len(again),requests=receipts,
                generated_responses=2,committed_counter='X',stored_tools_private=True,foreign_status=404)

if __name__=='__main__':
    driver.run=business
    driver.main()
