"""Pair invocation-time declarations with historical, in-band JSON values."""
from pathlib import Path
from hashlib import sha256
import json,sys

prior=Path(__file__).resolve().parent.parent/'serve-invocation-type-20261217'
sys.path.insert(0,str(prior))
from fixtures import digest,fixtures

def identity(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def bodies():
    table={k:v for k,v,_ in fixtures()}
    call=dict(type='function_call',name='read',call_id='one',arguments='{}')
    output=dict(type='function_call_output',call_id='one')
    def fn(node):return dict(type='function',name='read',output_schema=node)
    def add(node):return dict(type='additional_tools',role='developer',tools=[fn(node)])
    integer={'type':'integer'}
    text={'type':'string'}
    declaration=fn(integer)
    obj=dict(type='object',properties=dict(revision=integer),required=['revision'],additionalProperties=False)
    for name,schema,values in [
        ('integer',integer,['792','-0.0','1.1','true','null','"792"','{}','[]','NaN','1e7','1e-7']),
        ('empty',{},['null','{}','invalid','{"a":1,"a":2}']),
        ('enum',{'enum':[0,1.5,False]},['false','1.50','1.50000000000000001','true','0','1']),
        ('decimal',dict(type='number',minimum=0.01,multipleOf=0.01),['0.12','0.001','0.1200000000000001','10001e-2']),
        ('object',obj,['{"revision":792}','{"revision":"792"}','{"revision":3,"x":0}','{}',
                       '{"revision":792,"revision":793}','']),
        ('union',dict(anyOf=[obj,dict(type='null')]),['null','{"revision":1}','[]']),
        ('dict',dict(type='object',additionalProperties=integer),['{"a":0}','{"a":true}']),
        ('sequence',dict(type='array',items=integer,minItems=1,maxItems=2),['[1,2]','[]','[false]','[1,2,3]']),
        ('ref',{'$defs':{'node':obj},'$ref':'#/$defs/node'},['{"revision":792}','{"revision":null}']),
        ('leaf',{'$defs':{'node':True},'$ref':'#/$defs/node'},['1','x']),
        ('deny',{'$defs':{'node':False},'$ref':'#/$defs/node'},['1','null']),
        ('date',dict(type='string',format='date'),['"2024-02-29"','"2025-02-29"']),
        ('unicode',dict(type='string',minLength=1,maxLength=1),['"甲"','"🧪"','"AB"',r'"\ud800"']),
        ('literal',dict(type='string',pattern='^ok$'),['"ok"','"OK"']),
        ('recursive',dict(type='object',properties={'next':{'$ref':'#'}},additionalProperties=False),
         ['{"next":{"next":{}}}','{"next":null}']),
    ]:
        for i,value in enumerate(values):
            table[name+'-'+str(i)]=dict(input=[call,dict(output,output=value)],tools=[fn(schema)])
    for name,items in [
        ('typed',[call,dict(output,output=[dict(type='input_text',text='not JSON')])]),
        ('inferred',[call,dict(type=output['type'],output='invalid')]),
        ('parallel',[call,dict(call,name='write',call_id='two'),
                     dict(output,call_id='two',output='untyped'),dict(output,output='false')]),
        ('activated',[add(integer),call,dict(output,output='null')]),
        ('removed',[add(None),call,dict(output,output='null')]),
        ('asynchronous',[dict(call,**{'async':True}),add(text),dict(output,output='4')]),
        ('asynchronous-bad',[dict(call,**{'async':True}),add(text),dict(output,output='"ok"')]),
        ('searched',[dict(type='tool_search_call',call_id='s',arguments={}),
                     dict(type='tool_search_output',call_id='s',tools=[fn(text)]),
                     call,dict(output,output='42')]),
        ('sibling',[dict(call,namespace='project'),dict(output,output='hello')])]:
        table[name]=dict(input=items,tools=[declaration])
    assert len(table)==len({identity(v) for v in table.values()})
    return table
