"""Check aggregate limits against the native generation planner."""
from hashlib import sha256
from pathlib import Path
import json,subprocess,sys
HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())
sys.path.insert(0,str(ROOT))
from tools.serve_protocol.cases import base

def examples():
    def root(**props):
        return dict(type='object',properties=props,required=list(props),additionalProperties=False)
    def group(n):
        return root(**{str(i):dict(type='integer') for i in range(n)})
    def enum(n):
        return dict(type='integer',enum=list(range(n)))
    for extra in (0,1):
        limit='over' if extra else 'limit'
        yield 'properties-'+limit,root(a=group(2499),b=group(2499+extra))
        yield 'enum-'+limit,root(a=enum(500),b=enum(500+extra))
        yield 'characters-'+limit,root(x=dict(type='string',const='甲'*(119999+extra)))
        members=[str(i) for i in range(250)]
        last='界'*(15000-sum(map(len,members))+extra)
        yield 'large-enum-'+limit,root(x=dict(type='string',enum=members+[last]))

def body(schema):
    return dict(base(),response_format=dict(type='json_schema',json_schema=dict(
        name='answer',strict=True,schema=schema)))

def encode(schema):
    return json.dumps(body(schema),ensure_ascii=False,separators=(',',':'))

if __name__=='__main__':
    from tools.serve_protocol.check_contract import Validator, strict_json
    from tools.serve_protocol.generation_schema import generation_schema
    assert sha256((HERE/'probe').read_bytes()).hexdigest()==json.loads((HERE/'probe-build.json').read_bytes())['sha256']
    probes={name:encode(node) for name,node in examples()}
    raw=''.join(json.dumps(dict(kind='chat',raw=s))+'\n' for s in probes.values())
    result=subprocess.run([HERE/'probe'],input=raw,text=True,capture_output=True,check=True,timeout=30)
    assert not result.stderr
    observations={}
    for (name,text),line in zip(probes.items(),result.stdout.splitlines(),strict=True):
        spec=strict_json(text)['response_format']['json_schema']
        err=next(generation_schema(Validator({}),'schema',spec,{}),None)
        observations[name]=dict(sha=sha256(text.encode()).hexdigest(),native=json.loads(line),
                                companion=None if err is None else list(err.path))
        print(name,observations[name]['native'].get('response',{}).get('error',{}).get('param'),str(err)[:50])
    (HERE/'bounds.json').open('x').write(json.dumps(observations))
    assert all((r['companion'] is None)==r['native']['accepted']==name.endswith('-limit') for name,r in observations.items())
