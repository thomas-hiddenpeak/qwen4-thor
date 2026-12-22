"""Reproduce caller boundaries against the immutable prior fixture, without editing it."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-prompt-declarations-20261223'
SEARCH = HERE.parent / 'serve-prompt-search-20261223'


def asynchronous(row, enabled):
    def update(item):
        if isinstance(item,list):
            for child in item:
                update(child)
        if isinstance(item,dict):
            if item.get('type') in ('function','function_call') and item.get('name') in ('version','video'):
                if enabled:
                    item['async'] = True
                else:
                    item.pop('async',None)
            for value in item.values():
                update(value)
    # Future declarations and the next call keep their original async flags.
    update(row['pv'])
    update(row['source']['request'])
    update(row['source']['resource'])
    update(row['before']['items'])
    data = [item for page in row['pages'] for item in page['data']]
    update(data[:len(row['before']['items'])])
    return row


def ordered(row, rule):
    s = deepcopy(row)
    items = s['pv']['definition']['request']['input']
    data = [item for page in s['pages'] for item in page['data']]
    before = s['before']['items']
    if rule == 'prior-sync':
        asynchronous(s,False)
    else:
        assert items[2]['type'] == 'function_call'
        if rule in ('search-first','search-last','search-distinct'):
            key = 'prior_search' if rule == 'search-distinct' else 'cold'
            insertion = [dict(type='tool_search_call',call_id=key,arguments={}),
                         dict(type='tool_search_output',call_id=key,tools=[])]
            saved = [dict(item,id='search_'+str(i),execution='client',status='completed')
                     for i,item in enumerate(insertion)]
            index = 2 if rule != 'search-last' else 4
        else:
            role = rule.split('-')[-1]
            if rule.startswith('async'):
                items[2]['async'] = before[2]['async'] = data[2]['async'] = True
            insertion = [dict(type='message',role=role,content='Earlier')]
            saved = [dict(type='message',role=role,id='turn_boundary',status='completed',
                          content=[dict(type='input_text',text='Earlier')])]
            index = 3
        items[index:index] = insertion
        before[index:index] = deepcopy(saved)
        data[index:index] = saved
    s['pages'] = []
    limit = s['limit']
    for i in range(0,len(data),limit):
        rows = data[i:i+limit]
        s['pages'].append(dict(object='list',data=rows,first_id=rows[0]['id'],last_id=rows[-1]['id'],
                               has_more=i+limit<len(data)))
    s['calls'] = 1+len(s['pages'])
    s['outcome'] = 'ok' if rule in ('async-developer','sync-user','search-distinct') else 'invalid'
    return s


def cases():
    base = runpy.run_path(str(HERE/'history.py'))['cases']()
    return {mode+'/boundary/'+rule:ordered(base[mode+'/parent/named'],rule)
            for mode in ('get','key')
            for rule in ('prior-sync','sync-developer','async-developer','sync-system','sync-user',
                         'search-first','search-last','search-distinct')}


def revised():
    return {k:asynchronous(deepcopy(row),True)
            for k,row in runpy.run_path(str(SEARCH/'search.py'))['cases']().items()}
