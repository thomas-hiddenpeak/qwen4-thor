"""Extra native controls for the format name and omitted/inferred parameters."""
from hashlib import sha256
from pathlib import Path
import sys, json, tempfile, subprocess, os
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from rows import encode
def cases():
    schema=dict(type='object',properties={},additionalProperties=False)
    fn=dict(type='function',name='read')
    for key,name in [('max','X_'*31+'-0'),('long','X'*65),('empty',''),('utf8','答案'),('lf','name\n')]:
        yield 'format-'+key,dict(text=dict(format=dict(type='json_schema',name=name,schema=schema)))
    for k,fields in [('empty',{}), ('open',dict(parameters={'type':'object'})),
        ('bad-props',dict(parameters={'properties':[]})), ('number',dict(parameters=2)),
        ('null',dict(strict=True,parameters=None)), ('utf8',dict(name='查询')),
        ('bad-name',dict(name='<read>')),('null-desc',dict(description=None))]:
        f=dict(fn,**fields)
        yield 'fn-'+k,dict(tools=[f])
        yield 'ns-'+k,dict(tools=[dict(type='namespace',name='docs',description='lookup',tools=[f])])
    yield 'ns-custom',dict(tools=[dict(type='namespace',name='docs',description='text',tools=[dict(type='custom',name='copy')])])
    yield 'ns-no-tools',dict(tools=[dict(type='namespace',name='docs',description='text',tools=[])])
def rows():
    for key,body in cases():
        for count in [False,True]:
            yield ('count-' if count else 'create-')+key,dict(count=count,beta=False,body=dict(input='q',**body))
def measure():
    binary=here/'recheck.zst'
    sha=lambda b:sha256(b).hexdigest()
    with tempfile.TemporaryDirectory(dir=here) as tmp:
        exe=Path(tmp)/'recheck'
        with exe.open('xb') as f:subprocess.run(['zstd','-dqc',binary],stdout=f,check=True)
        assert sha(exe.read_bytes())==json.loads((here/'recheck-build.json').read_bytes())['sha256']
        exe.chmod(0o700)
        fixtures=dict(rows())
        proc=subprocess.run([exe,Path(tmp)/'objects'],input=''.join(encode(r)+'\n' for r in fixtures.values()),
                        timeout=45,capture_output=True,text=True)
        assert proc.returncode==0 and not proc.stderr
        out={k:dict(sha=sha(encode(row).encode()),native=json.loads(r))
          for (k,row),r in zip(fixtures.items(),proc.stdout.splitlines(),strict=True)}
        (here/'edge.json').open('x').write(json.dumps(out))
        assert all(r['native']['status'] in (200,400) for r in out.values())
        for k,r in out.items():
            if k.startswith('create-'): print(k,r['native']['status'],r['native']['param'])
if __name__=='__main__':measure()
