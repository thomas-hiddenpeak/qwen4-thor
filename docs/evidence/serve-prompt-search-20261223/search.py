"""Trusted historical searches in registration. The service never dispatches these calls."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-prompt-declarations-20261223'

TOP = ('config-client','config-server','config-twice','config-null','config-extra','progress-alone','ends-empty')
RULES = TOP + ('client','server','omitted','nulls','null-status','client-order','unfinished-ignored','server-missing-id','progress','unfinished','wrong-owner',
         'orphan','repeat','no-result','bad-args','bad-id','partial-call','bad-status',
         'server-id','wrong-source','late-wins','bad-page','wrong-input','second-server',
         'overwritten','later-custom','earlier-function','later-args','earlier-args','changed-args-page')


def search(row, rule):
    sample = deepcopy(row)
    follow = rule in ('later-custom','earlier-function','later-args','earlier-args','changed-args-page')
    request = sample['fv' if follow else 'pv']['definition']['request']
    items = request['input']
    position = len(sample['before']['items'])+1 if follow else 1
    assert items[1]['type'] == 'additional_tools'
    tools = items.pop(1)['tools']
    data = [item for page in sample['pages'] for item in page['data']]
    assert data.pop(position)['type'] == 'additional_tools'
    server = rule in ('server','server-id','second-server','config-server')
    header = dict(execution='server' if server else 'client',
                  call_id=None if server else 'search_choice', status='completed')
    call = dict(type='tool_search_call',arguments=dict(paths=['version','video']),**header)
    result = dict(type='tool_search_output',tools=tools,**header)
    pair = [call,result]
    if rule.startswith('config-'):
        option = dict(type='tool_search', description='Find registered tools')
        if not server:
            option['execution'] = 'client'
        if rule == 'config-null':
            option['execution'] = None
        if rule == 'config-extra':
            option['headers'] = {}
        request['tools'] = [option, option] if rule == 'config-twice' else [option]
    if rule in ('progress-alone','ends-empty'):
        result['status'] = 'in_progress'
        if rule == 'ends-empty':
            pair.append(dict(result,status='completed',tools=[]))
    if rule in ('omitted','nulls'):
        for item in pair:
            for key in ('status','execution'):
                if rule == 'omitted':
                    del item[key]
                else:
                    item[key] = None
    if rule == 'null-status':
        call['status'] = result['status'] = None
        result['id'] = None
    if rule == 'client-order':
        pair.insert(1,dict(call,call_id='parallel',arguments=dict(query='also')))
        pair.insert(2,dict(result,call_id='parallel',tools=[]))
    if rule == 'unfinished-ignored':
        pair.insert(0,dict(call,call_id='earlier'))
        pair.insert(1,dict(result,call_id='earlier',status='incomplete',tools=[dict(type='custom',name='version')]))
    if rule == 'server-missing-id':
        for item in pair:
            item.update(execution='server')
            del item['call_id']
    if rule == 'progress':
        pair.insert(1,dict(result,status='in_progress',tools=[dict(type='custom',name='version')]))
    if rule == 'unfinished':
        result['status'] = 'incomplete'
    if rule == 'wrong-owner':
        result['call_id'] = 'other'
    if rule == 'orphan':
        pair.pop(0)
    if rule == 'repeat':
        pair.extend(deepcopy(pair))
    if rule == 'no-result':
        pair.pop()
    if rule == 'bad-args':
        del call['arguments']
    if rule == 'bad-id':
        call['call_id'] = result['call_id'] = ''
    if rule == 'partial-call':
        call['status'] = 'incomplete'
    if rule == 'bad-status':
        call['status'] = 'finished'
    if rule == 'server-id':
        call['call_id'] = result['call_id'] = 'unexpected'
    if rule == 'wrong-source':
        result.update(execution='server',call_id=None)
    if rule in ('late-wins','overwritten'):
        extra = dict(type='additional_tools',role='developer',tools=[dict(type='custom',name='version')])
        pair.insert(0 if rule == 'late-wins' else len(pair),extra)
    if rule == 'second-server':
        pair.insert(1,dict(call,arguments=dict(paths=['later'])))
        pair.append(dict(result,tools=[]))
    items.extend(pair)
    projections = []
    for index, item in enumerate(pair):
        saved = dict(deepcopy(item),id='item_search_'+str(index))
        if item['type'].startswith('tool_search_'):
            saved['status'] = item.get('status') or 'completed'
            saved['execution'] = item.get('execution') or 'client'
            saved.setdefault('call_id',None)
        projections.append(saved)
    data[position:position] = deepcopy(projections)
    if not follow:
        before = sample['before']['items']
        assert before.pop(position)['type'] == 'additional_tools'
        before[position:position] = projections
    if rule in ('bad-page','changed-args-page'):
        data[position]['arguments']['paths'] = ['wrong']
    elif rule == 'wrong-input':
        data[position+1]['tools'][0]['name'] = 'other'
    limit = sample['limit']
    sample['pages'] = []
    for offset in range(0, len(data), limit):
        chunk = data[offset:offset+limit]
        sample['pages'].append(dict(object='list', data=chunk, first_id=chunk[0]['id'],
                                    last_id=chunk[-1]['id'], has_more=offset+limit<len(data)))
    sample['calls'] = 1 + len(sample['pages'])
    sample['outcome'] = 'ok' if rule in ('client','server','config-client','config-server','omitted','null-status','server-missing-id','client-order',
                                            'unfinished-ignored','progress','late-wins',
                                         'second-server','later-custom','later-args') else 'invalid'
    return sample


def cases():
    originals = runpy.run_path(str(PREVIOUS/'declarations.py'))['cases']()
    new = runpy.run_path(str(PREVIOUS/'dispatch.py'))['cases']()
    follow = {'later-custom':'custom','earlier-function':'old','later-args':'new-args',
              'earlier-args':'old-args','changed-args-page':'custom'}
    resume = ('client','config-client','config-server','omitted','server','null-status','client-order','unfinished-ignored','server-missing-id','late-wins','second-server','bad-page','wrong-input',*follow)
    return {mode+'/'+rule: search(new[mode+'/'+follow[rule]] if rule in follow else originals[mode+'/extra'],rule)
            for mode in ('get','key','ok') for rule in RULES if mode != 'ok' or rule in resume}
