"""Inspect inline and ID-only imports without copying private contracts into requests."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import subprocess
import sys
import tempfile

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from corpus import identity, work, invocation


def samples():
    def fn(node):
        return dict(type='function',name='read',output_schema=node)
    def add(tool):
        return dict(type='additional_tools',role='developer',tools=[tool])
    text,integer=fn({'type':'string'}),fn({'type':'integer'})
    for mode,prev in [('int',integer),('string',text),('none',None)]:
        call=dict(type='function_call',id='fc_saved_'+mode,call_id='first',name='read',arguments='{}',status='completed')
        original=dict(items=([add(prev)] if prev else [])+[call])
        for form, row in [('id',dict(id=call['id'])),('full',call)]:
            for spelling,value in [('integer','42'),('text','"docs"'),('free','ordinary text')]:
                out=dict(type='function_call_output',call_id='first',output=value)
                items=[add(text),row,out]
                for op in ('conversation_create','conversation_items_create','responses'):
                    yield '/'.join([op,mode,form,spelling]),original,dict(
                        input=[row,out],tools=[text]) if op=='responses' else dict(items=items)


def run():
    binary=work.parent/invocation.name/'disk'
    assert sha256(binary.read_bytes()).hexdigest()==json.load(gzip.open(invocation/'unit.json.gz'))['link']['disk_sha256']
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with subprocess.Popen([binary,Path(tmp)/'objects'],stdin=-1,stdout=-1,text=True) as proc:
            def invoke(path,body,op='POST'):
                print(json.dumps(dict(op=op,path=path,body=body)),file=proc.stdin,flush=True)
                return json.loads(proc.stdout.readline())
            scopes=set()
            for key,pre,body in samples():
                url='/v1/conversations'
                name=identity(pre)
                if name not in scopes:
                    seed=invoke(url,pre)
                    assert seed['status']==200,seed
                    scopes.add(name)
                op=key.split('/')[0]
                if op=='conversation_items_create':
                    url+='/'+invoke(url,{})['value']['id']+'/items'
                r=invoke(url,body,'resume' if op=='responses' else 'POST')
                yield key,dict(request=identity(body),prior=name,status=r['status'],accepted=r['status']==200,
                    code=r['code'],param=(r['value'] or {}).get('param',''),message=r['message'])
            proc.stdin.close()
            assert proc.wait(timeout=8)==0

if __name__=='__main__':
    if sys.argv[1]=='native':
        rows=dict(run())
        with (work/'imports.json').open('x') as f:json.dump(rows,f)
        for k,row in rows.items():
            if k.startswith('responses/full') or k.startswith('responses/') and '/full/' in k:
                print(k,row['status'],row['param'],row['message'][:59])
    else:
        from tools.serve_protocol.check_contract import load_validators
        routes=load_validators()
        result={}
        native=json.loads((work/'imports.json').read_bytes())
        for key,_,body in samples():
            op=key.split('/')[0]
            error=next(routes[op].iter_errors(body),None)
            result[key]=dict(accepted=error is None,request=identity(body))
            if error is not None and native[key]['accepted']:print('false rejection',key)
        with (work/('imports-'+sys.argv[1]+'.json')).open('x') as f:json.dump(result,f)
