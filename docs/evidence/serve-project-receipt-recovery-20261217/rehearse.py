"""Offline request serialization and close checks. No device or network."""
from concurrent.futures import ThreadPoolExecutor
import json, sys, gzip, tempfile
from pathlib import Path
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path[:0]=[str(root),str(w)]
from processes import modes, sdk_request
from tools.examples import response_project_receipt as lookup
src=root/'docs/evidence/serve-responses-creation-receipt-20261217/observation.json.gz'
wire=json.load(gzip.open(src))['after']['business']['wire']
caps=dict(responses=dict(creation_receipt=json.loads(wire['capabilities'])['responses']['creation_receipt']))
def bind(resource,body):
    for name in ('background','max_output_tokens','metadata','parallel_tool_calls','tools',
                 'tool_choice','instructions','previous_response_id'):
        resource[name]=body.get(name)
    return resource
def rehearsal(row):
    name,mode,cfg=row
    try:
        reply=sdk_request(name,mode,cfg)
        assert reply['transport']=='fixture'
        if mode=='abandon':assert reply['closed_unread']
        else:assert reply['resource']['id']==cfg['expected']
        print(name,mode,cfg['body']['stream'],'pass',flush=True)
        return True
    except Exception as ex:
        print(name,mode,cfg['body']['stream'],str(ex)[-1300:],flush=True)
        return False
with tempfile.TemporaryDirectory(dir=w) as d:
    p=Path(d)/'op'
    one=lookup.prepare(p,scope='local',model='qwen3.8-flash-next',record='docs/evidence/local/issued.json',sha256='f'*64)
    obj=bind(json.loads(wire['background-detail']),one['body'])
    obj['output']=[dict(type='function_call',name='read_release_record',status='completed',arguments='{}',id='fc_1',call_id='call_fixture')]
    lookup._read_revision=lambda intent:dict(publication_revision=42,sha256='f'*64)
    two=lookup.answer_request(p,scope='local',resource=obj)[0]
    def rewrite(line):
        if not line.startswith('data: '):return line
        event=json.loads(line[6:])
        if 'response' in event:bind(event['response'],two['body'])
        return 'data: '+json.dumps(event)+'\r\n'
    stream=''.join(map(rewrite,wire['sse-0'].splitlines(keepends=True)))
    cases=[]
    for sdk,call,raw,expected in [('python-3.55.1',one,json.dumps(obj),obj['id']),
                        ('node-7.47.0',two,stream,json.loads(wire['sse-detail'])['id'])]:
        cfg=dict(call,raw=raw,caps=caps,token='fixture',expected=expected,url='https://q4t.invalid/v1')
        cases.extend((n,m,cfg) for n,m in [(sdk,'abandon'),*modes] if not sys.argv[1:] or n in sys.argv[1:])
    with ThreadPoolExecutor(4) as pool:
        raise SystemExit(0 if all(list(pool.map(rehearsal,cases))) else 1)
