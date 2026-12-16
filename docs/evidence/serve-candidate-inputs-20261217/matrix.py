"""Compare only control fields with the production CPU request planner."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
MODEL = 'qwen3.8-flash-next'


def rows():
    chat = dict(messages=[dict(role='user', content='q')], enable_thinking=False)
    completion = dict(model=MODEL)
    choices = []
    text = dict(type='text', text='内容')
    mark = dict(prompt_cache_breakpoint=dict(mode='explicit'))
    for name, content in [
        ('empty', ''), ('text', 'a'), ('parts', [text, text]), ('one-empty', [dict(text, text='')]),
        ('missing-type', [dict(text='a')]), ('breakpoint', [dict(text, **mark)]),
        ('second', [text, dict(text='b')]), ('bad-type', [dict(text, type=None)]),
        ('unknown', [dict(text, id='tx')]), ('no-text', [dict(type='text')]),
    ]:
        choices.append(('prediction-'+name, dict(chat, prediction=dict(type='content', content=content))))
    for name, extra in [('null', dict(n=None)), ('many', dict(n=2)), ('lp', dict(logprobs=True)),
                        ('limit', dict(max_completion_tokens=1)), ('legacy-limit',dict(max_tokens=1)),
                        ('penalty',dict(frequency_penalty=0.1)), ('notools',dict(tools=[]))]:
        choices.append(('prediction-'+name,dict(chat,prediction=dict(type='content',content=[text]),**extra)))
    choices.append(('ordinary-parts',dict(chat,messages=[dict(role='user',content=[dict(text='q', **mark)])])))
    choices.append(('ordinary-null',dict(chat,prediction=None, n=2, logprobs=True)))
    choices.append(('raw-missing-type',dict(prompt='q',prediction=dict(type='content',content=[dict(text='q')]))))
    for label, mapping in [
        ('null', None),('empty',{}),('range',{'1':-100,'2':100}),('leading',{'0001':2}),
        ('alias',{'01':1,'1':2}),('alias-reverse',{'1':0,'000000001':-2}),
        ('zero',{'0':1,'00':2}),('max',{'2147483646':0}),('overflow',{'2147483648':0}),
        ('long',{'0'*5000+'1':1}),('long-alias',{'0'*5000+'1':2,'1':0}),
        ('long-over',{'9'*5000:1}),('plus',{'+1':1}),('space',{'1 ':1}),
        ('unicode',{'２':1}),('minus',{'-0':1}),('bad-bias',{'2':101}),
    ]:
        choices.append(('bias-'+label, dict(chat,logit_bias=mapping)))
        yield 'completion', 'bias-'+label, dict(completion,logit_bias=mapping)
    fn = lambda name:dict(type='function',function=dict(name=name))
    custom = lambda name:dict(type='custom',custom=dict(name=name))
    allow = lambda *items,mode='auto':dict(type='allowed_tools',allowed_tools=dict(tools=list(items),mode=mode))
    a, b, c = fn('read'),fn('write'),custom('exec')
    for label, tools, choice in [
            ('default',[a],None), ('ignore-duplicate',[a,a],'none'),('duplicate',[a,a],'auto'),
            ('same-different',[a,fn('Read')],'auto'),('mixed',[a,c],c), ('mixed-duplicate',[a,custom('read')],'auto'),
            ('named',[a,b],b), ('named-custom',[c],custom('wrong')), ('unknown',[a],b),
            ('type',[a],custom('read')), ('custom-type',[c],fn('exec')),
            ('subset',[a,b,c],allow(c,a,mode='required')), ('subset-empty',None,allow()),
            ('subset-empty-required',[a],allow(mode='required')), ('subset-none',None,allow(a)),
            ('subset-unknown',[a,c],allow(a,b)), ('subset-type',[a,c],allow(fn('exec'))),
            ('subset-duplicate',[a,b],allow(b,a,b)),('subset-ignored',[a],allow()),
            ('unicode-auto',[fn('函数')],'auto'),('unicode-none',[fn('函数')],'none'),
            ('unicode-required',[fn('函数')],'required'),('unicode-json',[fn('函数')], 'auto'),
            ('unicode-ignored',[a,fn('函数')],allow()), ('unicode-filtered',[a,fn('函数')],allow(a)),
            ('max-name',[fn('x'*64)],'required'), ('long-name',[fn('x'*65)],'required'),
            ('long-advisory',[fn('x'*65)],'auto'), ('long-disabled',[fn('x'*65)],'none'),
            ('disabled',None,'none'),('auto',None,'auto')]:
        body = dict(chat,tools=tools)
        if choice is not None:body['tool_choice']=choice
        if label=='unicode-json':body['response_format']=dict(type='json_object')
        choices.append(('choice-'+label, body))
    for label, opts in [
            ('legacy',dict(functions=[a['function']],function_call=b['function'])),
            ('legacy-good',dict(functions=[a['function']],function_call=a['function'])),
            ('legacy-none',dict(functions=[a['function']]*2,function_call='none')),
            ('legacy-null',dict(functions=None,function_call=None,tools=[a],tool_choice=a)),
            ('modern-null',dict(functions=[a['function']],tools=None,tool_choice=None)),
            ('advisory',dict(tools=[fn('函数')],parse_response=False)),
            ('different',dict(tools=[a,dict(type='function',function=dict(name='read',description='other'))])),
            ('parallel',dict(tools=[fn('函数')],parallel_tool_calls=False)),
            ('strict',dict(tools=[dict(type='function',function=dict(name='函数',strict=True))])),
            ('malformed',dict(tool_choice=dict(type=['function']),tools=[a])),
            ('mistyped',dict(tools=[dict(type=['function'])])),
            ('subset-malformed',dict(tool_choice=allow(dict(type=['function'])),tools=[a])),
            ('subset-array',dict(tool_choice=dict(type='allowed_tools',allowed_tools=[]),tools=[a])),
            ('names-duplicate',dict(tools=[a,a],parse_response=False))]:
        choices.append(('selection-'+label,dict(chat,**opts)))
    for label, data in choices:
        yield 'chat',label,data
        yield 'preflight',label,dict(request=data)
    for label, extra in [
            ('default',{}),('nulls',dict(n=None,best_of=None,stream=None,prompt=None)),
            ('default-over-20',dict(n=128)),('null-over-20',dict(n=128,best_of=None)),
            ('equal-stream',dict(stream=True,n=2,best_of=2)),
            ('stream-all',dict(stream=True,n=21)),('choose-stream',dict(stream=True,n=None,best_of=2)),
            ('stream-null',dict(stream=None,n=1,best_of=2)),('below',dict(n=2,best_of=1)),
            ('zero',dict(best_of=0)),('valid-20',dict(n=20,best_of=20)),
            ('explicit-limit',dict(n=21,best_of=21)),('flat',dict(prompt=[1]*132,n=128)),
            ('empty',dict(prompt=[],n=128)),('empty-batch',dict(prompt=[[],[]], n=65)),
            ('tokens128',dict(prompt=[[1]]*8,n=16)),('tokens129',dict(prompt=[[1]]*43,n=3)),
            ('strings128',dict(prompt=['']*2,n=64)),('strings130',dict(prompt=['a','b'],n=65,best_of=None)),
            ('selection128',dict(prompt=['a']*8,best_of=16)),('selection136',dict(prompt=['a']*8,best_of=17)),
            ('bad-bool',dict(n=True)),('bad-list',dict(n=[])),('bad-value',dict(best_of={})),
            ('mixed',dict(prompt=['x',[]],n=2)),('zero-out',dict(prompt=['a','b'],n=65,max_tokens=0))]:
        yield 'completion','candidates-'+label,dict(completion,**extra)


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
    else:outputs=load(HERE/'before.json')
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
    (HERE/(phase+'.json')).open('x').write(json.dumps(results,ensure_ascii=False))
    print('cases', len(items), 'pass',sum(r['native']['accepted'] for r in results.values()),
          'checks',sum(len(r['paths']) for r in results.values()),'discrepancies',len(bad),flush=True)
    if phase=='after':assert not bad


if __name__=='__main__':run(sys.argv[1])
