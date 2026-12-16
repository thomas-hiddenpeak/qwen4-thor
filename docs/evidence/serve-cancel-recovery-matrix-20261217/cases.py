from pathlib import Path
import gzip,json

def cases():
    d=Path(__file__).resolve().parent.parent/'serve-response-cancel-memory-20261217'
    def read(name):
        return json.loads(gzip.decompress((d/(name+'.json.gz')).read_bytes()))
    wire=read('wire')
    b=read('observation')['after']['business']
    raw=wire['responses']
    req={row['name']:row for row in b['requests']}
    rows=[]
    for k,denied,final in [('create','settled-denied','get-again'),('active','active-denied','cancelled-get')]:
        rid=json.loads(raw[k])['id']
        assert req[denied]['status']==503 and req[denied]['retry']=='false'
        for name,header,limit in [('native','false',2),('stripped',None,1),('explicit',None,0)]:
            rows.append(dict(name=k+'-'+name,body=wire['inputs'][k],id=rid,raw=raw[denied],
                header=header,limit=limit,reply=raw[final],outcome=json.loads(raw[final])['status']))
    return rows


def checked():
    path=Path(__file__).resolve().parent.parent/'serve-response-cancel-memory-20261217'
    replies=json.loads(gzip.decompress((path/'wire.json.gz').read_bytes()))['responses']
    result=[]
    for name, case, terminal in [('create',cases()[0],'settled'),('active',cases()[3],'cancelled-again')]:
        body=case['body']
        def add(label, raw, expected, *, header=None, selector=False, status=200):
            result.append(dict(name=name+'-'+label,body=body,id=case['id'],raw=raw,expected=expected,
                               selector=selector,status=status,header=header))
        answer=replies[terminal]
        add('terminal',answer,case['outcome'])
        add('multi',answer,case['outcome'],selector=True)
        add('queued',replies[name],'queued')
        add('native',case['raw'],503,header='false',status=503)
        add('stripped',case['raw'],503,status=503)
        add('foreign',replies['foreign'],404,status=404)
        add('disconnect',None,'lost',status=None)
        for k, value in [('id','resp_other'),('background',False),('metadata',{'job':'wrong'}),
                         ('store',False),('model','wrong'),('max_output_tokens',1)]:
            data=json.loads(answer)
            assert data[k]!=value
            data[k]=value
            add(k,json.dumps(data),'invalid')
    return result
