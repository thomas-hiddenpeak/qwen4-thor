"""Counterexamples for result schemas, real search declarations and archival requests."""
from pathlib import Path
import json, subprocess, sys, tempfile
from hashlib import sha256

here = Path(__file__).resolve().parent
root = here.parents[2]
w = root/'build'/here.name
sys.path[:0]=[str(here),str(root)]
from cases import identity

fn=dict(type='function',name='read')
addition=dict(type='additional_tools',role='developer',tools=[fn])
search=dict(type='tool_search',execution='client')
call=dict(type='tool_search_call',call_id='s',arguments={})
result=dict(type='tool_search_output',call_id='s',tools=[fn])
message=dict(role='user',content='read')

def rows():
    recursive={'$defs':{'node':{'type':'array','items':{'$ref':'#/$defs/node'}}},'$ref':'#/$defs/node'}
    for k, schema in [
        ('null',None),('empty',{}),('integer',{'type':'integer'}),('union',{'type':['number','null']}),
        ('boolean-leaf',dict(items=False)),('boolean-union',dict(anyOf=[True,False])),
        ('boolean-root',False),('open',dict(type='object')),('arbitrary-required',dict(required=['id'])),
        ('open-value',dict(type='object',additionalProperties={'type':'string'})),
        ('all-values',{'additionalProperties':True}),
        ('boolean-ref',{'$defs':{'ok':True},'$ref':'#/$defs/ok'}),
        ('additional-ref',{'additionalProperties':{'type':'integer'},'$ref':'#/additionalProperties'}),
        ('scalar-enum',dict(type='integer',enum=[1,2])),
        ('recursive',recursive), ('cyclic',{'$ref':'#'}),
        ('enum-type',dict(type='string',enum=[1])),('enum-equal',dict(enum=[0,0.0])),
        ('bad-type',dict(type='missing')),('bad-keys',dict(required=['id','id'])),
        ('counter',dict(minLength=2,maxLength=1)),('format',dict(format='unknown')),
        ('bad-additional',dict(additionalProperties={'$ref':'#/$defs/missing'})),
        ('bad-ref',{'$ref':'#/examples/0','examples':[{}]}),
        ('bad-leaf',dict(items=1)), ('keyword',{'contains':{}}),('empty-types',{'type':[]}),
        ('empty-anyof',dict(anyOf=[])),('typed',dict(type='string',items=False))]:
        yield 'schema-'+k,dict(input='read',tools=[dict(fn,output_schema=schema)])
    second=dict(fn,name='other')
    group=lambda f:dict(type='namespace',name='project',description='docs',tools=[f])
    for k,items,choice,tools in [
        ('client-search',[call,result],fn,[search]),
        ('client-unknown',[call,result],second,[search]),
        ('client-incomplete',[call,dict(result,status='incomplete')],fn,[search]),
        ('client-defer-load',[call,result],fn,[search,dict(fn,defer_loading=True)]),
        ('client-defer-wait',[addition],second,[search,dict(second,defer_loading=True)]),
        ('client-repeat',[call,result],fn,[search,search]),
        ('client-only',[],'required',[search]),
        ('program-explicit',[dict(addition,tools=[dict(fn,allowed_callers=['programmatic'])])],fn,[group(fn)]),
        ('program-ambiguity',[dict(addition,tools=[group(dict(fn,allowed_callers=['programmatic']))])],
         fn,[dict(group(fn),name='second')]),
        ('program-only',[dict(addition,tools=[dict(fn,allowed_callers=['programmatic'])])],'required',[]),
        ('program-replaced',[addition],fn,[dict(fn,allowed_callers=['programmatic'])]),
        ('utf8-long',[dict(call,call_id='文'*86),dict(result,call_id='文'*86)],fn,[]),
        ('utf8-valid',[dict(call,call_id='文'*85+'a'),dict(result,call_id='文'*85+'a')],fn,[]),
        ('null-status',[dict(call,status=None),dict(result,status=None)],fn,[]),
        ('reordered',[result,call],fn,[]),
        ('only-progress',[dict(call,status='in_progress'),result],fn,[]),
        ('search-namespace',[call,dict(result,tools=[group(fn)])],fn,[]),
        ('add-namespace',[dict(addition,tools=[group(fn)])],fn,[])]:
        yield k,dict(input=items+[message],tool_choice=choice,tools=tools)

def storage():
    for kind,decl in [('developer',addition),('discovery',result)]:
        for k,tool in [('omitted',fn),('missing-strict',dict(fn,parameters={})),
                       ('missing-params',dict(fn,strict=True)), ('nullable',dict(fn,parameters=None,strict=None)),
                       ('fragment',dict(fn,strict=True,parameters={'type':'object'})),
                       ('bad-field',dict(fn,invalid=True)),('bad-type',dict(fn,strict=7)),
                       ('incompatible',dict(fn,output_schema={'type':'broken'}))]:
            yield kind+'-'+k,dict(items=[dict(decl,tools=[tool])])
    yield 'isolated-output',dict(items=[dict(type='function_call_output',call_id='unknown',output='arbitrary')])
    yield 'incomplete',dict(items=[dict(result,status='incomplete',tools=[dict(fn,output_schema={'type':'broken'})])])

def run(phase):
    items={k+'/'+n:dict(body=row,count=k=='input_tokens') for k in ('responses','input_tokens') for n,row in rows()}
    archived={'conversation/'+k:dict(op='POST',path='/v1/conversations',body=v) for k,v in storage()}
    if phase=='native':
        all_rows={}
        for exe,inputs,stamp in [(w/'probe',items,json.loads((w/'link.json').read_bytes())['probe_sha256']),
            (w.parent/'serve-conversation-output-contracts-20261217/after',archived,json.loads(
            (w.parent/'serve-conversation-output-contracts-20261217/after-build.json').read_bytes())['after'])]:
            assert sha256(exe.read_bytes()).hexdigest()==stamp
            with tempfile.TemporaryDirectory(dir=w) as tmp:
                out=subprocess.run([exe,Path(tmp)/'objects'],input=''.join(json.dumps(v)+'\n' for v in inputs.values()),
                                   timeout=55,capture_output=True,text=True,check=True)
            for (key,row),line in zip(inputs.items(),out.stdout.splitlines(),strict=True):
                reply=json.loads(line)
                if inputs is archived:
                    reply.update(accepted=reply['status']==200,param=reply.pop('value').get('param',''))
                all_rows[key]=dict(reply,request=identity(row['body']))
        (w/'edges-native.json').open('x').write(json.dumps(all_rows))
        return
    from tools.serve_protocol.check_contract import Validator
    definitions=json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    def check(name):
        return Validator({'$ref':'#/$defs/'+name,'$defs':definitions})
    results={}
    native=json.loads((w/'edges-native.json').read_bytes())
    for key,row in (items|archived).items():
        names=('conversation_create','conversation_items_create') if key in archived else (
            ('input_tokens_request','agent_history_input_tokens_request') if row['count'] else
            ('response_create','agent_history_response_create'))
        result={name:check(name).is_valid(row['body']) for name in names}
        results[key]=result
        assert identity(row['body'])==native[key]['request']
        if set(result.values())!={native[key]['accepted']}:
            print(key,native[key]['status'],native[key]['param'],result,flush=True)
    (w/('edges-'+phase+'.json')).open('x').write(json.dumps(results))
    print(len(results),'edges')
if __name__=='__main__':run(sys.argv[1])
