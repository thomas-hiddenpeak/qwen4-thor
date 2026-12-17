"""Ordered local discovery cases. No provider credentials or network required."""
import json
from hashlib import sha256

def identity(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def cases():
    fn = dict(type='function',name='read')
    other = dict(fn,name='write')
    custom = dict(fn,type='custom')
    schema = dict(type='object',properties=dict(path=dict(type='string')),required=['path'],additionalProperties=False)
    full = dict(fn,strict=True,parameters=schema)
    call = dict(type='tool_search_call',call_id='s',arguments={'query':'read'})
    result = dict(type='tool_search_output',call_id='s',tools=[full])
    server = dict(type='tool_search_call',execution='server',arguments={'paths':['project']})
    loaded = dict(type='tool_search_output',execution='server',tools=[full])
    def add(*tools):return dict(type='additional_tools',role='developer',tools=list(tools))
    def ns(*tools,name='project'):return dict(type='namespace',name=name,description='Docs',tools=list(tools))
    def allow(*refs):return dict(type='allowed_tools',mode='required',tools=list(refs))
    def request(items,choice=None,initial=None):
        body=dict(input=[*items,dict(role='user',content='read')])
        if initial is not None:body['tools']=initial
        if choice is not None:body['tool_choice']=choice
        return body
    for key,tool in [
        ('omitted',fn),('params',dict(fn,parameters=schema)),('strict',dict(fn,strict=True)),
        ('strict-null',dict(fn,strict=None)),('params-null',dict(fn,parameters=None)),
        ('both-null',dict(fn,parameters=None,strict=None)),('both',full),
        ('nullable',dict(full,description=None)),('defer',dict(full,defer_loading=True)),
        ('wrong-type',dict(full,parameters=3)),('open',dict(full,parameters={'type':'object'})),
        ('wrong-keys',dict(full,parameters=dict(schema,required=[]))),
        ('missing-ref',dict(full,parameters={'$ref':'#/$defs/no'})),
        ('custom',custom),('bad-name',dict(full,name='<read>')),
        ('empty-name',dict(full,name='')),('same-caller',dict(full,allowed_callers=['direct','direct'])),
        ('empty-caller',dict(full,allowed_callers=[])),('program-only',dict(full,allowed_callers=['programmatic'])),
        ('scalar-result',dict(full,output_schema={'type':'integer'})),
        ('bad-result',dict(full,output_schema={'type':'invalid'}))]:
        ref=dict(type=tool['type'],name='read')
        yield 'additional-'+key,request([add(tool)],ref)
        yield 'discovered-'+key,request([call, dict(result,tools=[tool])],ref)
        yield 'namespace-'+key,request([add(ns(tool))],dict(ref,name='project.read'))
    for key,items,choice,initial in [
        ('wrong-kind',[add(full)],custom,None),('wrong-name',[add(full)],other,None),
        ('replace-kind',[add(full),add(custom)],custom,None),
        ('replaced-old',[add(custom)],fn,[full]),
        ('replace-initial',[add(custom)],custom,[full]),
        ('merge',[add(ns(other))],fn,[ns(full)]),
        ('merge-new',[add(ns(other))],other,[ns(full)]),
        ('merge-type',[add(ns(custom))],fn,[ns(full)]),
        ('dotted',[add(ns(fn)),add(ns(fn,name='other'))],dict(fn,name='project.read'),None),
        ('ambiguous',[add(ns(fn)),add(ns(fn,name='other'))],fn,None),
        ('prefer-global',[add(ns(fn)),add(ns(fn,name='other'))],fn,[full]),
        ('alias-dup',[add(ns(full))],allow(fn,dict(fn,name='project.read')),None),
        ('dup-fn',[add(full,full)],None,None),
        ('dup-ns',[add(ns(full),ns(other))],None,None),
        ('required-empty',[add()],'required',None),
        ('empty',[add()],None,None),
        ('search-no-id',[dict(call,call_id=None),result],None,None),
        ('search-blank',[dict(call,call_id='')],None,None),
        ('search-long',[dict(call,call_id='s'*257)],None,None),
        ('pending',[call],None,None),('orphan',[result],None,None),
        ('progress',[call,dict(result,status='in_progress')],None,None),
        ('progress-final',[call,dict(result,status='in_progress'),result],fn,None),
        ('unfinished-call',[dict(call,status='incomplete')],None,None),
        ('unfinished-output',[call,dict(result,status='incomplete')],None,None),
        ('unfinished-hidden',[call,dict(result,status='incomplete')],fn,None),
        ('mismatch',[call,dict(result,call_id='other')],None,None),
        ('repeat-result',[call,result,result],None,None),
        ('reuse-id',[call,result,call,result],None,None),
        ('two-independent',[call,dict(call,call_id='r'),dict(result,call_id='r'),result],fn,None),
        ('server',[server,loaded],fn,None),('server-missing',[server],None,None),
        ('server-orphan',[loaded],None,None),
        ('server-id',[dict(server,call_id='s'),loaded],None,None),
        ('server-result-id',[server,dict(loaded,call_id='s')],None,None),
        ('server-progress',[server,dict(loaded,status='in_progress'),loaded],fn,None),
        ('server-hidden',[server,dict(loaded,status='incomplete')],fn,None),
        ('mixed-owner',[server,result],None,None),('mixed-owner2',[call,loaded],None,None),
        ('deferred-not-loaded',[add(other)],fn,[dict(full,defer_loading=True)]),
        ('deferred-now-loaded',[call,result],fn,[dict(full,defer_loading=True)]),
        ('shadow-program',[add(dict(full,allowed_callers=['programmatic']))],fn,[full]),
        ('unknown-outside',[call,result],other,None),
        ('no-selection',[call,result],'none',None)]:
        yield key,request(items,choice,initial)
    for n in (128,129):
        yield 'activations-'+str(n),request([add()]*n)
        tools = [dict(fn,name='f'+str(i)) for i in range(n)]
        yield 'catalog-'+str(n),request([add(*tools)])
        yield 'merged-'+str(n),request([add(tools[-1])],initial=tools[:-1])
