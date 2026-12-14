import json
import ssl
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path


def run(port,ca,keys,model,out,get,proc,leaf,limitfd):
    from tools.serve_recovery.profile_requests import requests
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    start=counters()
    assert get('/readyz')[0]==200
    body=requests()['schema']
    assert body['model']==model and body['response_format']['json_schema']['strict']
    (out/'request.json').write_text(json.dumps(body))
    with closing(HTTPSConnection('127.0.0.1',port,timeout=85,
                                 context=ssl.create_default_context(cafile=ca))) as conn:
        conn.request('POST','/v1/chat/completions',json.dumps(body),
                     {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
        response=conn.getresponse()
        wire=response.read(1<<20)
        (out/'chat.wire').write_bytes(wire)
        assert response.status==200
    row=json.loads(wire)
    reply=row['choices'][0]
    content=json.loads(reply['message']['content'])
    assert content=={'answer':42} and reply['finish_reason']=='stop'
    assert get('/readyz')[0]==200 and proc.poll() is None and start==counters()
    info=dict(status='PASS',chat=dict(status=200,reply=content),pid=proc.pid,
              ready=[200,200],events=counters())
    (out/'business.json').write_text(json.dumps(info,indent=2)+'\n')
    return info
