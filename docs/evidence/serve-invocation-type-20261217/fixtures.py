"""Historical calls use only their invocation-time kind and public name."""
import json
from hashlib import sha256

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def fixtures():
    for label,space,name in [('global','','read'),('scoped','project','read'),
                             ('reserved','','q4t_ns_read'),('builtin','','q4t_builtin_read')]:
        fn = dict(type='function',name=name,output_schema={'type':'integer'})
        other = dict(fn,name='write')
        custom = dict(type='custom',name=name)
        def tools(tool):
            if not space:return [tool]
            return [dict(type='namespace',name=space,description='Project files',tools=[tool])]
        def add(tool):
            return dict(type='additional_tools',role='developer',tools=tools(tool))
        def turn(kind, text='ok', ident='run', key=name):
            call = dict(type=kind+'_call',call_id=ident,name=key)
            if kind=='function':call['arguments']='{}'
            else:call['input']='read notes'
            if space:call['namespace']=space
            return [call,dict(type=kind+'_call_output',call_id=ident,output=text)]
        search=dict(type='tool_search_call',call_id='s',arguments={})
        found=dict(type='tool_search_output',call_id='s',tools=tools(custom))
        for key,initial,items,ok in [
            ('different',fn,turn('custom_tool'),True),
            ('custom-current',custom,turn('custom_tool'),True),
            ('custom-was-first',custom,turn('function'),True),
            ('matching-bad',fn,turn('function'),False),
            ('matching-good',fn,turn('function','7'),True),
            ('after-switch',fn,[add(custom),*turn('function')],True),
            ('after-switch-custom',fn,[add(custom),*turn('custom_tool')],True),
            ('same-type-changed',fn,[add(dict(fn,output_schema={'type':'string'})),*turn('function','"ok"')],True),
            ('same-type-changed-bad',fn,[add(dict(fn,output_schema={'type':'string'})),*turn('function','7')],False),
            ('before-switch',fn,[*turn('function'),add(custom)],False),
            ('switch-back',fn,[add(custom),add(fn),*turn('function')],False),
            ('reopened',fn,[add(other),*turn('function')],False),
            ('activated',custom,[add(fn),*turn('function')],False),
            ('discovered',fn,[search,found,*turn('function')],True),
            ('not-activated',fn,[search,dict(found,status='incomplete'),*turn('function')],False),
            ('sibling',other,[add(custom),*turn('function',key='write')],False),
            ('twice',fn,[*turn('function','7'),add(custom),*turn('function','ok','later')],True),
            ('deferred',dict(fn,defer_loading=True),turn('function'),True)]:
            yield label+'-'+key,dict(input=[dict(role='user',content='test'),*items],
                                     tools=tools(initial)),ok
