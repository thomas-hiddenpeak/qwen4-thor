"""One native TLS Responses socket, real tools, and a private admission limit."""
import json
import os
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def memory(key):return int((leaf/('memory.'+key)).read_text())
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    def check():
        assert proc.poll() is None and get('/readyz')[0]==200
        assert Path('/proc',str(proc.pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def set_limit(value):
        assert value>=memory('current')+550*MIB
        raw=(str(value)+'\n').encode()
        os.lseek(limitfd,0,0)
        assert os.write(limitfd,raw)==len(raw) and memory('high')==value
    def watch(label):
        check()
        assert ingress.poll() is None
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        assert b'Reserved application body bytes (192 MiB cap).' in buf
        assert b'Shared reservations for large application bodies, JSON parsing' in buf
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),body=metric('request_body_bytes'),
                 realtime=metric("realtime_host_reserved_bytes"),
                 started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    import sys, hashlib
    sys.path.insert(0,str(Path(__file__).resolve().parent/'client'))
    import websockets
    from websockets.sync.client import connect
    assert websockets.__version__=='16.0'
    result.update(status='INCOMPLETE',client=websockets.__version__,requests=[])
    tool={'type':'function','name':'read_release_record',
          'description':'Read the device publication revision.','strict':True,
          'parameters':{'type':'object','properties':{},'required':[],'additionalProperties':False}}
    def create(lane,**fields):
        return json.dumps(dict(type='response.create',stream_id=lane,model=model,temperature=0,
                        reasoning={'effort':'none'},max_output_tokens=128,store=False,**fields),
                        separators=(',',':'))
    def idle(label,base):
        for i in range(80):
            obs=watch(label)
            if all(obs[k]==base[k] for k in ('optional','realtime','body','active')):return obs
            time.sleep(.05)
        raise RuntimeError(label+' reservations still held')
    def receive(sock,label,wire,deny=False):
        lane=json.loads(wire)['stream_id']
        (out/(label+'.request.json')).write_text(wire)
        result['requests'].append(dict(label=label,size=len(wire),sha256=hashlib.sha256(wire.encode()).hexdigest()))
        record()
        with (out/(label+'.events.jsonl')).open('x') as log:
            sock.send(wire)
            for index in range(450):
                raw=sock.recv(timeout=60)
                assert type(raw)==str
                print(raw,file=log,flush=True)
                event=json.loads(raw)
                if deny:
                    assert event['type']=='error' and event['status']==503 and event.get('stream_id')==lane,event
                    assert event['error']['code']=='body_capacity_exhausted',event
                    return event
                assert event.get('stream_id')==lane,event
                if event['type']=='response.created':watch(label+'_created')
                if event['type']=='response.completed':return event['response']
                assert event['type'] not in ('error','response.failed','response.incomplete'),event
        raise RuntimeError('Inbound event count exceeded')
    def answer(response):
        assert response['usage']['output_tokens']>0
        return ''.join(part.get('text','') for item in response['output']
                       if item['type']=='message' for part in item['content']).strip()
    try:
        ready=watch('ready')
        assert ready['body']==0
        with connect(f'wss://127.0.0.1:{port}/v1/responses',ssl=context,proxy=None,compression=None,
                     additional_headers={'Authorization':'Bearer '+keys['alpha']},open_timeout=15,
                     close_timeout=6,ping_interval=None,max_size=8*MIB) as sock:
            opened=watch('open')
            assert opened['realtime']>ready['realtime'] and opened['optional']>ready['optional']
            first=receive(sock,'lookup',create('work',tools=[tool],
                   instructions='Call read_release_record with {} to obtain the real revision.',
                   tool_choice={'type':'function','name':tool['name']},parallel_tool_calls=False,
                   input=' '*70000+'Please look up the actual device publication revision now.'))
            calls=[it for it in first['output'] if it['type']=='function_call']
            assert len(calls)==1 and calls[0]['name']==tool['name'] and json.loads(calls[0]['arguments'])=={}
            call_id=calls[0]['call_id']
            path=Path(__file__).resolve().parents[2]/'docs/evidence/serve-inference-contract-release-20261214/issued.json'
            data=path.read_bytes()
            revision=json.loads(data)['publication']['publication_revision']
            assert revision==782
            result.update(tool_reads=1,record_sha256=hashlib.sha256(data).hexdigest(),
                          revision=revision,call_id=call_id,tool_response=first['id'])
            idle('after_lookup',opened)
            wire=create('work',previous_response_id=first['id'],
                  instructions='Respond with only the numeric publication_revision from the returned tool result.',
                  tools=[tool],tool_choice='none',
                  input=[{'type':'function_call_output','call_id':call_id,
                          'output':json.dumps({'publication_revision':revision})}])
            assert len(wire.encode())<1024
            try:
                set_limit((memory('current')+1200*MIB+4095)&~4095)
                watch('limited')
                result['rejection']=receive(sock,'refused',wire,True)
                assert sock.ping(b'ready').wait(6)
                idle('after_refusal',opened)
            finally:
                set_limit(initial)
            watch('restored')
            same=receive(sock,'retry',wire)
            result.update(retry=same['id'],answer=answer(same))
            assert same['previous_response_id']==first['id']
            idle('after_retry',opened)
            other=receive(sock,'independent',create('other',
                input='What is 17 + 25? Reply with just the number.'))
            result.update(other=other['id'],arithmetic=answer(other))
            idle('after_independent',opened)
        end=idle('drained',ready)
        assert end['limit']==initial and end['events']==events
        assert re.search(rf'(?<!\d){revision}(?!\d)',result['answer']) and result['arithmetic']=='42'
        observed = {r['label']:r for r in result['observations']}
        assert observed['retry_created']['optional'] > opened['optional'] + 65536
        assert observed['independent_created']['optional'] == opened['optional']
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        record()
    return result
