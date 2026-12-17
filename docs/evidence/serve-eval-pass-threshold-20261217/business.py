"""Two TLS clients, one managed backend, and stored Evals outputs."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from decimal import Decimal
import os
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf):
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
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),
                 started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        status,cfg=get('/v1/config')
        assert status==200
        row['jobs']=json.loads(cfg)['responses_background']
        row['objects']=json.loads(cfg)['application_state_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    def ask(name,tenant,path,expected,data=None):
        assert len(result['requests'])<29
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if data is not None:
            body=data if isinstance(data,bytes) else json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']='application/json'
            (out/(name+'.request')).write_bytes(body)
        method='GET' if body is None else 'POST'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=reply.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,bytes=len(body or b'')))
            record()
            assert reply.status==expected,(name,reply.status,raw[:250])
            if path.endswith('/report'):
                return raw.decode()
            return json.loads(raw,parse_float=Decimal)
    def idle(label):
        for i in range(70):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or jobs['input_bytes'] or
                    jobs['input_reserved_bytes'] or r['optional']!=first['optional']):
                return r
            time.sleep(.08)
        raise AssertionError(r)
    root='/v1/evals'
    row=dict(item=dict(reference='Qwen4 Thor deployment status'),sample=dict(output_text='Qwen4 Thor project status'))
    sample=dict(data_source=dict(type='jsonl',source=dict(type='file_content',content=[row])))
    def similarity(name,limit,metric='cosine',a='{{sample.output_text}}',b='{{item.reference}}'):
        return dict(name=name,type='text_similarity',pass_threshold=limit,evaluation_metric=metric,input=a,reference=b)
    def execute(prefix,criteria,expected):
        data=dict(name='Project check',data_source_config=dict(type='custom',item_schema=dict(type='object')),testing_criteria=criteria)
        raw=json.dumps(data,separators=(',',':'))
        for criterion in criteria:
            text=criterion['pass_threshold']
            assert re.fullmatch('[0-9]+[.][0-9]+',text)
            raw=raw.replace('"pass_threshold":"'+text+'"','"pass_threshold":'+text)
        definition=ask(prefix+'-create','alpha',root,201,raw.encode())
        assert [v['pass_threshold'] for v in definition['testing_criteria']]==[Decimal(c['pass_threshold']) for c in criteria]
        base=root+'/'+definition['id']+'/runs'
        start=ask(prefix+'-run','alpha',base,201,sample)
        path=base+'/'+start['id']
        for index in range(8):
            time.sleep(min(.25*2**index,3))
            value=ask(prefix+'-poll'+str(index),'alpha',path,200)
            if value['status'] not in ('queued','in_progress'):break
        assert value['status']=='completed',value.get('error')
        page=ask(prefix+'-page','alpha',path+'/output_items',200)
        assert not page['has_more']
        item,=page['data']
        usage,=value['per_model_usage']
        assert usage['model_name']=='qwen3-embedding-0.6b' and usage['invocation_count']==sum(c.get('evaluation_metric')=='cosine' for c in criteria)
        assert usage['total_tokens']==usage['prompt_tokens']>0
        assert item['status']==('pass' if all(expected) else 'fail')
        assert value['result_counts']==dict(total=1,errored=0,passed=int(all(expected)),failed=int(not all(expected)))
        assert len(item['results'])==len(criteria)==len(expected)
        for g,c,ok in zip(item['results'],criteria,expected,strict=True):
            assert g['name']==c['name'] and g['passed'] is ok and ok==(g['score']>=Decimal(c['pass_threshold'])),g
        totals=[dict(testing_criteria=c['name'],passed=int(ok),failed=int(not ok))
                for c,ok in zip(criteria,expected,strict=True)]
        assert totals==value['per_testing_criteria_results']
        return path,item
    first=watch('baseline')
    _,control=execute('control',[similarity('meaning','0.0')],[True])
    score=control['results'][0]['score']
    assert Decimal('0.01')<score<1
    higher=score+Decimal('1e-22')
    assert score<higher and float(score)==float(higher)
    criteria=[]
    for index,name in enumerate(('equal','above')):
        criteria.append(similarity('cosine-'+name,format([score,higher][index],'f')))
        threshold=['0.50','0.50000000000000001'][index]
        criteria.append(dict(name='python-'+name,type='python',pass_threshold=threshold,
                             source='def grade(sample,item):\n return 0.5'))
        criteria.append(similarity('match-'+name,threshold,'fuzzy_match','ab','ac'))
        criteria.append(similarity('meteor-'+name,['0.93750','0.93750000000000001'][index],
                                   'meteor','blue car','blue auto'))
    path,item=execute('test',criteria,[True]*4+[False]*4)
    assert item['results'][0]['score']==item['results'][4]['score']==score
    items=path+'/output_items'
    ask('crossrun','beta',path,404)
    ask('crossitem','beta',items+'/'+item['id'],404)
    assert ask('fail','alpha',items+'?status=fail',200)['data']==[item]
    assert ask('pass','alpha',items+'?status=pass',200)['data']==[]
    report=ask('report','alpha',path+'/report',200)
    assert all(c['name']+'</th><td>'+('1</td><td>0' if i<4 else '0</td><td>1')+'</td>' in report for i,c in enumerate(criteria))
    idle('scored')
    chat=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
              temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
    result['answers']={'online':choice['message']['content'].strip()}
    assert ask('detail','alpha',items+'/'+item['id'],200)==item
    last=idle('complete')
    assert last['generated']>first['generated'] and counters()==events
    assert result['answers']=={'online':'42'} and choice['finish_reason']=='stop'
    result.update(status='PASS',cosine=str(score),above=str(higher))
    record()
    return result
