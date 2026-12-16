"""Each SDK resumes only the original record after a forced client exit."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sys,tempfile,json,subprocess
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.examples.test_response_project_receipt import RecordedResponses
from tools.examples import response_project_receipt as app
sdks=json.loads((w/'paths.json').read_bytes())['sdks']
names=[k for k in sdks if k.startswith('python-')]

def replay(n):
    sender,reader=names[n],names[(n+1)%len(names)]
    with tempfile.TemporaryDirectory(dir=w) as d:
        job=Path(d)/'job'
        mock=RecordedResponses()
        def step(sdk,action,start=False,change=None):
            if not start:
                body=app._load(job/'intent')['call']['body']
                mock.call['metadata']=body['metadata']
                mock.answer['metadata']=dict(body['metadata'],turn='answer')
            first=json.dumps(mock.progress(mock.call,'queued') if start else mock.call)
            frames=mock.events()
            frames[4]['delta']='7'
            answer=''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in frames)
            resource=deepcopy(mock.answer)
            if change=='id':
                resource['output'][0]['id']='msg_different'
            if change=='text':
                resource['output'][0]['content'][0]['text']='892'
            wire={'call-get':first,'call-create':first,'answer-create':answer,'answer-get':json.dumps(resource)}
            cfg=dict(action=action,start=start,path=str(job),allowance=2,token='fixture',
                     url='https://q4t.invalid/v1',caps=mock.caps,config=mock.options,wire=wire)
            proc=subprocess.run([sdks[sdk],'-IB',w/'action.py'],input=json.dumps(cfg),capture_output=True,text=True,timeout=25)
            assert proc.returncode == (74 if action=='cut-delta' else 0),(sdk,action,proc.stderr[-1200:])
            return list(map(json.loads,proc.stdout.splitlines()))
        a=step(reader,'start',True)
        b=step(sender,'cut-delta')
        assert a[-1]['pending']=='queued' and b[-1]['committed']['delta']=='7'
        before=(job/'answer-events').read_bytes()
        c=step(reader,'reject',change='id')
        d=step(reader,'reject',change='text')
        assert not (job/'final').exists() and (job/'answer-events').read_bytes()==before
        assert c[-1]['rejected']==d[-1]['rejected']=='ResponseStreamProtocolError' and c[-1]['pid']!=d[-1]['pid']
        f=step(reader,'resume')
        g=step(sender,'resume')
        assert f[-1]['proof']==g[-1]['proof'] and f[-1]['proof']['publication_revision']==792
        rows=a+b+c+d+f+g
        req=[row['request'] for row in rows if 'request' in row]
        assert req==['call-create','call-get','answer-create','answer-get','answer-get','answer-get']
        assert sum('read' in r for r in rows)==1
        return dict(sender=sender,reader=reader,requests=req,processes=6,interrupted=1,reads=1,
                    conflicts=['id','text'],prefix='7',revision=792,offline=True)
with ThreadPoolExecutor(4) as pool:
    for result in pool.map(replay,range(len(names))):print(json.dumps(result),flush=True)
