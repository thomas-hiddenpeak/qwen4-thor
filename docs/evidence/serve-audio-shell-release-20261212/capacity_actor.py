"""One Responses generation per capacity combines scoped command I/O with actual native audio."""
import array
import base64
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import secrets
import ssl


def journal_frames(wire):
    frames = wire.split(b'\r\n\r\n')
    if frames[-1] != b'':
        raise ValueError('incomplete SSE frame')
    return tuple(frame for frame in frames[:-1] if frame != b': keep-alive')


def run(port, ca, keys, model, capacity, out):
    ctx=ssl.create_default_context(cafile=ca)
    recorded={}
    requests=[]
    def request(label, method, path, payload=None, *, media='application/json',role='alpha',want=200):
        conn=HTTPSConnection('127.0.0.1',port,context=ctx,timeout=160)
        headers={'Authorization':'Bearer '+keys[role]}
        if payload is not None:
            headers['Content-Type']=media
            if not isinstance(payload,bytes): payload=json.dumps(payload).encode()
        try:
            conn.request(method,'/v1'+path,payload,headers)
            reply=conn.getresponse();data=reply.read(8*1024*1024)
            recorded[label]=data.decode()
            (out/(label+'.wire.gz')).write_bytes(gzip.compress(data,mtime=0))
            requests.append({'name':label,'http_status':reply.status,'sha256':hashlib.sha256(data).hexdigest()})
            assert len(data)<8*1024*1024 and reply.status==want,(label,reply.status,data[:350])
            return data
        finally:
            conn.close()
    container=json.loads(request('container','POST','/containers',{'name':'audio-shell-proof'}))['id']
    files='/containers/'+container+'/files'
    phrase='Hello, '+secrets.choice(['Cedar','Maple','Willow','Clover','Robin','Amber'])+'.'
    boundary='q4t-release-file'
    upload=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="proof.txt"\r\n'
            f'Content-Type: text/plain\r\n\r\n{phrase}\r\n--{boundary}--\r\n').encode()
    result=json.loads(request('upload','POST',files,upload,media='multipart/form-data; boundary='+boundary))
    assert result['path']=='/mnt/data/proof.txt'
    env={'type':'container_reference','container_id':container}
    program=capacity=='primary'
    shell={'type':'shell','environment':env,'allowed_callers':['programmatic' if program else 'direct']}
    tools=([{'type':'programmatic_tool_calling'}] if program else [])+[shell]
    command='cat proof.txt'
    code='const r = await tools.shell({commands:["cat proof.txt"]}); text(r.output[0].stdout);'
    prompt=(('Run the programmatic tool once with this exact JavaScript: '+code) if program else
            ('Call the shell once and run the exact command: '+command))
    prompt+='\nThen reply with exactly the sentence you read, including punctuation.'
    body=dict(model=model,input=prompt,temperature=0,max_output_tokens=1600,reasoning={'effort':'none'},
              tools=tools,tool_choice={'type':tools[0]['type']}, max_tool_calls=2 if program else 1,
              q4t_audio={'voice':'Ryan','format':'pcm16'},stream=True,store=True,
              stream_options={'include_obfuscation':False})
    raw=request('live','POST','/responses',body)
    events=[]
    for frame in raw.replace(b'\r\n',b'\n').split(b'\n\n'):
        if not frame.strip() or frame.startswith(b':'):continue
        header,line=frame.splitlines();e=json.loads(line.removeprefix(b'data: '))
        assert header==('event: '+e['type']).encode();events.append(e)
    types=[v['type'] for v in events]
    assert [v['sequence_number'] for v in events]==list(range(len(events)))
    assert types[-1]=='response.completed',(types[-1],events[-1].get('response',{}).get('error'))
    response=events[-1]['response']
    path='/responses/'+response['id']
    assert response==json.loads(request('stored','GET',path))
    replay=request('replay','GET',path+'?stream=true&include_obfuscation=false')
    assert journal_frames(raw)==journal_frames(replay)
    foreign=json.loads(request('foreign','GET',path,role='beta',want=404))
    assert foreign['error']['code']=='object_not_found'
    by={o['type']:o for o in response['output']}
    call, output=by['shell_call'],by['shell_call_output']
    assert call['action']['commands']==[command] and call['environment']==env
    assert call['call_id']==output['call_id'] and output['output']==[
        {'stdout':phrase,'stderr':'','outcome':{'type':'exit','exit_code':0}}]
    if program:
        assert by['program_output']['result']==phrase
        assert call['caller']==output['caller']=={'type':'program','caller_id':by['program']['call_id']}
    else:
        assert call['caller']==output['caller']=={'type':'direct'} and 'program' not in by
    assert all(t in types for t in ('response.shell_call_output_content.delta',
        'response.shell_call_output_content.done','response.audio.delta','response.audio.done',
        'response.audio.transcript.delta','response.audio.transcript.done'))
    audio=response['q4t_audio']
    transcript=''.join(v['delta'] for v in events if v['type']=='response.audio.transcript.delta')
    encoded=''.join(v['delta'] for v in events if v['type']=='response.audio.delta')
    data=base64.b64decode(encoded,validate=True)
    assert transcript==audio['transcript']==phrase and any(p.get('text')==phrase for p in by['message']['content'])
    assert audio['data']==encoded and len(data)>4800 and len(data)%2==0 and len(set(data))>8
    samples=array.array('h',data)
    rms=(sum(float(v)*v for v in samples)/len(samples))**0.5
    assert len(samples)>=2400 and rms>30 and min(samples)<-50 and max(samples)>50
    assert hashlib.sha256(data).hexdigest()==audio['sha256']
    (out/'http.json.gz').write_bytes(gzip.compress(json.dumps(recorded,separators=(',',':')).encode(),mtime=0))
    return dict(model_requests=1,requests=len(requests),endpoint_receipts=requests,capacity=capacity,
                caller=call['caller']['type'],id=response['id'],call_id=call['call_id'],proof=phrase,
                answer=transcript,pcm_bytes=len(data),pcm_sha256=audio['sha256'],events=len(events),
                replay_matches=True,foreign_status=404)
