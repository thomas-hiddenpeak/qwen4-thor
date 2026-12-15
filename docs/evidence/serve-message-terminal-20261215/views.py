"""Reopen each record from an isolated object store and check all read forms."""
from pathlib import Path
from hashlib import sha256
import json,subprocess,sys,tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from scenarios import records, BAD_STATE, BAD_STREAM, GOOD


def run(program):
    suite=records()
    data=''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in suite.values())
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        raw=subprocess.check_output([program,Path(tmp)/'store'],input=data.encode(),timeout=40)
    it=iter(raw.splitlines())
    result={}
    for name,rec in suite.items():
        last=len(rec['events'])-1
        group=result[name]={}
        for key in ('get','full','include','last','empty','foreign'):
            x=json.loads(next(it))
            assert x['view']==key
            code=x['http']
            if key=='foreign':
                assert code==404
            if code!=200:
                assert not x['terminal'] and not x['wire']
                if key!='foreign':
                    assert code==503 and x['code']=='response_state_invalid'
                    assert x['cursor']=={'last':last-1,'empty':last}.get(key,-1)
            if code==200:
                assert x['value']['status']==rec['response']['status']
                if key!='get':
                    assert x['terminal'] and x['cursor']==last
                    rows=[json.loads(v[6:]) for v in x['wire'].splitlines() if v.startswith('data: ')]
                    start={'last':last,'empty':last+1}.get(key,0)
                    assert [e['sequence_number'] for e in rows]==list(range(start,last+1))
                    if rows:
                        assert rows[-1]['response']==x['value']
            group[key]=dict(http=code,cursor=x['cursor'],wire=sha256(x['wire'].encode()).hexdigest())
    assert next(it,None) is None
    return result


if __name__=='__main__':
    for name,p in zip(('before','after'),sys.argv[1:]):
        rows=run(Path(p).resolve())
        (HERE/(name+'.json')).write_text(json.dumps(rows)+'\n')
        print(name,[(k,v['get']['http'],v['full']['http']) for k,v in rows.items() if v['full']['http']!=200])
