"""Use the same graph examples in both native Responses preparation paths."""
import json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())
sys.path.insert(0,str(ROOT/'docs/evidence/serve-nested-chat-fields-20261217'))
from schema import rows as chat

def shapes():
    for route,case,request in chat():
        if route=='chat' and case.startswith('json-'):
            graph=request['response_format']['json_schema']['schema']
            yield case,dict(text=dict(format=dict(type='json_schema',name='answer',strict=True,schema=graph)))
            yield 'function-'+case[5:],dict(tools=[dict(type='function',name='read',strict=True,parameters=graph)])
    text=dict(type='string')
    good=dict(type='object',properties=dict(x=text),required=['x'],additionalProperties=False)
    missing=dict(good,required=[])
    fn=dict(type='function',name='read',parameters=missing,strict=True)
    fmt=dict(type='json_schema',name='answer',schema=missing)
    def ns(f):return dict(type='namespace',name='project',description='docs',tools=[f])
    for k,body in [
        ('format-optional',dict(text=dict(format=fmt))),
        ('format-false',dict(text=dict(format=dict(fmt,strict=False)))),
        ('format-null',dict(text=dict(format=dict(fmt,strict=None)))),
        ('format-no-schema',dict(text=dict(format=dict(type='json_schema',name='answer')))),
        ('format-null-field',dict(text=dict(format=None))),
        ('format-text',dict(text=dict(format=dict(type='text')))),
        ('format-json-object',dict(text=dict(format=dict(type='json_object')))),
        ('disabled',dict(tool_choice='none',tools=[fn])),
        ('allowed-other',dict(tool_choice=dict(type='allowed_tools',mode='auto',tools=[dict(type='function',name='other')]),
                         tools=[fn,dict(fn,name='other',parameters=good)])),
        ('empty',dict(tools=[dict(type='function',name='read',strict=True)])),
        ('null',dict(tools=[dict(fn,parameters=None)])),
        ('inferred',dict(tools=[{k:v for k,v in fn.items() if k!='strict'}])),
        ('infer-null',dict(tools=[dict(fn,strict=None)])),
        ('loose',dict(tools=[dict(fn,strict=False)])),
        ('loose-open',dict(tools=[dict(fn,strict=False,parameters=dict(type='object'))])),
        ('different-result',dict(tools=[dict(fn,parameters=good,output_schema=missing)])),
        ('mixed',dict(tools=[dict(fn,parameters=good),dict(fn,name='other',strict=False)])),
        ('namespace',dict(tools=[ns(fn)])),
        ('namespace-ok',dict(tools=[ns(dict(fn,parameters=good))])),
        ('namespace-null',dict(tools=[ns(dict(fn,strict=None))])),
        ('deferred',dict(tools=[dict(fn,defer_loading=True)])),
        ('namespace-deferred',dict(tools=[ns(dict(fn,defer_loading=True))])),
        ('custom',dict(tools=[dict(type='custom',name='echo')])),
        ('text-null',dict(text=None)),('tools-null',dict(tools=None)),
    ]:yield 'scope-'+k,body

def rows():
    for key,extra in shapes():
        for operation in ('create','count'):
            for beta in (False, True):
                yield operation+('-agent-' if beta else '-plain-')+key,dict(
                    count=operation=='count',beta=beta,body=dict(input='q',**extra))

def encode(row):
    return json.dumps(row,ensure_ascii=False,separators=(',',':'))
