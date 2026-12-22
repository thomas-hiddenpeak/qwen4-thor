"""Use a retained catalog to check native echo and explicit request precedence."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def policy(original, rule):
    row = deepcopy(original)
    body = row['body']
    defaults = row['fv']['definition']['request']
    del body['tool_choice']
    if rule in ('none','posted-auto','deny','posted-none'):
        defaults.update(tool_choice='none')
        if rule == 'posted-auto':
            body.update(tool_choice='auto')
        if rule == 'posted-none':
            defaults.update(tool_choice='auto')
            body.update(tool_choice='none')
    elif rule in ('single','posted-parallel'):
        defaults.update(parallel_tool_calls=False)
        if rule == 'posted-parallel':
            body.update(parallel_tool_calls=True)
    elif rule in ('limit','posted-null'):
        defaults.update(max_tool_calls=1)
        if rule == 'posted-null':
            body.update(max_tool_calls=None)
    elif rule == 'posted-list':
        body['tools'] = deepcopy(defaults['tools'])
        defaults['tools'] = [dict(type='function',name='version')]
    stream = isinstance(row['reply'], str)
    if stream:
        events = [json.loads(v.split('data: ',1)[1]) for v in row['reply'].split('\r\n\r\n') if v]
        snapshots = [e['response'] for e in events if 'response' in e]
    else:
        snapshots = [row['reply']]
    for snap in snapshots:
        if rule == 'deny':
            snap['tool_choice'] = 'none'
        if rule == 'wrong-catalog':
            snap['tools'] = []
    if stream:
        row['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
    row['outcome'] = 'ok' if rule in ('posted-auto','posted-parallel','posted-null','posted-list') else 'invalid'
    return row


def cases():
    base = runpy.run_path(str(HERE/'dispatch.py'))['cases']()
    return {mode+'/'+rule: policy(base[mode+'/default'],rule)
            for mode in ('get','key','ok')
            for rule in ('none','deny','single','limit','wrong-catalog',
                         'posted-auto','posted-parallel','posted-null','posted-list','posted-none')
            if mode != 'ok' or rule in ('posted-auto','posted-parallel','posted-null','posted-list','wrong-catalog')}
