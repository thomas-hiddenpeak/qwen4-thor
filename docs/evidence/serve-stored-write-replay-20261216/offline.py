"""Observe SDK defaults on dropped acknowledgments and explicit HTTP errors."""
import gzip, json, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from driver import perform
cfg=json.loads(Path(sys.argv[1]).read_bytes())
old=json.load(gzip.open(sys.argv[2]))['wire']
ident=json.loads(old['conversation_accepted.wire'])['id']
cases=[dict(name='conversation',id=ident,metadata=json.loads(old['patch.json'])['metadata'])]*4
def dispatch(label,idx,case,row):
    assert row['path']=='/v1/conversations/'+ident and row['method']=='POST'
    assert json.loads(row['body'])==json.loads(old['patch.json'])
    h={'content-type':'application/json'}
    if row['retry']=='0':
        if idx==0:return {'lost':True}
        if idx==1:return dict(status=409,body=json.dumps(dict(error=dict(message='Object revision changed',code='object_revision_conflict',type='conflict_error',param=None))),headers=h)
        if idx==2:return dict(status=503,body=old['conversation_denied.wire'],headers=h)
        if idx==3:return dict(status=504,body=json.dumps(dict(error=dict(message='Unknown write',code='object_commit_unknown',param=None,type='server_error'))),headers={**h,'x-should-retry':'false'})
    return dict(status=200,body=old['conversation_accepted.wire'],headers=h)
def do(label):
    return label,perform(cfg,label,cases,dispatch)
with ThreadPoolExecutor(max_workers=6) as pool:
    results=dict(pool.map(do,cfg['sdks']))
with Path(sys.argv[3]).open('x') as f:json.dump(results,f)
for label,r in results.items():print(label,[(a['case'],a['retry']) for a in r['calls']], [s['status'] for s in r['outcomes']])
