"""Namespace and caller references through the native public spelling."""
from pathlib import Path
from hashlib import sha256
import sys, json, tempfile, subprocess
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from edge import encode
def cases():
    f=dict(type='function',name='read')
    c=dict(type='custom',name='read')
    def ns(name,child=f):return dict(type='namespace',name=name,tools=[child],description='docs')
    def choose(*refs):return dict(type='allowed_tools',tools=list(refs),mode='auto')
    a,b=ns('a'),ns('b')
    dot=dict(f,name='a.read')
    for k,tools,selector in [
        ('bare',[a],f),('dot',[a],dot),('ambiguous',[a,b],f),('wrong-type',[a],c),
        ('unknown',[a],dict(f,name='x')),('global',[a,b,f],f),
        ('kind',[ns('a',c),f],c), ('bad-namespace',[a],dict(f,namespace='a')),
        ('disjoint',[a,ns('b',c)],choose(dot,c)), ('same-alias',[a],choose(f,dot)),
        ('distinct',[a,b],choose(dot,dict(f,name='b.read'))),
        ('whitelist-type',[a],choose(c)),('whitelist-empty',[a],choose()),
        ('whitelist-repeat',[f],choose(f,f)), ('repeat-across-types',[f,ns('a',c)],choose(f,c)),
        ('absent-required',[],'required'), ('absent-auto',[],'auto'),
        ('unicode',[ns('甲',dict(f,name='读'))],dict(f,name='甲.读')),
        ('qualified-ambiguous',[ns('a',dict(f,name='b.c')),ns('a.b',dict(f,name='c'))],dict(f,name='a.b.c')),
        ('deferred',[dict(f,defer_loading=True)],f),
        ('prefix',[dict(f,name='q4t_builtin_读')],dict(f,name='q4t_builtin_读'))]:
        yield 'selector-'+k,dict(tools=tools,tool_choice=selector)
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
        (here/'selection.json').open('x').write(json.dumps(out))
        assert all(r['native']['status'] in (200,400) for r in out.values())
        for k,r in out.items():
            if k.startswith('create-'): print(k,r['native']['status'],r['native']['param'])
if __name__=='__main__':measure()
