"""Resolved top-level names versus namespace aliases and disabled definitions."""
from pathlib import Path
import sys
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w))
from edge import encode
import json,tempfile,subprocess
from hashlib import sha256
here=w
def cases():
    read=dict(type='function',name='查询')
    strict=dict(type='function',name='read',strict=True)
    custom=dict(type='custom',name='read')
    auto=dict(type='allowed_tools',mode='auto',tools=[])
    def ns(name,*tools):
        return dict(type='namespace',name=name,description='docs',tools=list(tools))
    for key,tool,controls in [
       ('name-disabled',read,dict(tool_choice='none')),
       ('name-allowed-empty',read,dict(tool_choice=auto)),
       ('name-allowed-some',read,dict(tool_choice=dict(auto,tools=[dict(type='function',name='查询')]))),
       ('name-strict',dict(read,strict=True),{}),
       ('name-advisory',dict(read,strict=False),{}),
       ('name-unknown',dict(read,parameters=dict(type='object',additionalProperties=True)),{}),
       ('name-prefixed',dict(read,name='q4t_ns_查询'),{}),
       ('name-reserved',dict(read,name='q4t_builtin_查询'),{}),
       ('name-max',dict(read,name='x'*64),{}),
       ('name-long',dict(read,name='x'*65),{}),
       ('name-ns-max',ns('doc',dict(read,name='x'*256)),{}),
       ('name-ns-long',ns('doc',dict(read,name='x'*257)),{}),
       ('name-ns-bytes',ns('doc',dict(read,name='查'*86)),{}),
       ('name-ns-utf8',ns('记录',read),{}),
       ('name-ns-bad',ns('<bad>',read),{}),
       ('name-ns-dup',ns('doc',strict,custom),{}),
       ('name-async',dict(read,**{'async':True}),{}),
       ('name-advice-parallel',dict(read,strict=False),dict(parallel_tool_calls=False)),
       ('name-advice-json',dict(read,strict=False),dict(text=dict(format=dict(type='json_object')))),
       ('name-deferred',dict(read,defer_loading=True),{}),
       ('name-deferred-off',dict(read,defer_loading=True),dict(tool_choice='none')),
       ('caller-empty',dict(strict,allowed_callers=[]),{}),
       ('caller-repeat',dict(strict,allowed_callers=['direct','direct']),{}),
       ('caller-direct',dict(strict,allowed_callers=['direct']),{})]:
        yield key,dict(tools=[tool],**controls)
    for key,tools in [('dup',[strict,custom]),('dup-ns',[ns('a',strict),ns('a',read)]),
        ('distinct-ns',[ns('a',strict),ns('b',strict),custom]),('sibling',[strict,dict(read,strict=False)]),
        ('limit',[dict(strict,name='t'+str(i)) for i in range(128)]),
        ('over-limit',[dict(strict,name='t'+str(i)) for i in range(129)])]:
        yield key,dict(tools=tools)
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
        (here/'names.json').open('x').write(json.dumps(out))
        assert all(r['native']['status'] in (200,400) for r in out.values())
        for k,r in out.items():
            if k.startswith('create-'): print(k,r['native']['status'],r['native']['param'])
if __name__=='__main__':measure()
