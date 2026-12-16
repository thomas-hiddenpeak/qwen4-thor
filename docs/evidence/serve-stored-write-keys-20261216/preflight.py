import gzip,json,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from driver import perform
from cases import cases
cfg=json.loads((here/'paths.json').read_bytes())
old=json.load(gzip.open(sys.argv[1]))['wire']
def do(label):
    table=dict(chat='chat_accepted',conversation='conversation_accepted',create='create',append='items',read='conversation_persisted')
    pair=cases(label, 'chatcmpl-test', 'conv_test')
    def dispatch(label,idx,case,row):
        name=case['name']
        assert row['method']==('GET' if name=='read' else 'POST')
        if name!='read':
            request = json.loads(row['body'])
            k='items' if name=='append' else 'metadata'
            assert request=={k:case[k]},request
        if row['retry']=='0':return {'lost':True}
        return dict(status=200,body=old[table[name]+'.wire'],headers={'content-type':'application/json'})
    d=perform(cfg,label,pair,dispatch)
    assert len(d['calls'])==len(pair)*2
    return label,[(r['path'],r['retry']) for r in d['calls']]
with ThreadPoolExecutor(max_workers=6) as pool:
    for x in pool.map(do,cfg['sdks']):print(x)
