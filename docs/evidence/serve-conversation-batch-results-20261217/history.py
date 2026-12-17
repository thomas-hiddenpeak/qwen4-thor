"""Compare the very same append across different private conversation states."""
from pathlib import Path
from collections import Counter
from hashlib import sha256
import gzip
import json
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from corpus import identity, work, invocation, root

def samples():
    fn = dict(type='function',name='read',output_schema=dict(type='integer'))
    call = dict(type='function_call',name='read',call_id='first',arguments='{}')
    other = dict(call,call_id='second',name='write')
    local = dict(call,call_id='new')
    add = dict(type='additional_tools',role='developer',tools=[fn])
    result = dict(type='function_call_output',call_id='first',output='42')
    new = dict(result,call_id='new',output='wrong')
    for pre,items in [('empty',[]),('declaration',[add]),('waiting',[add,call]),
                      ('sibling',[other]),('answered',[add,call,result]),('two',[call,other])]:
        for name,submitted in [
            ('implicit',[dict(type=result['type'],output='42')]),
            ('selected',[dict(type=result['type'],output='42',name='read')]),
            ('explicit',[result]),('new',[local,new]),
            ('local-decl',[add,local,new]),('different',[dict(result,name='different')]),
            ('implicit-new',[local,dict(type=result['type'],output='42')]),
            ('two-new',[local,dict(other,call_id='last'),dict(type=result['type'],output='42')])]:
            yield pre+'/'+name, dict(items=items),dict(items=submitted)


def native():
    binary = work.parent/invocation.name/'disk'
    linked = json.load(gzip.open(invocation/'unit.json.gz'))['link']
    assert sha256(binary.read_bytes()).hexdigest() == linked['disk_sha256']
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with subprocess.Popen([binary,Path(tmp)/'objects'],stdin=-1,stdout=-1,text=True) as proc:
            def invoke(path,body=None):
                op='GET' if body is None else 'POST'
                print(json.dumps(dict(op=op,path=path,body=body) if body is not None else dict(op=op,path=path)),
                      file=proc.stdin,flush=True)
                return json.loads(proc.stdout.readline())
            for key,pre,body in samples():
                url='/v1/conversations'
                seed=invoke(url,pre)
                assert seed['status']==200,(key,seed)
                target=url+'/'+seed['value']['id']+'/items'
                saved=invoke(target+'?order=asc&limit=100')
                assert saved['status']==200 and saved['value']['has_more'] is False,(key,saved)
                r=invoke(target,body)
                assert r['status'] in (200,400),(key,r)
                yield key,dict(request=identity(body),prior=identity(pre),history=saved['value']['data'],
                     accepted=r['status']==200,status=r['status'],code=r['code'],param=r['value'].get('param',''))
            proc.stdin.close()
            assert proc.wait(timeout=8)==0


if __name__=='__main__':
    if sys.argv[1]=='native':
        rows=dict(native())
        with (work/'history.json').open('x') as f:
            json.dump(rows,f)
        for k,r in rows.items():
            if not r['accepted']:print(k,r['param'],r['code'])
        print('histories',Counter(r['accepted'] for r in rows.values()))
    else:
        from tools.serve_protocol.response_tools import validate_stored_results
        from tools.serve_protocol.check_contract import load_validators,ValidationError
        check=load_validators()['conversation_items_create']
        rows=json.loads((work/'history.json').read_bytes())
        table={}
        for key,pre,body in samples():
            row=rows[key]
            assert row['request']==identity(body) and row['prior']==identity(pre)
            before=identity(row['history'])
            static=check.is_valid(body)
            try:
                check.validate(body)
                # Only this test owns each fresh seed. A public page alone
                # cannot prove an invocation-time result schema.
                declarations={tool['name']:tool['output_schema'] for item in pre['items']
                              for tool in item.get('tools',[])}
                bindings=[(item,declarations.get(item['name'])) for item in row['history']
                          if item['type']=='function_call']
                assert validate_stored_results(body,history=row['history'],bindings=bindings)
                path=[]
            except ValidationError as error:
                path=list(error.absolute_path)
            assert before==identity(row['history']) and row['request']==identity(body)
            table[key]=dict(request=identity(body),history=before,static=static,accepted=not path,path=path)
            if bool(path)==row['accepted']:print(key,row['param'],path)
        with (work/(sys.argv[1]+'-snapshot.json')).open('x') as f:
            json.dump(table,f)
        print('history check',Counter((rows[k]['accepted'],r['static'],r['accepted']) for k,r in table.items()))
