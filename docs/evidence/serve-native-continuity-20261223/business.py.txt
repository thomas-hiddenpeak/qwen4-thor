"""Native TLS with two independent principals. No retry, no external network."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
import time


def events(data):
    return [json.loads(line[5:]) for line in data.splitlines()
            if line.startswith(b'data:') and line[5:].strip()!=b'[DONE]']


def run(port,ca,keys,model,out,get,proc,ingress,pub):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[],requests=[],answers=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def watch(label):
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        status,cfg=get('/v1/config')
        assert status==200
        row=dict(label=label,ready=200,optional=metric('optional_memory_reserved_bytes'),
                 body=metric('request_body_bytes'),active=metric('structured_workers_active'),
                 started=metric('structured_workers_started_total'),reaped=metric('structured_workers_reaped_total'),
                 jobs=json.loads(cfg)['responses_background'],objects=json.loads(cfg)['application_state_health'])
        result['observations'].append(row)
        record()
        return row
    first=watch('ready')
    def idle(label):
        for i in range(60):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or
                    jobs['input_bytes'] or jobs['input_reserved_bytes'] or
                    r['optional']!=first['optional'] or r['started']!=r['reaped']):
                return
            time.sleep(.07)
        raise AssertionError(r)
    def ask(name,path,payload=None,tenant='alpha',expected=200):
        assert len(result['requests'])<12
        start=time.monotonic()
        method='GET' if payload is None else 'POST'
        body=None if payload is None else json.dumps(payload).encode()
        if body:(out/(name+'.json')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1',port,timeout=215,context=context)) as conn:
            conn.request(method,path,body,{'Authorization':'Bearer '+keys[tenant],'Content-Type':'application/json'})
            response=conn.getresponse()
            raw=response.read(2<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                                           status=response.status,elapsed=time.monotonic()-start,
                                           mime=response.getheader('Content-Type'),size=len(raw)))
            record()
            print(name,response.status,len(raw),flush=True)
            assert len(raw)<2<<20 and response.status==expected,(name,response.status,raw[:280])
            return raw
    for label in ('direct','program'):
        program=label=='program'
        name='program.txt' if program else 'release.txt'
        url='sandbox:/mnt/data/'+name
        value='rev'+str(pub['publication_revision'])+'-'+pub['primary'][:12]
        command='printf '+value+' > '+name+'; printf '+url
        tools=[dict(type='shell',environment={'type':'container_auto'})]
        if program:
            tools[0]['allowed_callers']=['programmatic']
            tools.insert(0,dict(type='programmatic_tool_calling'))
            code='const r = await tools.shell({commands:'+json.dumps([command])+'}); text(r.output[0].stdout);'
            prompt=('Call the programmatic tool once. Run the following exact JavaScript, '
                    'including the text() call. Use only the shell provided to that program.\n'+code)
        else:
            prompt='Use the shell once. Run the following exact command as a single commands array entry:\n'+command
        prompt+='\nAfter the tool finishes, answer only with the exact sandbox URL it printed. No formatting or punctuation.'
        payload=dict(model=model,temperature=0,reasoning={'effort':'none'},input=prompt,
                     max_output_tokens=400,max_tool_calls=2 if program else 1,
                     tool_choice={'type':tools[0]['type']},tools=tools,
                     store=True,stream=True,stream_options={'include_obfuscation':False})
        frames=events(ask(label,'/v1/responses',payload))
        assert frames and frames[-1]['type']=='response.completed',frames[-1].get('response',{}).get('error')
        response=frames[-1]['response']
        assert not any(k in json.dumps(frames) for k in ('blob_sha256','generated_files'))
        target='/v1/responses/'+response['id']
        stored=json.loads(ask(label+'-stored',target))
        replay=events(ask(label+'-replay',target+'?stream=true&include_obfuscation=false'))
        assert replay==frames and stored['output']==response['output']
        items=response['output']
        def one(kind,rows):
            matches=[item for item in rows if item['type']==kind]
            assert len(matches)==1,(kind,len(matches))
            return matches[0]
        call=one('shell_call',items)
        output=one('shell_call_output',items)
        assert call['action']['commands']==[command] and call['call_id']==output['call_id']
        assert output['output']==[dict(stdout=url,stderr='',outcome=dict(type='exit',exit_code=0))]
        if program:
            assert one('program',items)['call_id']==call['caller']['caller_id']
        else:assert call['caller']=={'type':'direct'}
        part=one('output_text',one('message',items)['content'])
        assert part['text'].strip()==url,repr(part['text'])
        ref=one('container_file_citation',part['annotations'])
        owner=call['environment']['container_id']
        assert ref['container_id']==owner and ref['filename']==name
        assert part['text'][ref['start_index']:ref['end_index']]==url
        emitted=one('response.output_text.annotation.added',frames)
        assert emitted['annotation']==ref and emitted['annotation_index']==0
        path='/v1/containers/'+owner+'/files/'+ref['file_id']
        resource=json.loads(ask(label+'-file',path))
        assert resource['container_id']==owner and resource['id']==ref['file_id']
        assert resource['path']=='/mnt/data/'+name and resource['source']=='assistant' and resource['bytes']==len(value)
        raw=ask(label+'-download',path+'/content')
        assert raw==value.encode()
        foreign=json.loads(ask(label+'-foreign',path+'/content',tenant='beta',expected=404))
        assert 'error' in foreign and value not in json.dumps(foreign)
        result['answers'].append(dict(label=label,id=response['id'],owner=owner,ref=ref,events=len(frames),
                                      sha256=hashlib.sha256(raw).hexdigest(),url=url,usage=response['usage']))
        idle(label)
    assert len({r['owner'] for r in result['answers']})==2 and len(result['requests'])==12
    return result
