"""Project-title retrieval with registered web search, a client function and a reviewed approval."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


SUCCESS = {'success','hidden','dated','preview','preview-flag','allow','choose','override',
           'open','find','image','followup','image-text','image-open','image-hide-sources','image-hide-results','image-group'}


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('parent', 'additional', 'reference'):
            rules = ['success','hidden','source-page','query-page','approval-page']
            if split != 'parent':
                rules += ['declaration-page']
            if mode != 'ok':
                rules += ['dated','preview','open','find','blocked','foreign','too-many','absent','unexpected',
                          'domain','country','location','budget','preview-filter','preview-location','content',
                          'image','caption','image-origin','image-blocked','image-outside','ignored','no-review']
                if split != 'reference':
                    rules += ['choose','bad-choice','allow','cross']
                if split == 'parent':
                    rules += ['override','override-invalid','echo','preview-flag','flag','followup','bad-followup',
                              'live-location','live-allow','live-removed','live-override','live-followup',
                              'image-text','image-open','image-hide-sources','image-hide-results','image-group',
                              'image-no-result','image-no-match','image-limit','image-duplicate','image-hidden-limit',
                              'image-open-two','image-order','image-split']
                if split == 'additional':
                    rules += ['stale','role']
                if split == 'reference':
                    rules += ['missing-original','incomplete','premature']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src, pv = s['source'], s['pv']['definition']['request']
                request, parent = src['request'], src['resource']
                before = s['before']['items']
                tool = dict(type='web_search',external_web_access=False,search_context_size='low',
                            filters=dict(allowed_domains=['project.invalid'],blocked_domains=['deny.project.invalid']),
                            user_location=dict(country='CN',timezone='Asia/Shanghai'))
                url = 'https://docs.project.invalid/model'
                action = dict(type='search',query='model',queries=['model'],sources=[dict(type='url',url=url)])
                call = dict(id='ws_docs',type='web_search_call',status='completed',action=action)
                if split == 'parent':
                    parent['tools'].append(deepcopy(tool))
                    pv['tools'] = deepcopy(parent['tools'])
                    del request['tools']
                    tool = pv['tools'][-1]
                else:
                    if split == 'additional':
                        old = dict(tool, filters=dict(allowed_domains=['other.invalid']))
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
                if rule == 'dated':
                    tool['type'] = 'web_search_2025_08_26'
                if rule in ('preview','preview-filter','preview-location','preview-flag','flag'):
                    tool.clear()
                    tool.update(type='web_search_preview_2025_03_11',
                                user_location=dict(type='approximate',country='CN'))
                    if rule == 'preview-filter':
                        tool['filters'] = None
                    if rule == 'preview-location':
                        del tool['user_location']['type']
                    if rule in ('preview-flag','flag'):
                        tool['external_web_access'] = False if rule == 'preview-flag' else 0
                if rule in ('choose','bad-choice','premature'):
                    pv['tool_choice'] = dict(type='web_search_2025_08_26')
                    if rule == 'bad-choice':
                        pv['tool_choice']['name'] = 'other'
                if rule in ('allow','cross'):
                    choice = 'web_search_2025_08_26' if rule == 'allow' else 'web_search_preview'
                    pv['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[dict(type=choice)])
                if rule in ('override','override-invalid'):
                    request['tools'] = deepcopy(parent['tools'])
                    tool['filters']['allowed_domains'] = ['other.invalid' if rule == 'override' else 'bad/path']
                if rule in ('followup','bad-followup'):
                    fv = s['fv']['definition']['request']
                    fv['tools'] = deepcopy(s['reply']['tools'])+[deepcopy(tool)]
                    del s['body']['tools']
                    s['reply']['tools'] = deepcopy(fv['tools'])
                    if rule == 'bad-followup':
                        fv['tools'][1]['external_web_access'] = True
                if rule == 'echo':
                    parent['tools'][-1]['user_location']['country'] = 'US'
                if rule == 'no-review':
                    del src['review']
                if rule == 'domain':
                    tool['filters']['allowed_domains'] = ['https://project.invalid']
                if rule == 'country':
                    tool['user_location']['country'] = 'cn'
                if rule == 'location':
                    tool['user_location']['city'] = 'a'*257
                if rule == 'budget':
                    tool['return_token_budget'] = 'none'
                if rule == 'content':
                    tool['search_content_types'] = ['text','text']
                if rule == 'ignored':
                    tool['image_settings'] = dict(max_results=1)
                if rule in ('image','caption') or rule.startswith('image-'):
                    count = 5 if rule == 'image-hidden-limit' else 3 if rule in (
                        'image-duplicate','image-no-match','image-group','image-order','image-open-two','image-split') else 1
                    types = ['text','image'] if rule == 'image-text' else ['image']
                    tool.update(search_content_types=types,image_settings=dict(max_results=count,caption=False))
                if split != 'parent':
                    # Do not leave a second, unrelated family enabled on
                    # replacement. Merge matches the exact type.
                    if split == 'additional':
                        if tool['type'].startswith('web_search_preview'):
                            pair[0]['tools'] = [dict(type=tool['type'],search_context_size='low')]
                        elif rule == 'dated':
                            old['type'] = tool['type']
                    before[1:3] = deepcopy(pair)
                elif rule not in ('echo','override','override-invalid'):
                    parent['tools'][-1] = deepcopy(tool)
                if rule in ('live-location','live-allow','live-removed','live-override'):
                    request['tools'] = deepcopy(parent['tools'])
                    if rule == 'live-location':
                        request['tools'][-1]['user_location']['country'] = 'cn'
                        parent['tools'] = deepcopy(request['tools'])
                    if rule == 'live-override':
                        request['tools'][-1]['search_content_types'] = ['text','text']
                        parent['tools'] = deepcopy(request['tools'])
                    if rule == 'live-allow':
                        request['tool_choice'] = dict(type='allowed_tools', mode='auto',
                                                      tools=[dict(type='web_search_preview')])
                        parent['tool_choice'] = deepcopy(request['tool_choice'])
                    if rule == 'live-removed':
                        pv['tool_choice'] = dict(type='web_search')
                        request['tools'].pop()
                        parent['tools'].pop()
                if rule == 'live-followup':
                    s['body']['tools'].append(dict(tool,return_token_budget='none'))
                    s['reply']['tools'] = deepcopy(s['body']['tools'])
                parent['max_tool_calls'] = request['max_tool_calls'] = 3
                request['include'] = ['web_search_call.action.sources']
                if rule == 'blocked':
                    action['sources'][0]['url'] = 'https://cdn.deny.project.invalid/doc'
                if rule == 'foreign':
                    action['sources'][0]['url'] = 'https://notproject.invalid/doc'
                if rule == 'too-many':
                    action['sources'] = [dict(type='url',url=url+str(i)) for i in range(5)]
                if rule in ('hidden','unexpected'):
                    request['include'] = []
                if rule in ('hidden','absent'):
                    del action['sources']
                if rule in ('open','find'):
                    call['action'] = dict(type='open_page',url=url)
                    if rule == 'find':
                        call['action'].update(type='find_in_page',pattern='model')
                if rule in ('image','caption') or rule.startswith('image-'):
                    request['include'].append('web_search_call.results')
                    hit = dict(type='image_result',image_url='https://cdn.project.invalid/model.png',source_website_url=url)
                    call['results'] = [hit]
                    if rule == 'caption':
                        hit['caption'] = 'hidden'
                    if rule == 'image-origin':
                        hit['source_website_url'] = url+'/other'
                    if rule == 'image-blocked':
                        hit['image_url'] = 'https://deny.project.invalid/model.png'
                    if rule == 'image-outside':
                        hit['image_url'] = 'https://other.invalid/model.png'
                    other = url + '/other'
                    extra = dict(hit,source_website_url=other,image_url=hit['image_url']+'2')
                    if rule in ('image-text','image-no-result'):
                        call['results'] = []
                    if rule in ('image-hide-sources','image-hidden-limit'):
                        request['include'].remove('web_search_call.action.sources')
                        del action['sources']
                        if rule == 'image-hidden-limit':
                            call['results'] = [dict(hit,source_website_url=url+str(i)) for i in range(5)]
                    if rule in ('image-hide-results','image-limit'):
                        request['include'].remove('web_search_call.results')
                        del call['results']
                    if rule in ('image-no-match','image-limit','image-group','image-order','image-split'):
                        action['sources'].append(dict(type='url',url=other))
                    if rule == 'image-duplicate':
                        action['sources'].append(deepcopy(action['sources'][0]))
                    if rule in ('image-open','image-open-two'):
                        call['action'] = dict(type='open_page',url=url+'/redirect')
                        if rule == 'image-open-two':
                            call['results'].append(extra)
                    second = dict(hit,image_url=hit['image_url']+'3')
                    if rule == 'image-group':
                        call['results'] = [hit,second,extra]
                    if rule == 'image-order':
                        call['results'] = [extra,hit]
                    if rule == 'image-split':
                        call['results'] = [hit,extra,second]
                parent['output'].insert(1, call)
                stored = deepcopy(call)
                stored['action'].pop('sources',None)
                if 'results' in stored:
                    stored['results'] = None
                before.insert(5,stored)
                items = deepcopy(before)+[row for page in s['pages'] for row in page['data']][8:]
                if rule == 'source-page':
                    items[5]['action']['sources'] = deepcopy(action['sources'])
                    s['failure_at'] = 4
                if rule == 'query-page':
                    items[5]['action'].update(query='other',queries=['other'])
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    items[8]['arguments'] = '{}'
                    s['failure_at'] = 6
                if rule == 'declaration-page':
                    items[2]['tools'][0]['external_web_access'] = True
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
