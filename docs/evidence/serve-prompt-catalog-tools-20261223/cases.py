"""Retained catalog choices are checked before the live project-query overrides them."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
SUCCESS = {'global','qualified','bare','mixed','qualified-pick','override','override-kind',
           'global-first','public-reserved','allowed','unknown-late','unqualified',
           'activated','delayed','followup','restore','sibling','deferred-shadow'}
NEGATIVE = {'program-only','ambiguous','extra','bad-name','too-long','wrong-space','same-slot',
            'twice','child-twice','missing-description','bad-namespace','bad-flags','invalid-caller',
            'unknown-private','nested','allowed-extra','allowed-child','bad-mode','bad-async',
            'followup-invalid','overwritten','superseded','inactive','blocked-first','followup-invalid-slot'}


def cases(*, issued=True):
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for family in ('function','custom'):
            for name in sorted(SUCCESS | NEGATIVE):
                if mode=='ok' and name not in ('qualified','activated','followup','ambiguous','program-only'):
                    continue
                s=deepcopy(seed[mode+'/title/history'])
                before=s['before']['items']
                settings=s['fv' if name.startswith('followup') else 'pv']['definition']['request']
                tool=dict(type=family,name='title')
                other='function' if family=='custom' else 'custom'
                pick=dict(tool)
                space=dict(type='namespace',name='docs',description='Records',tools=[tool])
                group=[space]
                settings.update(tools=group,tool_choice=pick)
                if name in ('qualified','qualified-pick','wrong-space','allowed-child','followup-invalid','followup'):
                    pick['name']='docs.title'
                if name in ('global','public-reserved'):
                    group[:]=[tool]
                if name=='public-reserved':
                    pick['name']=tool['name']='q4t_builtin_docs'
                if name=='bare':
                    group.append(dict(type=other,name='title'))
                if name in ('global-first','blocked-first'):
                    group.append(dict(pick))
                    (tool if name=='global-first' else group[-1])['allowed_callers']=['programmatic']
                if name in ('mixed','qualified-pick','ambiguous','deferred-shadow','delayed'):
                    second=dict(tool)
                    group.append(dict(space,name='news',tools=[second]))
                    if name=='mixed':
                        second['type']=other
                    if name in ('deferred-shadow','delayed'):
                        second['defer_loading']=True
                        group.append(dict(type='tool_search',execution='client'))
                        if name=='delayed':
                            pick['name']='news.title'
                if name in ('program-only','followup-invalid','allowed-child','restore'):
                    tool['allowed_callers']=['programmatic']
                if name=='unknown-late':
                    pick['name']='not_declared_yet'
                if name=='unknown-private':
                    pick['name']='q4t_ns_hidden'
                if name=='extra':
                    pick['extra']=True
                if name=='wrong-space':
                    pick['namespace']='docs'
                if name=='too-long':
                    pick['name']='界'*86
                if name=='bad-name':
                    tool['name']='bad<name'
                if name=='bad-namespace':
                    space['name']='bad>ns'
                if name in ('same-slot','followup-invalid-slot'):
                    group.extend([dict(pick),dict(pick,type=other)])
                if name=='child-twice':
                    space['tools'].append(dict(tool,type=other))
                if name=='twice':
                    group.append(dict(space,tools=[dict(tool,name='other')]))
                if name=='missing-description':
                    del space['description']
                if name=='bad-flags':
                    tool['defer_loading']=None
                if name=='bad-async':
                    tool['async']=None
                if name=='invalid-caller':
                    tool['allowed_callers']=['direct','direct']
                if name=='nested':
                    space['tools']=[dict(type='namespace',name='sub',tools=[tool],description='records')]
                if name.startswith('allowed'):
                    settings['tool_choice']=dict(type='allowed_tools',mode='auto',tools=[pick])
                    if name=='allowed-extra':
                        pick['extra']=True
                if name=='bad-mode':
                    settings['tool_choice']='sometimes'
                if name in ('activated','restore','overwritten','sibling','override','override-kind','superseded','inactive'):
                    if name=='activated':
                        tool['defer_loading']=True
                        group.append(dict(type='tool_search',execution='client'))
                    row=dict(type='additional_tools',role='developer',id=before[1]['id'])
                    child=dict(type=family,name='title')
                    if name in ('overwritten','superseded'):
                        child['allowed_callers']=['programmatic']
                    if name=='sibling':
                        child['name']='subtitle'
                    if name=='override-kind':
                        tool['type']=other
                    if name=='superseded':
                        child['allowed_callers']=[]
                    patch=dict(space,tools=[child])
                    pair=[dict(row,tools=[patch]),dict(row,id=before[2]['id'],tools=[dict(space,tools=[
                          dict(type=family,name='title' if name=='superseded' else 'url')])])]
                    if name=='inactive':
                        binding=dict(call_id='q',execution='client')
                        tool['allowed_callers']=['programmatic']
                        pair=[dict(binding,id=before[1]['id'],type='tool_search_call',arguments={},status='completed'),
                              dict(binding,id=before[2]['id'],type='tool_search_output',tools=[patch],status='incomplete')]
                    settings['input'][1:]=deepcopy(pair)
                    s['source']['history']=dict(referenced_items=[])
                    before[1:3]=deepcopy(pair)
                    for i,entry in enumerate(pair,1):
                        s['pages'][i//2]['data'][i%2]=deepcopy(entry)
                if issued and mode=='ok' and name in NEGATIVE:
                    # Sign a valid interrupted turn, then change only the
                    # retained parent before attempting to recover.
                    s['issued']=deepcopy(s['pv'])
                    original=s['issued']['definition']['request']
                    if name=='ambiguous':
                        original['tool_choice']['name']='docs.title'
                    else:
                        assert name=='program-only'
                        original['tools'][0]['tools'][0]['allowed_callers']=['direct']
                s['outcome']='ok' if name in SUCCESS else 'invalid'
                samples[mode+'/'+family+'/'+name]=s
    return samples
