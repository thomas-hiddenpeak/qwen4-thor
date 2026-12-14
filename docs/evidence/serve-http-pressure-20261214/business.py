"""Keep one established operations channel open and exhaust a private task domain."""
from contextlib import closing
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import time


def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd,ops):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def health():
        assert get('/readyz')[0]==200
        assert proc.poll() is None and ingress.poll() is None
        for pid in (proc.pid,ingress.pid,os.getpid()):
            assert Path('/proc',str(pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def tasks(key):return int((leaf/('pids.'+key)).read_text())
    def snapshot(label):
        events={k:int(v) for k,v in (s.split() for s in (leaf/'pids.events').read_text().splitlines())}
        memory={k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
        result['observations'].append(dict(label=label,limit=tasks('max'),current=tasks('current'),
                                           events=events,memory=memory))
        record()
    def set_limit(value):
        assert value in (1,512)
        raw=(str(value)+'\n').encode()
        os.lseek(limitfd,0,0)
        assert os.write(limitfd,raw)==len(raw) and tasks('max')==value
    def counters():
        status,data=get('/metrics')
        assert status==200
        return {name:int(re.search('^q4t_'+name+'_total[{]kind="unclassified"[}] ([0-9]+)$',
                                   data.decode(), re.M)[1]) for name in ('connection_rejections','operations_connection_rejections')}
    def live(kept):
        kept.request('GET','/livez',headers={'Connection':'keep-alive'})
        resp=kept.getresponse()
        data=resp.read()
        assert resp.status==200 and kept.sock is not None
        return dict(status=resp.status,body=json.loads(data),local_port=kept.sock.getsockname()[1])
    def tls():
        return HTTPSConnection('127.0.0.1',port,timeout=40,context=context)
    def send(conn,tenant,label,stream):
        body=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                  temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=stream)
        (out/(label+'.json')).write_text(json.dumps(body))
        conn.request('POST','/v1/chat/completions',json.dumps(body),
                     {'Authorization':'Bearer '+keys[tenant],'Content-Type':'application/json'})
        response=conn.getresponse()
        data=response.read(1<<20)
        (out/(label+'.wire')).write_bytes(data)
        result[label]=dict(status=response.status,content_type=response.getheader('Content-Type'),tenant=tenant)
        record()
        return response.status,data
    health()
    assert tasks('max')==512
    result['before']=counters()
    with closing(HTTPConnection('127.0.0.1',ops,timeout=5)) as kept,closing(tls()) as client:
        result['held_before']=live(kept)
        client.connect()
        snapshot('before')
        try:
            set_limit(1)
            snapshot('constrained')
            status,raw=get('/readyz')
            (out/'operations.wire').write_bytes(raw)
            result['operations']=status
            record()
            result['held_during']=live(kept)
            status,data=send(client,'alpha','denied',False)
            snapshot('rejected')
            assert proc.poll() is None and ingress.poll() is None
        finally:
            set_limit(512)
            snapshot('restored')
        result['held_after']=live(kept)
        record()
    health()
    with closing(tls()) as conn:
        status,data=send(conn,'alpha','retry',False)
        assert status==200
        choice=json.loads(data)['choices'][0]
        assert choice['finish_reason']=='stop' and choice['message']['content'].strip()=='42'
    with closing(tls()) as conn:
        status,data=send(conn,'beta','stream',True)
        assert status==200
        rows=[row[6:] for row in data.splitlines() if row.startswith(b'data: ')]
        assert rows[-1]==b'[DONE]' and rows.count(b'[DONE]')==1
        choices=[v for row in rows[:-1] for v in json.loads(row)['choices']]
        assert ''.join(c['delta'].get('content') or '' for c in choices).strip()=='42'
        assert [c['finish_reason'] for c in choices if c.get('finish_reason')]==['stop']
    result['after']=counters()
    health()
    snapshot('complete')
    assert result['operations']==503 and json.loads((out/'operations.wire').read_bytes())['error']['code']=='operations_capacity_exhausted'
    assert result['denied']['status']==503 and json.loads((out/'denied.wire').read_bytes())['error']['code']=='capacity_exhausted'
    assert len({result['held_'+x]['local_port'] for x in ('before','during','after')})==1
    assert all(result['after'][k]==v+1 for k,v in result['before'].items())
    assert result['observations'][2]['events']['max']>=result['observations'][0]['events']['max']+2
    assert not any(any(row['memory'].values()) for row in result['observations'])
    result['status']='PASS'
    record()
    return result
