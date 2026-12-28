"""Contrast original responses with isolated receipt and request mutations."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
STREAMS = runpy.run_path(str(HERE.parent/'serve-stream-options-20261228/cases.py'))
VERSIONS = STREAMS['VERSIONS']
FIELD = 'input_transformations'


def wire(events):
    return ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in events)


def receipt(key):
    return dict(id=key, type='reasoning', action='removed', reason='turn_boundary')


def cases():
    result = {}
    # The actual device requests, including the beta selector and previous ID.
    captured = json.loads((HERE.parent/'serve-input-transformations-20261228/http.json').read_bytes())
    for name, row in captured['cases'].items():
        streams = row['request']['stream']
        for route in ('get', 'key', 'resume', 'replay'):
            for label in ('actual', 'legacy', 'added_text', 'extra', 'null', 'original_field',
                          'reversed', 'substitute', 'changed_end', 'changed_progress', 'lost_end', 'delta'):
                if name == 'retain' and label not in ('actual', 'extra', 'null', 'original_field', 'delta'):
                    continue
                live = route == 'key' and streams or route in ('resume', 'replay')
                if not live and label in ('changed_end', 'changed_progress', 'lost_end', 'delta'):
                    continue
                if label == 'substitute' and name == 'follow':
                    # A client cannot infer the specific IDs of a previous turn.
                    continue
                body = deepcopy(row['request'])
                saved, events = deepcopy(row['stored']), deepcopy(row['replay'])
                if label == 'original_field':
                    body[FIELD] = [receipt('rs_unrelated')]
                resources = [e['response'] for e in events if 'response' in e]
                for value in [saved, *resources]:
                    if label == 'legacy':
                        del value[FIELD]
                    elif label == 'added_text':
                        value[FIELD][0]['text'] = 'unexpected'
                    elif label == 'extra':
                        value[FIELD] = [receipt('rs_unrelated')] * 2
                    elif label == 'null':
                        value[FIELD] = None
                    elif label == 'reversed':
                        value[FIELD].reverse()
                    elif label == 'substitute':
                        value[FIELD][1]['id'] = 'rs_unrelated'
                if label == 'delta':
                    next(e for e in events if e['type'] == 'response.output_text.delta')['delta'] = '?'
                if label in ('changed_end', 'changed_progress'):
                    resources[-1 if label == 'changed_end' else 1][FIELD].reverse()
                elif label == 'lost_end':
                    del resources[-1][FIELD]
                if name == 'follow' and label == 'reversed':
                    continue
                result['/'.join(('thor', name, label, route))] = dict(
                    body=body, route=route, valid=label in ('actual', 'legacy'), stream=live,
                    beta=row['beta'], multi=row['beta'], label=label, include=[], rid=saved['id'],
                    saved=json.dumps(saved), wire=wire(events), after=None, calls=[],
                    answer=saved['output'][0]['content'][0]['text'].strip())
    # The shipping tool workflows originally used all_turns. No change to
    # the arguments, output, sequence, request controls or SDK configuration.
    for name, row in STREAMS['cases']().items():
        if '/omitted/' not in name:
            continue
        for label in ('actual', 'all_turns', 'original_field'):
            new = dict(deepcopy(row), multi=False, answer=None, stream=row['route'] != 'get',
                       valid=label == 'actual', label=label)
            if label == 'original_field':
                new['body'][FIELD] = [receipt('rs_unrelated')]
            elif label == 'all_turns':
                saved = json.loads(new['saved'])
                saved[FIELD] = [receipt('rs_unrelated')]
                new['saved'] = json.dumps(saved)
                frames = [json.loads(s[6:]) for s in new['wire'].splitlines() if s.startswith('data: {')]
                for event in frames:
                    if 'response' in event:
                        event['response'][FIELD] = saved[FIELD]
                new['wire'] = wire(frames)
            result[name.replace('/omitted/', '/'+label+'/')] = new
    return result
