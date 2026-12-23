"""Active direct functions and the hosted model-name table."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
BAD = ('direct','registered','additional','completed','zero','dual','replace-custom')
OK = ('custom','namespace','prefix','lifecycle','off','empty','omitted','shadowed',
      'replace-function','inactive','deferred','program')
NAME = 'multi_agent_list_agents'


def change(s, route, name):
    parent = route=='parent'
    src = s['source']
    body = src['request'] if parent else s['body']
    reply = src['resource'] if parent else s['reply']
    version = s['pv' if parent else 'fv']['definition']['request']
    if name!='omitted':
        body['multi_agent'] = None if name=='empty' else dict(enabled=name!='off')
    if name=='zero':
        body['multi_agent']['max_concurrent_subagents'] = 0
    tool = dict(type='function',name=NAME,strict=True,parameters=dict(type='object',
                properties={},required=[],additionalProperties=False))
    if name=='custom':
        tool = dict(type='custom',name=NAME)
    if name=='namespace':
        tool = dict(type='namespace',name='docs',description='Records',tools=[tool])
    if name=='prefix':
        tool['name'] += '_local'
    if name=='lifecycle':
        tool['name'] = 'multi_agent_close_subagent'
    if name in ('program','dual'):
        tool['allowed_callers'] = ['programmatic'] if name=='program' else ['direct','programmatic']
    if name=='shadowed':
        version['tools'] = [tool]
    elif name in ('additional','completed','inactive','replace-custom','replace-function'):
        before = s['before']['items']
        first = dict(type='additional_tools',role='developer',id=before[1]['id'])
        second = dict(first,id=before[2]['id'])
        custom = dict(type='custom',name=NAME)
        pair = [dict(first, tools=[tool]),dict(second, tools=[dict(tool,name='unrelated')])]
        if name=='replace-custom':
            pair = [dict(first, tools=[custom]), dict(second, tools=[tool])]
        elif name=='replace-function':
            pair[1] = dict(second,tools=[custom])
        elif name in ('completed','inactive'):
            link=dict(execution='client',call_id='q')
            pair=[dict(link,id=first['id'],type='tool_search_call',arguments={},status='completed'),
                  dict(link,id=second['id'],type='tool_search_output',tools=[tool],
                       status='completed' if name=='completed' else 'incomplete')]
        version['input'][1:] = deepcopy(pair)
        src['history'] = dict(referenced_items=[])
        before[1:3] = deepcopy(pair)
        for i,entry in enumerate(pair,1):
            s['pages'][i//2]['data'][i%2] = deepcopy(entry)
    else:
        group = [tool]
        if name=='deferred':
            tool['defer_loading']=True
            group.append(dict(type='tool_search',execution='client'))
        if name in ('dual','program'):
            group.append(dict(type='programmatic_tool_calling'))
        body['tools'].extend(deepcopy(group))
        reply['tools'].extend(deepcopy(group))
        if name=='registered':
            version['tools']=body.pop('tools')
            version['tools'][0].pop('authorization')


def cases(*, original=False):
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for route in ('parent','child'):
            for name in (*BAD,*OK):
                if mode=='ok' and (route!='parent' or name in BAD):
                    continue
                if route=='child' and name in ('additional','completed','inactive','replace-custom','replace-function'):
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                change(sample,route,name)
                custom = route=='parent' and name in ('custom','replace-function')
                sample['outcome'] = 'invalid' if name in BAD or (custom and not original) else 'ok'
                if mode=='ok' and custom and not original:
                    # Sign the same child with a legal local parent, then try
                    # recovery with the conflicting parent configuration.
                    saved = deepcopy(sample['source']['request'])
                    saved['multi_agent']['enabled'] = False
                    sample['issuedRequest'] = saved
                samples[f'{mode}/{route}/{name}'] = sample
    return samples
