"""Re-open a retained project tool request with a separately saved terminal."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

PRIOR = Path(__file__).resolve().parent.parent / 'serve-replay-diagnostics-20261222'


def rows():
    driver = runpy.run_path(str(PRIOR/'fixtures.py'))
    source = driver['rows']()
    result = {}
    for family in ('standard', 'beta'):
        for mode in ('lookup', 'suffix'):
            prefix = f'{family}/{mode}/'
            row = source[prefix+'success']
            events = [json.loads(s[5:]) for s in row['full'].splitlines() if s.startswith('data:')]
            saved = events[-1]['response']
            assert saved['metadata'] == {} and saved['store'] is True and saved['background'] is True
            assert 'metadata' not in row['body']

            def add(name, change=None, *, remove=None, tags=None, valid=False, remote=False):
                item = deepcopy(row)
                sequence = deepcopy(events)
                if tags is not None:
                    item['body']['metadata'] = tags
                    for event in sequence:
                        if 'response' in event:
                            event['response']['metadata'] = tags
                resource = sequence[-1]['response']
                item['saved'] = json.dumps(resource)
                item['wire'] = driver['wire'](sequence[-1:] if mode == 'suffix' else sequence[1:2])
                if remote:
                    resource.update(change)
                item['full'] = driver['wire'](sequence)
                item.update(change={} if remote else change or {}, remove=remove, valid=valid, remote=remote)
                result[prefix+name] = item

            tags = {'record': 'revision', 'stage': 'preflight'}
            add('same', valid=True)
            add('same-raw', valid=True)
            add('labels-order-raw', {'metadata': dict(reversed(list(tags.items())))}, tags=tags, valid=True)
            add('labels-sdk', tags=tags, valid=True)
            add('labels-other', {'metadata': dict(tags, record='other')}, tags=tags)
            add('labels-drop-raw', {'metadata': {}}, tags=tags)
            add('labels-array-raw', {'metadata': []})
            for key, value in [('metadata', {'job': 'other'}), ('background', False), ('store', False)]:
                add(key+'-raw', {key: value})
                add(key+'-sdk', {key: value})
                add(key+'-null-raw', {key: None})
                add(key+'-absent-raw', remove=key)
                add(key+'-remote', {key: value}, remote=True)
            for key in ('background', 'store'):
                add(key+'-int-raw', {key: 1})
    return result
