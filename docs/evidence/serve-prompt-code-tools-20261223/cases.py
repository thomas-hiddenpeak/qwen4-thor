"""Read an existing interpreter receipt and settle the approved project-query tool."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


SUCCESS = {'success','hidden','auto','memory','direct','failed','callers','override','followup','allowed','null-callers','same-auto'}


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('parent', 'additional', 'reference'):
            rules = ['success','hidden','output-page','code-page','owner-page','approval-page']
            if split != 'parent':
                rules += ['declaration-page']
            if mode != 'ok':
                rules += ['auto','memory','direct','failed','callers','container','missing','owner','extra','wrong',
                          'empty','memory-limit','missing-outputs','unrequested','twice','unknown-output','no-review',
                          'duplicates','empty-allow','only-program','rogue-field','invalid-policy',
                          'null-callers','long-id','extra-output','large-code','owner-echo',
                          'bad-auto','long-auto','other-auto','same-auto','switch-auto']
                if split != 'reference':
                    rules += ['allowed','bad-choice','irrelevant']
                if split == 'parent':
                    rules += ['override','override-invalid','echo','followup','bad-followup','live-missing',
                              'live-caller','live-followup','live-removed','live-policy','live-selection']
                if split == 'additional':
                    rules += ['stale','role']
                if split == 'reference':
                    rules += ['missing-original','incomplete','premature']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src, pv = s['source'], s['pv']['definition']['request']
                request, parent = src['request'], src['resource']
                before = s['before']['items']
                tool = dict(type='code_interpreter',container='cntr_docs')
                logs = [dict(type='logs',logs='1\\n')]
                call = dict(id='ci_docs',type='code_interpreter_call',status='completed',container_id='cntr_docs',
                            code='print(1)',outputs=logs)
                if split == 'parent':
                    parent['tools'].append(deepcopy(tool))
                    pv['tools'] = deepcopy(parent['tools'])
                    del request['tools']
                    tool = pv['tools'][-1]
                else:
                    if split == 'additional':
                        old = dict(tool, container='cntr_other')
                        pair = [dict(type='additional_tools', id=before[i]['id'],
                                     role='developer', tools=[t]) for i,t in enumerate((old,tool),1)]
                        pv['input'][1:] = pair
                        src['history'] = dict(referenced_items=[])
                    else:
                        binding = dict(call_id='discover', execution='client', status='completed')
                        pair = [dict(type='tool_search_call', id=before[1]['id'],
                                     arguments={'query':'documents'}, **binding),
                                dict(type='tool_search_output', id=before[2]['id'], tools=[tool], **binding)]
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
                if rule in ('allowed','bad-choice','premature','irrelevant'):
                    pick = dict(type='code_interpreter')
                    if rule == 'bad-choice':
                        pick['name'] = 'other'
                    if rule == 'irrelevant':
                        pick['type'] = 'shell'
                    pv['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[pick])
                if rule in ('override','override-invalid'):
                    request['tools'] = deepcopy(parent['tools'])
                    tool['container'] = 'cntr_other' if rule == 'override' else 'bad/path'
                if rule in ('followup','bad-followup'):
                    fv = s['fv']['definition']['request']
                    fv['tools'] = deepcopy(s['reply']['tools'])+[deepcopy(tool)]
                    del s['body']['tools']
                    s['reply']['tools'] = deepcopy(fv['tools'])
                    if rule == 'bad-followup':
                        fv['tools'][-1]['container'] = 'cntr_other'
                if rule == 'echo':
                    parent['tools'][-1]['container'] = 'cntr_other'
                if rule == 'no-review':
                    del src['review']
                if rule == 'auto' or rule.endswith('-auto'):
                    tool['container'] = dict(type='auto',file_ids=['file_model'],memory_limit='4g',
                                             network_policy=dict(type='disabled'))
                if rule == 'memory':
                    tool['container'] = dict(type='auto',memory_limit=None)
                if rule == 'null-callers':
                    tool['allowed_callers'] = None
                if rule == 'long-id':
                    tool['container'] = 'cntr_'+'x'*124
                if rule == 'large-code':
                    call['code'] = ' ' * 65537
                if rule == 'extra-output':
                    call['outputs'] = []
                if rule == 'owner-echo':
                    call['container_id'] = None
                if rule == 'container':
                    tool['container'] = 'cntr_bad/path'
                if rule == 'missing':
                    del tool['container']
                if rule == 'rogue-field':
                    tool['extra'] = True
                if rule == 'memory-limit':
                    tool['container'] = dict(type='auto',memory_limit='3g')
                if rule == 'invalid-policy':
                    tool['container'] = dict(type='auto',network_policy=dict(type='other'))
                if rule == 'direct':
                    tool['allowed_callers'] = ['direct']
                if rule == 'callers':
                    tool['allowed_callers'] = ['direct','programmatic']
                if rule == 'only-program':
                    tool['allowed_callers'] = ['programmatic']
                if rule == 'empty-allow':
                    tool['allowed_callers'] = []
                if rule == 'duplicates':
                    tool['allowed_callers'] = ['direct','direct']
                if rule == 'owner':
                    call['container_id'] = 'cntr_other'
                if rule == 'bad-auto':
                    call['container_id'] = 'cntr_bad/path'
                if rule == 'long-auto':
                    call['container_id'] = 'cntr_' + 'x'*124
                if rule == 'other-auto':
                    call['container_id'] = 'file_model'
                if rule == 'failed':
                    call.update(status='failed',code="raise ValueError('x')",outputs=[dict(type='logs',logs='ValueError: x')])
                if rule == 'empty':
                    call['code'] = ''
                if rule == 'extra':
                    call['outputs'][0]['extra'] = 'other'
                if rule == 'wrong':
                    call['outputs'][0]['logs'] = 1
                if rule == 'twice':
                    call['outputs'].append(dict(type='logs',logs='extra'))
                if rule == 'unknown-output':
                    call['outputs'][0]['type'] = 'other'
                if split != 'parent':
                    before[1:3] = deepcopy(pair)
                elif rule not in ('echo','override','override-invalid'):
                    parent['tools'][-1] = deepcopy(tool)
                if rule in ('live-missing','live-caller','live-removed','live-policy','live-selection'):
                    request['tools'] = deepcopy(parent['tools'])
                    if rule == 'live-missing':
                        del request['tools'][-1]['container']
                    if rule == 'live-caller':
                        request['tools'][-1]['allowed_callers'] = []
                    if rule == 'live-policy':
                        request['tools'][-1]['container'] = dict(type='auto',network_policy=dict(type='other'))
                    if rule == 'live-selection':
                        request['tool_choice'] = dict(type='code_interpreter',container='cntr_docs')
                        parent['tool_choice'] = deepcopy(request['tool_choice'])
                    if rule == 'live-removed':
                        pv['tool_choice'] = dict(type='code_interpreter')
                        request['tools'].pop()
                        request.pop('tool_choice',None)
                    parent['tools'] = deepcopy(request['tools'])
                if rule == 'live-followup':
                    s['body']['tools'].append(dict(type='code_interpreter',container='bad'))
                    s['reply']['tools'] = deepcopy(s['body']['tools'])
                parent['max_tool_calls'] = request['max_tool_calls'] = 3
                request['include'] = [] if rule in ('hidden','unrequested') else ['code_interpreter_call.outputs']
                if rule in ('hidden','missing-outputs'):
                    call['outputs'] = None
                parent['output'].insert(1,call)
                stored = dict(call,outputs=None)
                before.insert(5,stored)
                if rule in ('same-auto','switch-auto'):
                    same = rule == 'same-auto'
                    second = dict(call,id='ci_second',container_id='cntr_docs' if same else 'cntr_other')
                    parent['output'].insert(2,second)
                    before.insert(6,dict(second,outputs=None))
                    parent['max_tool_calls'] = request['max_tool_calls'] = 4
                    s['budget'] += 1
                    s['calls'] += 1
                items = deepcopy(before)+[row for page in s['pages'] for row in page['data']][8:]
                if rule in ('output-page','code-page','owner-page'):
                    if rule == 'output-page':
                        items[5]['outputs'] = deepcopy(logs)
                    if rule == 'code-page':
                        items[5]['code'] = 'print(2)'
                    if rule == 'owner-page':
                        items[5]['container_id'] = 'cntr_other'
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    items[8]['arguments'] = '{}'
                    s['failure_at'] = 6
                if rule == 'declaration-page':
                    items[2]['tools'][0]['container'] = 'cntr_other'
                    s['failure_at'] = 3
                pages = s['pages'] = []
                for i in range(0,len(items),2):
                    pair = items[i:i+2]
                    pages.append(dict(object='list',data=pair,first_id=pair[0]['id'],last_id=pair[-1]['id'],
                                      has_more=i+2<len(items)))
                assert len(pages) == s['budget']
                s['outcome'] = 'ok' if rule in SUCCESS else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    if not extended:
        return {k:v for k,v in samples.items() if not k.startswith('ok/') and k.endswith('/success')}
    return samples
