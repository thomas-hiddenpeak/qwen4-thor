"""Independent conversation batches for create and append. No server history is fetched."""
from hashlib import sha256
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
work = root/'build'/here.name
invocation = here.parent/'serve-invocation-type-20261217'
direct = here.parent/'serve-inline-output-values-20261217'
discovery = here.parent/'serve-inline-discovery-20261217'
sys.path[:0] = [str(direct), str(root)]
from business import project
from cases import bodies, identity


def batches():
    def add(tools):
        return dict(type='additional_tools',role='developer',tools=tools)
    # Translate direct histories into standalone, archived declaration batches.
    for name, body in (bodies() | project()).items():
        tools = body['tools']
        for item in body["input"]:
            if item.get("type")=="function_call":
                item.pop("id",None)  # Submit a new call, never import a stored binding.
        if name.startswith('scoped-') or 'read_project_record' in str(tools):
            # The SDK's namespace child is a complete function declaration.
            for row in [body, *body['input']]:
                for outer in row.get('tools',[]):
                    if outer.get('type')=='namespace':
                        for fn in outer['tools']:
                            if fn['type']=='function':
                                fn.setdefault('strict',False)
                                fn.setdefault('parameters',{})
        yield 'inline-'+name,dict(items=[add(tools),*body['input']])
    fn=dict(type='function',name='read',output_schema={'type':'integer'})
    custom=dict(type='custom',name='read')
    call=dict(type='function_call',name='read',call_id='one',arguments='{}')
    other=dict(call,name='write',call_id='two')
    result=dict(type='function_call_output',call_id='one',output='1')
    implicit=dict(type=result['type'],output='bad')
    raw=dict(type='custom_tool_call',name='read',input='abc',call_id='one')
    text=dict(type='custom_tool_call_output',call_id='one',output='bad')
    group=add([fn])
    wrong=dict(result,output='bad')
    search=dict(type='tool_search_output',call_id='s',tools=[fn])
    for key, items in [
        ('pending',[group,call]), ('unknown',[group,dict(result,call_id='missing')]),
        ('duplicate-result',[group,call,result,result]), ('duplicate-call',[group,call,call,result]),
        ('two-open',[group,call,call]), ('wrong-kind',[group,call,text]),
        ('wrong-kind-inverse',[group,raw,result]), ('wrong-name',[group,call,dict(result,name='write')]),
        ('wrong-namespace',[group,call,dict(result,namespace='project')]),
        ('wrong-parent',[group,call,dict(result,caller=dict(type='program',caller_id='p'))]),
        ('implicit-wrong',[group,call,implicit]), ('implicit-good',[group,call,dict(implicit,output='2')]),
        ('implicit-selected',[group,call,other,dict(implicit,name='read')]),
        ('inferred-foreign-name',[group,call,dict(implicit,name='other')]),
        ('ambiguous',[group,call,other,implicit]), ('ambiguous-after-result',[group,call,other,result,implicit]),
        ('custom-raw',[group,raw,text]), ('order',[group,wrong,call]),
        ('direct-after-search',[search,call,wrong]), ('search-unfinished',[dict(search,status='incomplete'),call,wrong]),
        ('in-batch-replace',[add([fn,custom]),call,wrong]),
        ('in-batch-reactivate',[add([custom,fn]),call,wrong]),
        ('suspension',[group,call,add([custom]),wrong]), ('null-schema',[add([dict(fn,output_schema=None)]),call,wrong]),
        ('untyped',[call,wrong]),('other-slot',[group,dict(call,namespace='docs'),wrong]),
        ('after-text',[group,call,dict(role='user',content='other'),wrong]),
        ('fragment',[wrong]), ('two-fragments',[wrong,wrong]),
        ('duplicate-implicit',[group,call,result,dict(implicit,output='1')]),
        ('missing-id',[implicit]),('missing-id-filtered',[dict(implicit,name='read')]),
        ('late-declaration',[call,group,wrong]),
        ('unfinished-call',[group,dict(call,status='incomplete'),implicit]),
        ('nulled-id',[group,call,dict(implicit,call_id=None)])]:
        yield key,dict(items=items)


def inputs():
    rows = dict(batches())
    assert len(rows)==len({identity(v) for v in rows.values()})
    return rows
