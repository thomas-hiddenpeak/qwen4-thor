"""Project-title retrieval with registered file search, a client function and a reviewed approval."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


SUCCESS = {'success', 'hidden', 'threshold', 'empty', 'choice', 'override', 'followup', 'nullable', 'implicit', 'allow'}


def cases(*, extended=True):
    previous = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for split in ('parent', 'additional', 'reference'):
            rules = ['success', 'result-page', 'query-page', 'approval-page', 'hidden']
            if split != 'parent':
                rules += ['declaration-page']
            if mode != 'ok':
                rules += ['threshold','empty','low-score','attribute','limit','unexpected','absent',
                          'missing','bad-store','duplicate','oversize','ranker','cutoff','hybrid','defer',
                          'filter','no-review','no-store','nullable']
                if split == 'parent':
                    rules += ['echo','override','override-invalid','choice','bad-choice','followup','bad-followup','implicit','allow','bad-allow','live-duplicate','live-zero','live-choice',
                              'live-removed','live-followup','live-extra']
                if split == 'additional':
                    rules += ['stale','role','choice']
                if split == 'reference':
                    rules += ['missing-original','incomplete','choice-earlier']
            for rule in rules:
                s = deepcopy(previous[mode+'/title/history'])
                src, pv = s['source'], s['pv']['definition']['request']
                request, parent = src['request'], src['resource']
                before = s['before']['items']
                tool = dict(type='file_search',vector_store_ids=['vs_docs'],max_num_results=1,
                            ranking_options=dict(ranker='auto',score_threshold=0.75,
                                                 hybrid_search=dict(text_weight=1,embedding_weight=2)),
                            filters=dict(type='eq',key='approved',value=True))
                hit = dict(file_id='file_model',filename='MODEL.md',score=0.9,
                           text=s['record']['source']['text'],attributes={'approved':True})
                file = dict(id='fs_approved',type='file_search_call',status='completed',
                            queries=['model architecture'],results=[hit])
                if split == 'parent':
                    parent['tools'].append(deepcopy(tool))
                    pv['tools'] = deepcopy(parent['tools'])
                    del request['tools']
                    tool = pv['tools'][-1]
                else:
                    if split == 'additional':
                        old = dict(tool, vector_store_ids=[])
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
                if rule in ('choice','choice-earlier','bad-choice'):
                    pv['tool_choice'] = dict(type='file_search')
                    if rule == 'bad-choice':
                        pv['tool_choice']['name'] = 'other'
                if rule in ('allow','bad-allow'):
                    selector = dict(type='file_search')
                    pv['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[selector])
                    if rule == 'bad-allow':
                        selector['filters'] = None
                if rule == 'implicit':
                    del tool['filters']['type']
                if rule in ('override','override-invalid'):
                    request['tools'] = deepcopy(parent['tools'])
                    tool['vector_store_ids'] = ['vs_other' if rule == 'override' else 'bad']
                if rule in ('followup','bad-followup'):
                    fv = s['fv']['definition']['request']
                    fv['tools'] = deepcopy(s['reply']['tools'])+[deepcopy(tool)]
                    del s['body']['tools']
                    s['reply']['tools'] = deepcopy(fv['tools'])
                    if rule == 'bad-followup':
                        fv['tools'][1]['vector_store_ids'] = ['vs_other']
                if rule == 'echo':
                    parent['tools'][-1]['vector_store_ids'] = ['vs_other']
                if rule == 'no-review':
                    del src['review']
                if rule == 'missing':
                    del tool['vector_store_ids']
                if rule == 'bad-store':
                    tool['vector_store_ids'] = ['store']
                if rule == 'duplicate':
                    tool['vector_store_ids'] *= 2
                if rule == 'oversize':
                    tool['vector_store_ids'] = [f'vs_{i}' for i in range(17)]
                if rule == 'ranker':
                    tool['ranking_options']['ranker'] = 'none'
                if rule == 'cutoff':
                    tool['ranking_options']['score_threshold'] = 2
                if rule == 'hybrid':
                    tool['ranking_options']['hybrid_search'] = dict(text_weight=0,embedding_weight=0)
                if rule == 'defer':
                    tool['defer_loading'] = True
                if rule == 'filter':
                    tool['filters']['type'] = 'wrong'
                if rule == 'nullable':
                    tool['filters'] = None
                if rule in ('empty','no-store'):
                    tool['vector_store_ids'] = []
                    if rule == 'empty':
                        file['results'] = []
                if rule == 'low-score':
                    hit['score'] = 0.749
                if rule == 'threshold':
                    hit['score'] = 0.75
                if rule == 'attribute':
                    hit['attributes']['approved'] = 1
                if rule == 'limit':
                    file['results'].append(dict(hit,file_id='file_second',score=0.8))
                if split != 'parent':
                    before[1:3] = deepcopy(pair)
                elif rule not in ('echo','override','override-invalid'):
                    parent['tools'][-1] = deepcopy(tool)
                parent['max_tool_calls'] = request['max_tool_calls'] = 3
                request['include'] = ['file_search_call.results']
                if rule in ('hidden','unexpected'):
                    request['include'] = []
                if rule in ('hidden','absent'):
                    file['results'] = None
                if rule.startswith('live-'):
                    request['tools'] = deepcopy(parent['tools'])
                    override = request['tools'][-1]
                    if rule == 'live-duplicate':
                        override['vector_store_ids'] *= 2
                    if rule == 'live-zero':
                        override['ranking_options']['hybrid_search'] = dict(text_weight=0,embedding_weight=0)
                    if rule == 'live-choice':
                        request['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[
                            dict(type='file_search',filters=None),dict(type='function',name=parent['tools'][1]['name']),
                            dict(type='mcp',server_label='project')])
                        parent['tool_choice'] = deepcopy(request['tool_choice'])
                    if rule == 'live-removed':
                        del request['tools'][-1]
                        pv['tool_choice'] = dict(type='allowed_tools',mode='auto',tools=[
                            dict(type='file_search'),dict(type='function',name=parent['tools'][1]['name'])])
                        del request['tool_choice']
                        parent['tool_choice'] = deepcopy(pv['tool_choice'])
                    if rule == 'live-followup':
                        bad = dict(tool,vector_store_ids=['vs_docs','vs_docs'])
                        s['body']['tools'].append(bad)
                        s['reply']['tools'].append(deepcopy(bad))
                    if rule == 'live-extra':
                        request['input'] = [dict(type='additional_tools',role='developer',
                            tools=[dict(tool,vector_store_ids=['vs_docs','vs_docs'])]),request['input']]
                    parent['tools'] = deepcopy(request['tools'])
                parent['output'].insert(1, file)
                before.insert(5,dict(file,results=None))
                items = deepcopy(before)+[row for page in s['pages'] for row in page['data']][8:]
                if rule == 'result-page':
                    items[5]['results'] = [hit]
                    s['failure_at'] = 4
                if rule == 'query-page':
                    items[5]['queries'] = ['other']
                    s['failure_at'] = 4
                if rule == 'approval-page':
                    items[8]['arguments'] = '{}'
                    s['failure_at'] = 6
                if rule == 'declaration-page':
                    items[2]['tools'][0]['vector_store_ids'] = ['vs_other']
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
