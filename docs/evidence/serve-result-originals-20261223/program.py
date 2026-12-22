"""Check child results through unmodified replay and checkpoint options."""
from copy import deepcopy
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent


def cases(*, initial=False):
    data = runpy.run_path(str(HERE.parent/'serve-followup-structured-20261222'/'cases.py'))['cases']()
    resume = runpy.run_path(str(HERE.parent/'serve-followup-resume-20261223'/'cases.py'))['make']
    rows = {}
    for mode in ('get','key','resume'):
        if mode == 'resume' and initial:
            continue
        for rule in ('child','null','no-id','owner','missing','target','page'):
            if mode == 'resume' and rule in ('owner','missing','target'):
                continue  # no checkpoint may be issued
            s = deepcopy(data[('get' if mode=='get' else 'key')+'/video/program'])
            body = s['body']['input'][-1]
            actual = s['pages'][-1]['data'][-1]
            assert body['caller']['type'] == 'program' and 'call_id' not in body
            if rule != 'no-id':
                body['id'] = actual['id']
                saved = deepcopy(actual)
                if rule == 'owner':
                    saved['caller']['caller_id'] = 'foreign'
                if rule == 'target':
                    saved['call_id'] = 'other'
                if rule == 'page':
                    if initial:
                        actual['caller']['caller_id'] = 'foreign'  # shared object also affected the body
                    else:
                        actual['caller'] = dict(actual['caller'],caller_id='foreign')
                if rule != 'missing':
                    s['proof']['stored_items'] = [saved]
                if rule == 'null':
                    body['call_id'] = None
            if mode == 'resume':
                # The common SDK harness also asserts the returned bindings.
                s['body']['prompt'] = dict(id='pmpt_b')
                s['fv'] = dict(id='pmpt_b',version='1',object='prompt.version',
                               definition=dict(variables={},request={}))
                s['storedRefs'] = deepcopy(s['proof'].get('stored_items',[]))
                blocks = s['reply'].split('\r\n\r\n')
                events = [json.loads(block.split('data: ',1)[1]) for block in blocks if block]
                for event in events:
                    if 'response' in event:
                        event['response']['prompt'] = dict(id='pmpt_b',version='1')
                s['reply'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
                s = next(resume({'video':s}))[1]
            s.update(mode=mode,outcome='ok' if rule in ('no-id','child','null') else 'invalid')
            rows[mode+'/program/'+rule] = s
    return rows
