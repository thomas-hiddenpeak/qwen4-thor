"""Restore public action declarations in a project-query turn. Never execute actions."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


def actions():
    return [
        dict(type='shell',environment=dict(type='container_reference',container_id='cntr_docs')),
        dict(type='local_shell'), dict(type='apply_patch',allowed_callers=['programmatic']),
        dict(type='programmatic_tool_calling'), dict(type='computer'),
        dict(type='computer_use_preview',display_width=800,display_height=600,environment='browser'),
    ]


SINGLE = {tool['type'] for tool in actions()}
SUCCESS = SINGLE | {'success','preview','auto','same-auto','omitted','local','empty','both','override',
                    'allowed','followup','program','null-callers','skills','live'}


def receipt(index=1, owner='cntr_docs'):
    common = dict(call_id='read_'+str(index),status='completed',caller=dict(type='direct'))
    return [
        dict(common,type='shell_call',id='sh_'+str(index),action=dict(commands=['read_project_title'],
             timeout_ms=None,max_output_length=None),environment=dict(type='container_reference',container_id=owner)),
        dict(common,type='shell_call_output',id='out_'+str(index),max_output_length=None,
             output=[dict(stdout='title',stderr='',outcome=dict(type='exit',exit_code=0))]),
    ]


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get','key','ok'):
        for split in ('parent','additional','reference'):
            rules = ['success','preview','command-page','owner-page','approval-page']
            if split != 'parent':
                rules += ['declaration-page']
            if mode != 'ok':
                rules += ['wrong-owner','program-only','invalid-patch','invalid-program','invalid-local',
                          'duplicate','mixed','local','bad-skill','empty','auto','switch-auto','bad-auto',
                          'same-auto','invalid-computer','zero','bad-kind','wrong-type','bad-container']
                if split != 'reference':
                    rules += ['allowed','program','unknown','bad-choice','blocked']
                if split == 'parent':
                    rules += sorted(SINGLE)+['omitted','both','override','override-invalid','followup','bad-followup',
                          'null-callers','skills','too-many','live','live-unknown','live-followup','echo','live-choice']
                if split == 'additional':
                    rules += ['stale','role']
                if split == 'reference':
                    rules += ['missing-original','incomplete','premature']
            for rule in rules:
                if not extended and (mode=='ok' or rule not in SINGLE | {'success','live','live-unknown','live-followup'}):
                    continue
                s = deepcopy(previous[mode+'/title/history'])
                src, pv = s['source'], s['pv']['definition']['request']
                request, parent = src['request'], src['resource']
                before = s['before']['items']
                tools = actions()
                preview = tools.pop()
                if rule in SINGLE:
                    tools = [t for t in tools+[preview] if t['type']==rule]
                elif rule in ('preview','zero','bad-kind'):
                    tools[-1] = preview
                call = rule not in SINGLE and rule not in ('local','skills','too-many','bad-skill')
                shell = tools[0]
                if rule == 'omitted':
                    del shell['environment']
                if rule == 'empty':
                    shell['environment'] = None
                if rule in ('local','skills','too-many','bad-skill'):
                    env = shell['environment'] = dict(type='local')
                    if rule != 'local':
                        skill = dict(name='title',description='Read a title',path='docs')
                        if rule == 'bad-skill':
                            del skill['description']
                        env['skills'] = [skill]*(201 if rule=='too-many' else 1)
                if rule in ('auto','bad-auto','switch-auto','same-auto'):
                    shell['environment'] = dict(type='container_auto',memory_limit=None)
                if rule == 'invalid-patch':
                    tools[2]['allowed_callers'] = []
                if rule == 'invalid-program':
                    tools[3]['enabled'] = False
                if rule in ('invalid-local','invalid-computer'):
                    tools[1 if rule=='invalid-local' else 4]['allowed_callers'] = ['direct']
                if rule == 'duplicate':
                    tools.append(dict(type='programmatic_tool_calling'))
                if rule == 'mixed':
                    tools.append(preview)
                if rule == 'zero':
                    preview['display_width'] = 0
                if rule == 'bad-kind':
                    preview['environment'] = 'other'
                if rule == 'bad-container':
                    shell['environment']['container_id'] = 'bad'
                if rule == 'wrong-type':
                    shell['environment'] = dict(type='auto')
                if rule == 'program-only':
                    shell['allowed_callers'] = ['programmatic']
                if rule == 'both':
                    shell['allowed_callers'] = ['programmatic','direct']
                if rule == 'null-callers':
                    shell['allowed_callers'] = None
                if split == 'parent':
                    if rule.startswith('live'):
                        if rule == 'live-unknown':
                            tools[3]['enabled'] = True
                        request['tools'].extend(deepcopy(tools))
                    else:
                        del request['tools']
                    parent['tools'].extend(deepcopy(tools))
                    if not rule.startswith('live'):
                        pv['tools'] = deepcopy(parent['tools'])
                    if rule in ('override','override-invalid'):
                        request['tools'] = deepcopy(parent['tools'])
                        pv['tools'][-5]['environment']['container_id'] = ('cntr_old' if rule=='override' else 'bad')
                    if rule in ('followup','bad-followup'):
                        fv = s['fv']['definition']['request']
                        fv['tools'] = deepcopy(s['reply']['tools'])+deepcopy(tools)
                        del s['body']['tools']
                        s['reply']['tools'] = deepcopy(fv['tools'])
                        if rule == 'bad-followup':
                            fv['tools'][-5]['environment']['container_id'] = 'cntr_old'
                    if rule == 'live-followup':
                        s['body']['tools'].append(dict(type='apply_patch',unknown=True))
                        s['reply']['tools'] = deepcopy(s['body']['tools'])
                    if rule == 'echo':
                        parent['tools'][-4]['extra'] = True
                    if rule == 'live-choice':
                        parent['tool_choice'] = request['tool_choice'] = dict(type='apply_patch')
                else:
                    if split == 'additional':
                        old = deepcopy(tools[0])
                        old['environment'] = dict(type='container_reference',container_id='cntr_old')
                        pair = [dict(type='additional_tools',id=before[i]['id'],
                                     role='developer',tools=group) for i,group in enumerate(([old],tools),1)]
                        pv['input'][1:] = pair
                        src['history'] = dict(referenced_items=[])
                    else:
                        binding = dict(call_id='discover',execution='client',status='completed')
                        pair = [dict(type='tool_search_call',id=before[1]['id'],
                                     arguments={'query':'documents'},**binding),
                                dict(type='tool_search_output',id=before[2]['id'],tools=tools,**binding)]
                        pv['input'][1:] = [dict(type='item_reference',id=row['id']) for row in pair]
                        src['history'] = dict(referenced_items=pair)
                    if rule == 'missing-original':
                        src['history']['referenced_items'] = pair[:1]
                    if rule == 'incomplete':
                        pair[1]['status'] = 'incomplete'
                    if rule == 'stale':
                        pair[0]['tools'],pair[1]['tools'] = pair[1]['tools'],pair[0]['tools']
                    if rule == 'role':
                        pair[1]['role'] = 'user'
                    before[1:3] = deepcopy(pair)
                if rule in ('allowed','bad-choice','blocked','unknown','premature','program'):
                    pick = dict(type={'program':'programmatic_tool_calling','unknown':'computer_use_preview',
                                      'blocked':'apply_patch'}.get(rule,'shell'))
                    if rule == 'bad-choice':
                        pick['name'] = 'different'
                    pv['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[pick])
                if call:
                    batch = receipt(owner={'wrong-owner':'cntr_old','bad-auto':'wrong'}.get(rule,'cntr_docs'))
                    if rule in ('same-auto','switch-auto'):
                        batch += receipt(2,'cntr_docs' if rule=='same-auto' else 'cntr_switched')
                    parent['output'][1:1] = batch
                    before[5:5] = deepcopy(batch)
                    parent['max_tool_calls'] = request['max_tool_calls'] = 2+len(batch)//2
                    # The input list grows by one page per extra pair.
                    s['budget'] += len(batch)//2
                    s['calls'] += len(batch)//2
                items = deepcopy(before)+[row for page in s['pages'] for row in page['data']][8:]
                if rule in ('command-page','owner-page'):
                    if rule == 'command-page':
                        items[5]['action']['commands'] = ['different']
                    else:
                        items[5]['environment']['container_id'] = 'cntr_other'
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    items[9]['arguments'] = '{}'
                    s['failure_at'] = 6
                if rule == 'declaration-page':
                    items[2]['tools'][0]['environment']['container_id'] = 'cntr_other'
                    s['failure_at'] = 3
                pages = s['pages'] = []
                for i in range(0,len(items),2):
                    pair = items[i:i+2]
                    pages.append(dict(object='list',data=pair,first_id=pair[0]['id'],last_id=pair[-1]['id'],
                                      has_more=i+2<len(items)))
                assert len(pages)==s['budget'], (len(pages),s['budget'],rule)
                s['outcome'] = 'ok' if rule in SUCCESS else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    return samples
