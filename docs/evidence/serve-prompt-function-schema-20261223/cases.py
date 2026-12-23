"""Typed declarations retained before project lookup, activation and resume."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
CLOSED = dict(type='object', properties=dict(title=dict(type='string')),
              required=['title'], additionalProperties=False)
OPEN = dict(type='object', properties=dict(title=dict(type='string')))
BROKEN = {'$ref':'#/$defs/missing'}
STRICT = dict(strict=True, parameters=CLOSED, output_schema=CLOSED)
SUCCESS = {
    'strict': STRICT,
    'nullable': dict(strict=None, parameters=None, output_schema=None),
    'infer': dict(parameters=OPEN),
    'advisory': dict(strict=False, parameters=dict(type='object', extra='raw')),
    'fallback': dict(parameters=dict(type='object', extra='raw')),
    'referenced': dict(strict=True, parameters={'$ref':'#/$defs/title','$defs':{'title':CLOSED}}),
    'open': dict(output_schema=dict(OPEN,additionalProperties={'type':'string'})),
    'boolean': dict(output_schema={'$defs':{'a/b':True},'anyOf':[False,{'$ref':'#/$defs/a~1b'}]}),
    'free': dict(output_schema=dict(properties={'ok':True},required=['other'],additionalProperties=True)),
    'recursive': dict(output_schema=dict(type='array',items={'$ref':'#'})),
    'union': dict(output_schema={'anyOf':[{'type':'number'},{'type':'null'}]}),
    'deferred': dict(defer_loading=True,strict=False,parameters=OPEN),
    'search': dict(parameters=OPEN),
}
NEGATIVE = {
    'output-missing':dict(output_schema=BROKEN),
    'output-root-loop':dict(output_schema={'$ref':'#'}),
    'output-type':dict(output_schema=dict(type='nonsense')),
    'output-required':dict(output_schema=dict(type='object',required=123)),
    'output-unknown':dict(output_schema={'not':{}}),
    'output-boolean-ref':dict(output_schema={'$defs':{'truth':True},'const':True,'$ref':'#/const'}),
    'output-unused':dict(output_schema={'$defs':{'dead':{'type':'number','minLength':3}}}),
    'output-additional':dict(output_schema=dict(additionalProperties=BROKEN)),
    'output-enum':dict(output_schema={'enum':[{'id':1},{'id':1.0}]}),
    'output-any':dict(output_schema={'anyOf':[]}),
    'output-range':dict(output_schema=dict(type='array',minItems=3,maxItems=1)),
    'strict-open':dict(strict=True,parameters=OPEN),
    'strict-missing':dict(strict=True,parameters=dict(CLOSED,required=[])),
    'strict-root':dict(strict=True,parameters={'type':'string'}),
    'strict-ref':dict(strict=True,parameters=BROKEN),
    'strict-hidden':dict(strict=True,parameters=dict(CLOSED,**{'$defs':{'dead':OPEN}})),
    'strict-bool':dict(strict=True,parameters=dict(CLOSED,properties=dict(title=True))),
    'deferred-ref':dict(defer_loading=True,strict=False,parameters=BROKEN),
    'search-ref':dict(strict=False,parameters=BROKEN),
    'search-parameters':dict(parameters=OPEN),
}


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for slot in ('parent','followup','history'):
            for name, declaration in (SUCCESS|NEGATIVE).items():
                if mode == 'ok' and (slot != 'parent' or name not in (
                        'strict','open','boolean','strict-ref','output-missing','output-boolean-ref')):
                    continue
                if slot == 'history' and (name.startswith(('search','deferred')) or name in ('advisory','fallback')):
                    continue
                s=deepcopy(seed[mode+'/title/history'])
                settings=s['fv' if slot=='followup' else 'pv']['definition']['request']
                tool=dict(type='function',name='title',**deepcopy(declaration))
                group=dict(type='namespace',name='docs',description='Query',tools=[tool])
                if slot == 'history':
                    before=s['before']['items']
                    pair=[]
                    for i,child in enumerate((tool,dict(type='function',name='title')),1):
                        row=dict(type='additional_tools',role='developer',id=before[i]['id'],
                                 tools=[dict(group,tools=[child])])
                        pair.append(row)
                        s['pages'][i//2]['data'][i%2]=deepcopy(row)
                    settings['input'][1:]=deepcopy(pair)
                    s['source']['history']=dict(referenced_items=[])
                    before[1:3]=deepcopy(pair)
                else:
                    settings['tools']=[group if slot=='parent' else tool]
                    if name.startswith('search'):
                        search=dict(type='tool_search',execution='client')
                        if name=='search-parameters':
                            search['parameters']=BROKEN
                        settings['tools'].append(search)
                if mode=='ok' and name in NEGATIVE:
                    s['issued']=deepcopy(s['pv'])
                    s['issued']['definition']['request']['tools'][0]['tools']=[
                        dict(type='function',name='title',**deepcopy(STRICT))]
                s['outcome']='ok' if name in SUCCESS else 'invalid'
                samples[mode+'/'+slot+'/'+name]=s
    return samples


def boundaries():
    original=runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples={}
    limit=2**31-1
    def nested(kind, maximum):
        child = dict(type=kind)
        if kind=='string':
            child['maxLength']=maximum
        else:
            child.update(maxItems=maximum,items=dict(type='integer'))
        return dict(type='object',properties=dict(value=child))
    tip=nested('string',limit+1)
    fn=dict(type='function',name='title')
    ok = {
        'last-string':dict(fn,parameters=nested('string',limit)),
        'last-array':dict(fn,parameters=nested('array',limit)),
        'explicit':dict(fn,strict=False,parameters=tip),
        'stopped':dict(fn,parameters=dict(tip,additionalProperties=True)),
        'true':dict(type='tool_search',execution='client',parameters=True),
        'false':dict(type='tool_search',execution='client',parameters=False),
    }
    invalid = {
        'long-string':dict(fn,parameters=tip),
        'long-array':dict(fn,strict=None,parameters=nested('array',limit+1)),
        'long-ref':dict(fn,parameters={'$ref':'#/$defs/root','$defs':{'root':tip}}),
        'long-min':dict(fn,parameters=dict(type='object',properties=dict(ids=dict(
            type='array',items=dict(type='string'),minItems=limit+1)))),
    }
    for mode in ('get','key'):
        for slot in ('parent','followup'):
            for name,tool in (ok|invalid).items():
                s=deepcopy(original[mode+'/title/history'])
                settings=s['pv' if slot=='parent' else 'fv']['definition']['request']
                settings.update(tools=[deepcopy(tool)])
                s['outcome']='ok' if name in ok else 'invalid'
                samples[mode+'/'+slot+'/'+name]=s
    return samples
