"""Focused strict function and response schemas versus the native CPU planner."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
MODEL = 'qwen3.8-flash-next'
def rows():
    def closed(**properties):
        return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
    text=dict(type='string')
    good=closed(value=text)
    missing=dict(good,required=[])
    def link(target):
        return {'$defs':{'A/B~':good},'$ref':target}
    def wrapped(schema,n):
        for _ in range(n):
            schema=closed(x=schema)
        return schema
    shapes=[
        ('ok',good),('empty',closed()),('no-type',{}),('optional',missing),
        ('open',dict(good,additionalProperties=True)),('unknown',dict(good,required=['other'])),
        ('duplicate',dict(good,required=['value','value'])),('wrong-type',dict(type='string')),
        ('unknown-key',dict(good,private=False)),('bad-element',closed(a=True)),
        ('missing-deep',closed(a=dict(type='array',items=missing))),('missing-any',closed(v=dict(anyOf=[text,missing]))),
        ('missing-def',dict(good,**{'$defs':dict(unused=missing)})),
        ('missing-items',closed(a=dict(type=['array','null']))),('missing-properties',dict(type='object',additionalProperties=False,required=['x'])),
        ('min-items',closed(a=dict(type='array',items=text,minItems=2,maxItems=1))),
        ('min-length',closed(a=dict(text,minLength=5,maxLength=3))),
        ('equal',closed(a=dict(text,minLength=0,maxLength=0))),
        ('enum-type',closed(a=dict(type='integer',enum=[1,False]))),
        ('enum-null',closed(a=dict(type=['null','boolean'],enum=[None,False]))),
        ('const-type',closed(a=dict(type='object',additionalProperties=False,const=[]))),
        ('bad-edge',closed(a={'$ref':'#/properties'})),('bad-doc',closed(a={'$ref':'#/ignored'})),
        ('bad-root',{'$ref':'#'}), ('bad-target-type',{'$defs':{'A':text},'$ref':'#/$defs/A'}),
        ('indirect-cycle',{'$ref':'#/$defs/b','$defs':{'b':{'$ref':'#'}}}),
        ('recursive',closed(child=dict(anyOf=[{'$ref':'#'},dict(type='null')]))),
        ('ref-escape',link('#/$defs/A~1B~0')),('ref-percent',link('#%2F$defs/A~1B%7E0')),
        ('ref-empty-token',dict(closed(**{'':text}),**{'$defs':{'a':{'$ref':'#/properties/'}}})),
        ('ref-invalid',link('#/$defs/A~1B~2')),('ref-invalid-percent',link('#/$defs/A%0g')),
        ('ref-array',closed(a=dict(anyOf=[text,{'$ref':'#/properties/a/anyOf/0'}]))),
        ('ref-array-zero',closed(a=dict(anyOf=[text,{'$ref':'#/properties/a/anyOf/00'}]))),
        ('ref-metadata',dict(good,**{'default':good,'$ref':'#/default'})),
        ('depth10',wrapped(text,10)),('depth11',wrapped(text,11)),
        ('ref-over-depth',dict(wrapped({'$ref':'#/$defs/x'},10),**{'$defs':{'x':good}})),
        ('root-any',dict(good,anyOf=[good])),('ref-and-any',dict(link('#/$defs/A~1B~0'),anyOf=[good])),
        ('coercion',closed(a=dict(type='integer',enum=[1.0,2])))]
    def fn(parameters,name='get',strict=True):
        return dict(type='function',function=dict(name=name,parameters=parameters,strict=strict))
    def fmt(schema,strict=True):
        return dict(type='json_schema',json_schema=dict(name='answer',strict=strict,schema=schema))
    request = dict(messages=[dict(role='user',content='q')], enable_thinking=False)
    groups=[]
    for label,shape in shapes:
        groups += [('tool-'+label,dict(tools=[fn(shape)])),('legacy-'+label,dict(functions=[fn(shape)['function']])),
                   ('json-'+label,dict(response_format=fmt(shape)))]
    choose=lambda *names:dict(type='allowed_tools',allowed_tools=dict(mode='auto',tools=[
        dict(type='function',function=dict(name=n)) for n in names]))
    for label,extra in [
            ('none',dict(tools=[fn(missing)],tool_choice='none')),
            ('empty',dict(tools=[fn(missing)],tool_choice=choose())),
            ('subset',dict(tools=[fn(good),fn(missing,'other')],tool_choice=choose('get'))),
            ('disabled-legacy',dict(functions=[fn(missing)['function']],function_call='none')),
            ('open-neighbor',dict(tools=[fn(good),fn(dict(type='object'),'other',False)])),
            ('no-parameters',dict(tools=[dict(type='function',function=dict(name='get',strict=True))])),
            ('optional-json',dict(response_format=fmt(missing,False))),
            ('null-json',dict(response_format=fmt(missing,None))),
            ('invalid-optional',dict(response_format=fmt(dict(good,required=['missing']),False))),
            ('advisory',dict(tools=[fn(missing,strict=False)])),
            ('null-tool',dict(tools=[fn(missing,strict=None)])),
            ('legacy-parallel',dict(functions=[fn(missing)['function']],parallel_tool_calls=True))]:
        groups.append(('scope-'+label,extra))
    for label,extra in groups:
        payload=dict(request,**extra)
        yield 'chat',label,payload
        yield 'preflight',label,dict(request=payload)
def fixtures():
    for kind, name, body in rows():
        raw=json.dumps(body, ensure_ascii=False, separators=(',',':'))
        yield kind+'-'+name,dict(kind=kind,raw=raw,token_vocab=2147483647)


def run(phase):
    sys.path.insert(0,str(ROOT))
    from tools.serve_protocol.check_contract import Validator, strict_json, load_validators
    from tools.ci.selected_unit import schema_versions_match
    assert schema_versions_match()
    load = lambda p:json.loads(p.read_bytes())
    bundle=load(ROOT/'docs/serve-openapi-bundle-v1.json')
    routes=load_validators()
    profiles={}
    for kind,path in [('chat','chat/completions'), ('preflight','chat/preflight'), ('completion','completions')]:
        part=bundle['paths']['/v1/'+path]['post']['requestBody']['content']['application/json']['schema']
        profiles[kind]={'openapi':routes[kind], 'bundle':Validator(dict(components=bundle['components'],allOf=[part]))}
        for name in (['chat','vision'] if kind=='chat' else [kind] if kind=='completion' else []):
            profiles[kind][name]=Validator(load(ROOT/'docs'/('serve-'+name+'-request-v1.schema.json')))
    items=dict(fixtures())
    assert len(items)==len(list(fixtures()))
    if phase=='before':
        assert sha256((HERE/'probe').read_bytes()).hexdigest()==load(HERE/'probe-build.json')['sha256']
        data=''.join(json.dumps(f)+'\n' for f in items.values())
        r=subprocess.run([HERE/'probe'],input=data,capture_output=True,text=True,timeout=40,check=True)
        assert not r.stderr
        outputs={k:json.loads(v) for k,v in zip(items,r.stdout.splitlines(),strict=True)}
    else:outputs=load(HERE/'output-before.json')
    results={}
    bad=[]
    for k, fixture in items.items():
        digest=sha256(fixture['raw'].encode()).hexdigest()
        if phase=='before':native=outputs[k]
        else:
            assert outputs[k]['sha']==digest
            native=outputs[k]['native']
        value=strict_json(fixture['raw'])
        seen={}
        for label,v in profiles[fixture['kind']].items():
            error=next(v.iter_errors(value), None)
            seen[label]=None if error is None else list(error.absolute_path)
        results[k]=dict(sha=digest,native=native,paths=seen)
        if any((p is None)!=native['accepted'] for p in seen.values()):
            bad.append(k)
            if not k.startswith('preflight-'):
                print(k,native['accepted'],str(native.get('response',{}).get('error',{}).get('param'))[:85], list(seen.values())[0],flush=True)
    (HERE/('output-'+phase+'.json')).open('x').write(json.dumps(results,ensure_ascii=False))
    print('cases', len(items), 'pass',sum(r['native']['accepted'] for r in results.values()),
          'checks',sum(len(r['paths']) for r in results.values()),'discrepancies',len(bad),flush=True)
    if phase=='after':assert not bad


if __name__=='__main__':run(sys.argv[1])
