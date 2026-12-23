"""Project title lookup with independently saved public MCP declarations."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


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
                if split != 'followup':
                    rules += ['no-approval']
                if split == 'additional':
                    rules += ['wrong-role', 'stale']
                if split == 'reference':
                    rules += ['missing-original', 'incomplete', 'superseded']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src, body = s['source'], s['body']
                request, parent = src['request'], src['resource']
                pv, fv = [s[k]['definition']['request'] for k in ('pv','fv')]
                before = s['before']['items']
                page = [row for batch in s['pages'] for row in batch['data']]
                if split == 'parent':
                    pv['tools'] = deepcopy(parent['tools'])
                    del request['tools']
                    directory = pv['tools']
                    tool = directory[0]
                elif split == 'followup':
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
                    tool['headers'] = {}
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
                        tool['headers'] = None
                if rule == 'wrong-role':
                    pair[0]['role'] = 'user'
                if rule == 'stale':
                    pair[0]['tools'],pair[1]['tools'] = pair[1]['tools'],pair[0]['tools']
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
                if rule == 'directory-page':
                    page[4]['server_label'] = 'other'
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    page[7]['arguments'] = '{}'
                    s['failure_at'] = 5
                s['outcome'] = 'ok' if rule == 'success' else 'invalid'
                samples[mode+'/'+split+'/'+rule] = s
    if not extended:
        return {k:v for k,v in samples.items() if not k.startswith('ok/') and k.endswith('/success')}
    return samples
