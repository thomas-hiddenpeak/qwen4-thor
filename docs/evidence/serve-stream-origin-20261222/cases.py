"""Resume stream checkpoints and recover a stored release lookup without issuing a new creation."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-program-dispatch-20261222'


def cases():
    for name,entry in runpy.run_path(str(SOURCE/'cases.py'))['cases']():
        parent,state,variant = name.split('/')
        if (state,variant)!=('original','resolved'):
            continue
        for rule in ('clean','cut','change','alias','alias-cut','bad-observed','other-observed','observed'):
            for method in ('replay',) if rule.endswith('observed') else ('lookup','known','resume','replay'):
                for route in ('ordinary','beta'):
                    row = deepcopy(entry)
                    body,history,events = row['request'],row['history'],row['events']
                    dispatch = history['program_dispatches'][0]['response_id']
                    if parent=='previous_response_id':
                        assert dispatch==body['previous_response_id']
                        history.pop('program_dispatches')
                    original = events[0]['response']['id']
                    assert dispatch!=original and body['stream']
                    if rule.startswith('alias'):
                        for evt in events:
                            if 'response' in evt:
                                evt['response']['id'] = dispatch
                    if rule=='change':
                        events[1]['response']['id'] = dispatch
                    rid = events[0]['response']['id']
                    observed = deepcopy(events[-1]['response']) if rule.endswith('observed') else None
                    if observed and rule=='bad-observed':
                        observed['previous_response_id'] = rid
                    if observed and rule=='other-observed':
                        observed[parent] = 'resp_other' if parent=='previous_response_id' else dict(id='conv_other')
                    if method=='resume':
                        events = events[1:]
                    if rule.endswith('cut'):
                        events = events[:1]
                    yield '/'.join((parent,rule,method,route)),dict(
                        request=body,id=rid,events=events,history=history,observed=observed,method=method,beta=route=='beta')
