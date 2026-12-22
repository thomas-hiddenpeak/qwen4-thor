"""Reuse an independent project query with retained and transformed MCP history."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent / 'serve-verified-project-title-20261223'


def captured():
    data = (BASE.parent/'serve-compaction-business-20261109'/'automatic.wire').read_bytes()
    frames = [json.loads(r[5:]) for r in data.splitlines() if r.startswith(b'data: {')]
    compact = frames[-1]['response']['output'][0]
    assert compact['type']=='compaction'
    return compact


def examples(source):
    previous = source['source']['resource']['output']
    listing, proposal = [r for r in previous if r['type'].startswith('mcp_')]
    call = source['reply']['output'][0]
    assert listing['type']=='mcp_list_tools' and call['type']=='mcp_call'
    assert call['approval_request_id']==proposal['id']
    assert call['status']=='completed'
    assert all(proposal[k]==call[k] for k in ('server_label','name','arguments'))
    proposal = dict(proposal,id='mcpr_history')
    listing = dict(listing,id='mcpl_history')
    call = dict(call,id='mcp_history',approval_request_id=proposal['id'])
    decision = dict(type='mcp_approval_response',approval_request_id=proposal['id'],approve=True,
                    id='item_decision',reason='prior decision')
    denial = dict(call,status='failed',output=None,error=dict(type='mcp_tool_execution_error',
                  content=dict(code='mcp_approval_denied',message='declined')))
    return dict(catalog=[listing], proposal=[proposal], receipt=[call], sealed=[proposal,decision,call,captured()],
                denied=[proposal,dict(decision,approve=False),denial,captured()])


def public(items):
    stored = deepcopy(items)
    for row in stored:
        if row['type']=='mcp_approval_response':
            row['request_id'] = row['approval_request_id']
    return stored


def cases(*, extended=True):
    prior = runpy.run_path(str(BASE/'cases.py'))['cases']()
    groups = examples(prior['get/title/inherit'])
    scenarios = {}
    for mode in ('get','key','ok'):
        for family,record in groups.items():
            rules = ['parent','follow','reference','page','bad-id']
            if family in ('denied','sealed'):
                rules.extend(['decision','alias','target','active','hidden-active','pending'])
            elif family=='catalog':
                rules.append('directory')
            elif family=='receipt':
                rules.append('arguments')
            if family=='sealed':
                rules.extend(['live-parent','live-reference','missing-review','changed-review','changed-call'])
            if family=='denied':
                rules.extend(['legacy','legacy-unsealed','legacy-duplicate','legacy-definition','denied-calling'])
            if family=='sealed':
                rules.extend(['calling','prefix','changed-name','changed-fragment','one-error','one-output',
                              'http-old','http-original','http-page','legacy-page-duplicate'])
            for rule in rules:
                if (not extended and (mode=='ok' or rule not in ('parent','follow','reference'))
                        or mode=='ok' and rule not in ('parent','follow','reference','page','live-parent','live-reference','legacy','one-error','one-output','http-old','http-original','calling','prefix')):
                    continue
                s = deepcopy(prior[mode+'/title/inherit'])
                items = deepcopy(record)
                saved = public(items)
                data = [deepcopy(t) for page in s['pages'] for t in page['data']]
                live = rule in ('live-parent','live-reference','missing-review','changed-review','changed-call')
                if not live and family in ('sealed','denied') and rule not in ('pending','parent'):
                    # A decision ends an outstanding synchronous batch. Test
                    # the legal history on an approval-only continuation.
                    source = s['source']
                    source['resource']['output'] = [t for t in source['resource']['output'] if t['type']!='function_call']
                    s['before']['items'] = [t for t in s['before']['items'] if t['type']!='function_call']
                    data = [t for t in data if t['type'] not in ('function_call','function_call_output')]
                    source['results'] = {}
                    s['proof'] = dict(call_ids=[])
                    s['body']['input'] = [t for t in s['body']['input'] if t['type']=='mcp_approval_response']
                index = len(s['before']['items'])
                start = 0
                template = s['fv']['definition']['request']
                if live:
                    proposal,decision,terminal,_ = items
                    assert proposal['id']==decision['approval_request_id']==terminal['approval_request_id']
                    s['source']['resource']['output'].insert(0,deepcopy(terminal))
                    s['before']['items'].insert(2,deepcopy(terminal))
                    data.insert(2,deepcopy(terminal))
                    if rule=='changed-call':
                        s['source']['resource']['output'][0]['name']='other'
                    items=items[:2]
                    saved=public(items)
                    if rule!='missing-review':
                        s['parentReview']=[deepcopy(proposal)]
                        if rule=='changed-review':
                            s['parentReview'][0]['arguments']='{}'
                    if rule=='live-reference':
                        s['source']['history'] = dict(referenced_items=deepcopy(saved))
                        items=[dict(type='item_reference',id=t['id']) for t in saved]
                if rule=='parent' or live:
                    template = s['pv']['definition']['request']
                    if isinstance(template['input'],str):
                        template['input'] = [dict(role='user',content=template['input'])]
                    start = index = 1
                    s['before']['items'][index:index] = deepcopy(saved)
                if rule in ('calling','prefix','changed-name','changed-fragment','denied-calling'):
                    fragment = dict(items[2],status='calling')
                    fragment.pop('output',None)
                    fragment.pop('error',None)
                    if rule in ('prefix','changed-fragment'):
                        fragment.update(status='incomplete',arguments=fragment['arguments'][:3])
                    if rule=='changed-fragment':
                        fragment['arguments']='[]'
                    if rule=='changed-name':
                        fragment['name']='other'
                    items[2]=fragment
                    saved=public(items)
                if rule in ('one-error','one-output'):
                    content=[dict(type='text',text='source unavailable')]
                    error=dict(type='mcp_tool_execution_error',content=content)
                    item=dict(items[2],status='failed',error=error,
                              output=json.dumps(dict(isError=True,content=content),separators=(',',':')))
                    del item['error' if rule=='one-output' else 'output']
                    items[2]=item
                    saved=public(items)
                if rule in ('legacy-unsealed','legacy-definition','legacy-duplicate'):
                    # Serialized error strings do not pass new template registration.
                    items[2]['error']=json.dumps(items[2]['error'],separators=(',',':'))
                    if rule=='legacy-duplicate':
                        items[2]['error']='{"type":"http_error",'+items[2]['error'][1:]
                if rule=='legacy':
                    saved[2]['error']=json.dumps(items[2]['error'],separators=(',',':'))
                if rule in ('http-old','http-original','http-page','legacy-page-duplicate'):
                    error=dict(type='http_error',code=503,message='offline')
                    items[2]=dict(items[2],status='failed',error=error,output=None)
                    saved=public(items)
                    encoded=json.dumps(error,separators=(',',':'))
                    if rule=='http-original':
                        s['promptItems']=[dict(saved[2],error=encoded)]
                        items[2]=dict(type='item_reference',id=saved[2]['id'])
                    else:
                        saved[2]['error']=encoded.replace('503','502') if rule=='http-page' else encoded
                        if rule=='legacy-page-duplicate':
                            saved[2]['error']='{"code":503,'+encoded[1:]
                if rule in ('active','hidden-active','legacy-unsealed'):
                    items.pop()
                    saved.pop()
                if rule in ('reference','hidden-active','changed-fragment'):
                    s['promptItems'] = deepcopy(saved)
                    items = [dict(type='item_reference',id=t['id']) for t in saved]
                if rule=='bad-id':
                    items[0]['id'] = 'foreign/id'
                if rule=='page':
                    if family=='catalog':
                        saved[0]['tools'][0]['name'] = 'different'
                    elif family=='receipt':
                        saved[0]['output'] = 'changed'
                    elif family=='proposal':
                        saved[0]['arguments'] = '{}'
                    else:
                        saved[1]['approve'] = not saved[1]['approve']
                if rule=='decision':
                    items[1]['approve'] = not items[1]['approve']
                if rule=='alias':
                    items[1]['request_id'] = 'foreign'
                if rule=='target':
                    items[2]['name'] = 'different'
                if rule=='directory':
                    items[0]['tools'].append(deepcopy(items[0]['tools'][0]))
                if rule=='arguments':
                    items[0]['arguments'] = '[]'
                template['input'][start:start] = items
                data[index:index] = saved
                step = s['limit']
                s['failure_at'] = 2+(index+(2 if rule in ('http-page','legacy-page-duplicate') else int(family in ('sealed','denied'))))//step
                s['pages'] = []
                for i in range(0,len(data),step):
                    block = data[i:i+step]
                    s['pages'].append(dict(object='list',data=block,first_id=block[0]['id'],
                                           last_id=block[-1]['id'],has_more=i+step<len(data)))
                s['budget'] = len(s['pages'])
                s['calls'] = 1+s['budget']
                s['outcome'] = 'ok' if rule in ('parent','follow','reference','legacy','live-parent','live-reference','one-error','one-output','http-old','http-original','calling','prefix') else 'invalid'
                scenarios[mode+'/'+family+'/'+rule] = s
    return scenarios
