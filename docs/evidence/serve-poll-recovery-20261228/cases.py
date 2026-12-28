"""Construct separate issuance and continuation inputs from retained Responses records."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = runpy.run_path(str(HERE.parent/'serve-tool-usage-20261228/cases.py'))
VERSIONS = PRIOR['VERSIONS']


def cases():
    issue, follow = {}, {}
    background = json.loads((HERE.parent/'serve-background-options-20261228/http.json').read_bytes())['captured']

    def add(name, row, before, after, routes, frames=None):
        rid = before['id']
        assert rid == after['id'] and before['status'] in ('queued', 'in_progress')
        assert before['max_output_tokens'] == after['max_output_tokens'] and after['status'] == 'completed'
        for mode in ('explicit', 'omitted', 'null'):
            body = deepcopy(row['body'])
            mutations = ['control']
            if mode != 'explicit':
                if mode == 'omitted':
                    del body['max_output_tokens']
                else:
                    body['max_output_tokens'] = None
                mutations += ['limit', 'created']
                if not frames:
                    body.pop('model', None)
                    mutations += ['model', 'missing', 'empty']
            ident = name+'/'+mode
            base = dict(rid=rid, beta=row['beta'], multi=row['multi'], body=body,
                        calls=row['calls'], answer=row['answer'], origin=ident)
            issue[ident] = dict(base, route='get' if frames else 'key',
                                saved=json.dumps(before), status=before['status'], stream=False)
            for route in routes:
                for mutation in mutations:
                    change = {'limit':dict(max_output_tokens=before['max_output_tokens']+1),
                              'created':dict(created_at=before['created_at']+1), 'model':dict(model='other'),
                              'empty':dict(max_output_tokens=None)}.get(mutation, {})
                    if frames:
                        events = deepcopy(frames)
                        for event in events:
                            if 'response' in event:
                                event['response'].update(change)
                        saved = PRIOR['BASE']['wire'](events)
                    else:
                        resource = dict(after, **change)
                        if mutation == 'missing':
                            del resource['max_output_tokens']
                        saved = json.dumps(resource)
                    follow[ident+'/'+route+'/'+mutation] = dict(
                        base, route=route, saved=saved, valid=mutation == 'control',
                        stream=bool(frames), last=frames[-1]['sequence_number'] if frames else None)

    for window in ('2h', '8h'):
        original, after = background[window+'-create'], background[window+'-final']
        for beta in (False,True):
            row = dict(body=original['body'], beta=beta, multi=False, calls=[],
                       answer=after['output'][-1]['content'][0]['text'].strip())
            add(f'{window}/{beta}', row, original['first'], after, ('get','key','cancel'))

    # Keep the original controls. Vary just the JSON rendering boundaries
    # on retained requests, queued replies and terminal echoes together.
    for name, window, beta, fields in (
        ('index-keys', '2h', False, {'metadata':{'2':'a', '10':'b', '😀':'first', '\ue000':'last'}}),
        ('tiny-number', '8h', True, {'temperature':0.00001}),
    ):
        original, after = background[window+'-create'], background[window+'-final']
        row = dict(body=dict(original['body'], **fields), beta=beta, multi=False, calls=[],
                   answer=after['output'][-1]['content'][0]['text'].strip())
        add(name, row, dict(original['first'], **fields), dict(after, **fields), ('get','key','cancel'))

    for name,row in PRIOR['inputs']():
        if row['stream'] and row['route'] == 'key' and name.split('/')[0] in ('thor','function','custom','query'):
            events = PRIOR['events'](row['wire'])
            add(name, row, events[0]['response'], events[-1]['response'], ('resume','replay','key'), events)
    assert len(issue) == 42 and len(follow) == 402
    return issue, follow
