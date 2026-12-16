import gzip,json,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from driver import perform
from cases import cases
cfg=json.loads((here/'paths.json').read_bytes())
old=json.load(gzip.open(sys.argv[1]))['after']['business']['wire']
def do(label):
    pair=cases(label, 'chatcmpl-test', 'conv_test')
    def dispatch(label,idx,case,row):
        name=case['name']
        assert row['method']=='POST' and row['retry']=='0'
        request = json.loads(row['body'])
        k='items' if name=='append' else 'metadata'
        expected={k:case[k]}
        if case.get('lookup'):expected['q4t_replay_only']=True
        assert request==expected,request
        if not case.get('lookup'):return dict(lost=True)
        return dict(status=200,body=old[label+'-'+name+'-0'],headers={'content-type':'application/json'})
    a=perform(cfg,label,pair,dispatch)
    b=perform(cfg,label,[dict(t,lookup=True) for t in pair],dispatch)
    assert len(a['calls'])==len(b['calls'])==len(pair)
    assert a['outcomes']==[dict(lost=True)]*len(pair) and all(r['status']==200 for r in b['outcomes'])
    return label,[(r['path'],r['retry']) for r in b['calls']]
with ThreadPoolExecutor(max_workers=4) as pool:
    for x in pool.map(do,cfg['sdks']):print(x)
