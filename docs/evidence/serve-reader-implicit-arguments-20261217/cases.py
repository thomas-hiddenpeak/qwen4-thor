"""Submitted tool defaults, inspected independently of SDK projections."""
from copy import deepcopy
import json


def samples():
    text = dict(type='string')
    simple = dict(type='object', properties=dict(path=text))
    strict = dict(simple, required=['path'], additionalProperties=False)
    nested = dict(type='object', properties=dict(files=dict(type='array',items=simple)))
    ref = {'$defs': {'file':simple},'type':'object','properties':{'file':{'$ref':'#/$defs/file'}}}
    branch = dict(type='object', properties=dict(file=dict(anyOf=[simple,dict(type='null')])))
    path = dict(path='docs/MODEL.md')
    for name,options,values in [
        ('absent',{},[{},path]), ('null',dict(strict=None,parameters=None),[{},path]),
        ('strict-empty',dict(strict=True),[{},path]),
        ('advisory-empty',dict(strict=False),[{},path]),
        ('simple',dict(parameters=simple),[{},path,dict(path=1),dict(path='a',extra=True)]),
        ('partial',dict(parameters=dict(simple,required=[],additionalProperties=False)),[{},path]),
        ('nullable',dict(parameters=simple,strict=None),[{},path,dict(path='a',extra=True)]),
        ('nested',dict(parameters=nested),[{},dict(files=[path]),dict(files=[{}]),dict(files=[dict(path='a',extra=True)])]),
        ('defs',dict(parameters=ref),[{},dict(file=path),dict(file={}),dict(file=dict(path='a',extra=True))]),
        ('branch',dict(parameters=branch),[dict(file=None),dict(file=path),dict(file={}),dict(file=dict(path='a',extra=True))]),
        ('explicit',dict(parameters=strict,strict=True),[{},path,dict(path='a',extra=True)]),
        ('disabled',dict(parameters=strict,strict=False),[{},path,dict(other=7)]),
        ('open',dict(parameters=dict(simple,additionalProperties=True)),[{},path,dict(other=7)]),
        ('root-empty',dict(parameters={}),[{},path])]:
        for index,value in enumerate(values):
            yield name+'-'+str(index),dict(type='function',name='lookup',**options),value


def cases(extra=False):
    for key,tool,value in (edges() if extra else samples()):
        for style in (('eager',) if extra else ('eager','namespace','additional','search')):
            group = dict(type='namespace',name='project',description='records',tools=[tool])
            updated = dict(type='additional_tools',role='developer',tools=[tool])
            search = dict(type='tool_search_call',call_id='search',arguments={'query':'lookup'})
            found = dict(type='tool_search_output',call_id='search',tools=[tool])
            items = [dict(role='user',content='read')]
            initial = [tool]
            if style in ('additional','search'):
                initial = [dict(type='custom',name='lookup')]
                items[:0] = [updated] if style=='additional' else [search,found]
            if style=='namespace':
                initial = [group]
            request = dict(input=items,tools=initial)
            args = json.dumps(value,ensure_ascii=False,separators=(',',':'))
            call = dict(type='function_call',id='fc_a',call_id='call_a',name='lookup',
                        arguments=args,status='completed')
            if style=='namespace':
                call['namespace']='project'
            answer = dict(object='response',id='resp_a',status='completed',output=[call])
            events = [
                dict(type='response.created',response=dict(id=answer['id'])),
                dict(type='response.output_item.added',output_index=0,
                     item=dict(call,status='in_progress',arguments='')),
                dict(type='response.function_call_arguments.delta',item_id=call['id'],output_index=0,delta=args),
                dict(type='response.function_call_arguments.done',item_id=call['id'],output_index=0,arguments=args),
                dict(type='response.output_item.done',output_index=0,item=deepcopy(call)),
                dict(type='response.completed',response=answer)]
            wire=''.join('data: '+json.dumps(dict(event,sequence_number=i))+'\n\n'
                         for i,event in enumerate(events))
            yield dict(name=style+'-'+key,value=value,request=request,raw=json.dumps(answer),wire=wire,id=answer['id'])


def edges():
    # Preserve the original finite recursive example from both reader suites.
    recursive = {'type':'object','properties':{'n':{'type':['integer','null']},
                  'child':{'$ref':'#'}},'required':['n']}
    nullable = deepcopy(recursive)
    nullable['properties']['child']={'anyOf':[{'$ref':'#'},{'type':'null'}]}
    text = dict(type='string')
    simple = dict(type='object', properties={'path':text})
    def child(**props):
        return dict(type='object',properties={'entry':dict(type='object',properties={'path':text},**props)})
    for name,params,value in [
            ('recursive-missing',recursive,dict(n=None,child=dict(n=2))),
            ('recursive-null',nullable,dict(n=None,child=dict(n=2,child=None))),
            ('recursive-wrong',nullable,dict(n=None,child=dict(n=2.5,child=None))),
            ('unknown',dict(simple,unknown=1),{}),('all-of',dict(simple,allOf=[simple]),{}),
            ('no-type',dict(properties=dict(path=text)),{}), ('no-child-type',dict(type='object',properties={'path':{}}),{}),
            ('unknown-nested',child(unknown=True),{}), ('open-nested',child(additionalProperties=True),{}),
            ('known-title',dict(simple,title='notes'),{}), ('known-default',dict(simple,default={}),{}),
            ('unsupported-format',dict(type='object',properties={'path':dict(text,format='uri')}),{}),
            ('bad-type',dict(type='object',properties={'path':dict(type='other')}),{}),
            ('bad-target',dict(type='object',properties={'path':{'$ref':'#/$defs/other'}}),{}),
            ('unused-def',dict(simple,**{'$defs':{'unused':{'unknown':True}}}),{}),
            ('root-ref',{'$ref':'#/$defs/args','$defs':{'args':simple}},{}),
            ('real-object',dict(simple,description='client'),dict(path='docs/MODEL.md'))]:
        yield name,dict(type='function',name='lookup',parameters=params),value
