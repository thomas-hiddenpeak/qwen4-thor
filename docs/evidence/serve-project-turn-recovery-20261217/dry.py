from pathlib import Path
import sys, tempfile, json, subprocess
from concurrent.futures import ThreadPoolExecutor
w = Path(__file__).resolve().parent
root = w.parents[1]
sys.path.insert(0,str(root))
from tools.examples.test_response_project_receipt import RecordedResponses
from tools.examples import response_project_receipt as app
sdks=json.loads((w/'paths.json').read_bytes())['sdks']
def run(sdk):
    with tempfile.TemporaryDirectory(dir=w) as d:
        job=Path(d)/'job'
        mock=RecordedResponses()
        def step(action,start=False,pending=False):
            if not start:
                body=app._load(job/'intent')['call']['body']
                mock.call['metadata']=body['metadata']
                mock.answer['metadata']=dict(body['metadata'],turn='answer')
            first=json.dumps(mock.progress(mock.call,'queued') if pending else mock.call)
            answer=''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in mock.events())
            wire={'call-get':first,'call-lookup':first,'call-create':first,'answer-create':answer,'answer-lookup':answer,'answer-get':json.dumps(mock.answer)}
            cfg=dict(action=action,start=start,path=str(job),allowance=2,token='fixture',url='https://q4t.invalid/v1',caps=mock.caps,config=mock.options,wire=wire)
            proc=subprocess.run([sdks[sdk],'-IB',w/'action.py'],input=json.dumps(cfg),capture_output=True,text=True,timeout=25)
            assert proc.returncode == (74 if action.startswith('drop') else 0),(sdk,action,proc.stderr[-1400:])
            return list(map(json.loads,proc.stdout.splitlines()))
        a=step('drop-call-create',True)
        b=step('resume',pending=True)
        c=step('drop-answer-create')
        d=step('resume')
        e=step('resume')
        assert b[-1]['pending']=='queued' and d[-1]['proof']==e[-1]['proof'] and d[-1]['proof']['publication_revision']==792
        rows=a+b+c+d+e
        req=[row['request'] for row in rows if 'request' in row]
        assert req==['call-create','call-lookup','call-get','answer-create','answer-lookup']
        assert sum('read' in r for r in rows)==1
        return dict(sdk=sdk,requests=req,processes=5,interrupted=2,revision=792)
with ThreadPoolExecutor(4) as pool:
    for result in pool.map(run,[k for k in sdks if k.startswith('python-')]):
        print(json.dumps(result))
