"""Project title lookup with independently saved public MCP declarations."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


SUCCESS = {'success', 'live', 'empty', 'empty-null', 'shadow', 'activate', 'session', 'choose'}


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('parent', 'followup', 'additional', 'reference'):
            rules = ['success', 'directory-page', 'approval-page']
            if mode != 'ok':
                rules += ['missing', 'two', 'changed', 'excluded', 'programmatic',
                          'headers', 'auth', 'duplicate', 'bad-filter', 'bad-caller', 'no-review']
                if split in ('parent','followup'):
                    rules += ['override', 'bad-override']
                    rules += ['live', 'choice', 'empty-null']
                if split != 'reference':
                    rules += ['empty']
                if split == 'followup':
                    rules += ['activate', 'activation-denied']
                if split == 'additional':
                    rules += ['session', 'session-never', 'shadow', 'choose', 'wrong-choice']
                if split == 'parent':
                    rules += ['session-deferred']
                if split != 'followup':
                    rules += ['no-approval']
                if split == 'additional':
                    rules += ['wrong-role', 'stale']
                if split == 'reference':
                    rules += ['missing-original', 'incomplete', 'superseded', 'not-public']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src, body = s['source'], s['body']
                request, parent = src['request'], src['resource']
                pv, fv = [s[k]['definition']['request'] for k in ('pv','fv')]
                before = s['before']['items']
                page = [row for batch in s['pages'] for row in batch['data']]
                if split == 'parent':
                    live_tools = request['tools']
                    pv['tools'] = deepcopy(parent['tools'])
                    del request['tools']
                    directory = pv['tools']
                    tool = directory[0]
                elif split == 'followup':
                    live_tools = body['tools']
                    # A first approval cannot drop a required live credential.
                    if rule != 'live':
                        del request['tools'][0]['authorization']
                    fv['tools'] = deepcopy(body['tools'])
                    del fv['tools'][0]['authorization']
                    del body['tools']
                    directory = fv['tools']
                    tool = directory[0]
                else:
                    tool = parent['tools'].pop(0)
                    assert request['tools'].pop(0)['server_label'] == 'project'
                    if split == 'additional':
                        old = dict(tool, allowed_tools=['other'])
                        pair = [dict(type='additional_tools', id=before[i]['id'],
                                     role='developer', tools=[t]) for i,t in enumerate((old,tool),1)]
                        pv['input'][1:] = pair
                        src['history'] = dict(referenced_items=[])
                    else:
                        binding = dict(call_id='discover', execution='client', status='completed')
                        pair = [dict(type='tool_search_call', id=before[1]['id'],
                                     arguments={'query':'records'}, **binding),
                                dict(type='tool_search_output', id=before[2]['id'], tools=[tool], **binding)]
                        pv['input'][1:] = [dict(type='item_reference',id=row['id']) for row in pair]
                        src['history'] = dict(referenced_items=pair)
                    directory = pair[1]['tools']
                if rule == 'missing':
                    del tool['server_url']
                if rule == 'two':
                    tool['tunnel_id'] = 'second'
                if rule == 'changed':
                    tool['server_url'] = 'https://other.invalid/mcp'
                if rule == 'excluded':
                    tool['allowed_tools'] = {'tool_names':['other']}
                if rule == 'programmatic':
                    tool['allowed_callers'] = ['programmatic']
                if rule == 'no-approval':
                    tool['require_approval'] = {'never':{'read_only':True}}
                if rule == 'bad-filter':
                    tool['allowed_tools'] = {'tool_names':None}
                if rule == 'bad-caller':
                    tool['allowed_callers'] = ['direct','direct']
                if rule == 'headers':
                    tool['headers'] = {'X-Example':'[redacted]'}
                if rule == 'auth':
                    tool['authorization'] = '[redacted]'
                if rule == 'duplicate':
                    directory.append(deepcopy(tool))
                if rule == 'no-review':
                    src['review'][0]['approve'] = False
                if rule in ('override','bad-override'):
                    live = body if split == 'followup' else request
                    live['tools'] = []
                    if rule == 'bad-override':
                        live['tools'] = deepcopy(directory)
                        tool['headers'] = {'X-Example':'[redacted]'}
                if rule in ('live','choice'):
                    live, defaults = (body,fv) if split == 'followup' else (request,pv)
                    live['tools'] = live_tools
                    tool['allowed_tools'] = ['other']
                    defaults['tool_choice'] = dict(type='mcp',server_label='project',
                                                   name='other' if rule == 'live' else 'read_project_record')
                if rule in ('choose','wrong-choice'):
                    pv['tool_choice'] = dict(type='allowed_tools',mode='required',tools=[
                        dict(type='mcp',server_label='project',
                             name='read_project_record' if rule=='choose' else 'other')])
                if rule in ('session','session-never','session-deferred'):
                    request['conversation'] = 'conv_docs'
                    parent['conversation'] = dict(id='conv_docs')
                    src['history']['inherited'] = dict(conversation='conv_docs',items=[])
                    if rule == 'session-deferred':
                        tool['defer_loading'] = True
                        parent['tools'][0]['defer_loading'] = True
                    if rule == 'session-never':
                        tool['require_approval'] = {'never':{'read_only':True}}
                if rule == 'shadow':
                    # The second developer declaration supersedes this template default.
                    old = dict(tool, allowed_tools=['other'])
                    del body['tools']
                    fv['tools'] = [old]
                    s['reply']['tools'] = [deepcopy(old)]
                if rule in ('activate', 'activation-denied'):
                    # Approval only. With no synchronous function waiting, a developer
                    # message can install a new catalog before returning the decision.
                    src['results'].clear()
                    del parent['output'][1], before[5], body['input'][1]
                    s['proof'] = dict(call_ids=[])
                    del fv['tools']
                    s['reply']['tools'] = []
                    fv['input'] = [dict(type='additional_tools',role='developer',tools=[tool])]
                    s['promptItems'] = []
                    if rule == 'activation-denied':
                        tool['allowed_tools'] = ['other']
                    items = deepcopy(before)+[dict(fv['input'][0],id=page[8]['id']),page[9]]
                    s['pages'] = [dict(object='list',data=items[i:i+2],first_id=items[i]['id'],
                                       last_id=items[i:i+2][-1]['id'],has_more=i+2<len(items))
                                  for i in range(0,len(items),2)]
                    s['calls'] = 1+len(s['pages'])
                if rule == 'wrong-role':
                    pair[0]['role'] = 'user'
                if rule == 'stale':
                    pair[0]['tools'],pair[1]['tools'] = pair[1]['tools'],pair[0]['tools']
                if rule == 'not-public':
                    tool['headers'] = {}
                if rule == 'missing-original':
                    src['history']['referenced_items'] = pair[:1]
                if rule == 'incomplete':
                    pair[1]['status'] = 'incomplete'
                if rule == 'superseded':
                    pair[1]['tools'] = [dict(tool, allowed_tools=['other'])]
                if split in ('additional','reference'):
                    before[1:3] = deepcopy(pair)
                    for k, row in enumerate(pair,1):
                        assert page[k]['id'] == row['id']
                        page[k].clear()
                        page[k].update(deepcopy(row))
                if rule in ('empty','empty-null'):
                    tool.update(authorization='',headers={} if rule == 'empty' else None)
                if rule == 'directory-page':
                    page[4]['server_label'] = 'other'
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    page[7]['arguments'] = '{}'
                    s['failure_at'] = 5
                s['outcome'] = 'ok' if rule in SUCCESS else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    if not extended:
        return {k:v for k,v in samples.items() if not k.startswith('ok/') and k.endswith('/success')}
    return samples
