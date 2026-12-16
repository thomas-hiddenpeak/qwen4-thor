"""Original lookup cases plus controlled request/response mismatches."""
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'serve-responses-receipt-client-20261217'))
from cases import cases


def change_stream(raw, event_type, fields):
    chunks = raw.splitlines(keepends=True)
    changed = 0
    for i, line in enumerate(chunks):
        if line.startswith('data: '):
            event = json.loads(line[6:])
            if event['type'] == event_type:
                event['response'].update(fields)
                chunks[i] = 'data: ' + json.dumps(event) + '\r\n'
                changed += 1
    assert changed == 1
    return ''.join(chunks)


def binding(old=False):
    test = cases()
    original = {r['name']: r for r in test['rows']}
    assert len(original) == 14
    if old:
        test['rows'] = []  # unchanged control observations retained in the prior receipt

    def add(name, source, *, request=None, response=None, event=None, valid=False, swap=False):
        row = deepcopy(original[source])
        row['name'] = name
        row['request'].update(request or {})
        if swap:
            raw = original['sse']['raw']
            line = [line for line in raw.splitlines() if line.startswith('data: ')][-1]
            resource = json.loads(line[6:])['response']
            assert resource['background'] is False and row['request']['background'] is True
            assert resource['id'] == test['ids']['sse'] != test['ids']['background']
            row.update(raw=json.dumps(resource), accepted_id=resource['id'])
        elif event:
            row['raw'] = change_stream(row['raw'], event, response)
        elif response:
            row['raw'] = json.dumps(dict(json.loads(row['raw']), **response))
        if not valid and not old:
            row['outcome'] = 'invalid'
        test['rows'].append(row)

    tags = {'job': '查询-42', 'run': '021'}
    add('ordered-tags', 'completed', request=dict(metadata=tags),
        response=dict(metadata=dict(reversed(list(tags.items())))), valid=True)
    add('queued-tags', 'queued', request=dict(metadata=tags), response=dict(metadata=tags), valid=True)
    add('null-defaults', 'sse', request=dict(metadata=None, background=None), valid=True)
    add('fractional-sampling', 'completed', request=dict(temperature=0.35, top_p=0.99),
        response=dict(temperature=0.35, top_p=0.99), valid=True)
    add('foreign-resource', 'completed', swap=True)
    add('mode', 'working', response=dict(background=False))
    add('missing-mode', 'completed', response=dict(background=None))
    add('tags', 'completed', request=dict(metadata=tags), response=dict(metadata=dict(tags, run='022')))
    add('extra-tags', 'working', response=dict(metadata=tags))
    add('missing-tags', 'queued', request=dict(metadata=tags))
    add('no-metadata', 'completed', response=dict(metadata=None))
    add('budget', 'completed', response=dict(max_output_tokens=64))
    add('working-budget', 'working', response=dict(max_output_tokens=64))
    add('temperature', 'queued', response=dict(temperature=0.1))
    add('probability', 'completed', request=dict(top_p=0.9))
    add('instruction', 'completed', request=dict(instructions='Use only supplied material'))
    add('start-mode', 'sse', event='response.created', response=dict(background=True))
    add('progress-tags', 'sse', event='response.in_progress', response=dict(metadata=tags))
    add('final-tags', 'sse', event='response.completed', response=dict(metadata=tags))
    add('final-budget', 'sse', event='response.completed', response=dict(max_output_tokens=64))
    add('final-temperature', 'sse', event='response.completed', response=dict(temperature=1))
    return test
