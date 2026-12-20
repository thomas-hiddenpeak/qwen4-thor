"""Exercise native tool search and additional_tools records with synthetic interruptions."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'serve-discovery-bindings-20261216/replay.py'
HISTORY = HERE.parent / 'serve-conversation-public-shapes-20261218/native.json.gz'


def fixtures():
    samples = runpy.run_path(str(SOURCE))['samples']()
    known = {row['label']: row for row in json.loads(gzip.decompress(HISTORY.read_bytes()))['corrected']}
    first, replay = known['function/item'], known['function/replay']
    assert first['status'] == replay['status'] == 200 and first['reply'] == replay['reply']
    submitted, = first['body']['items']
    stored, = replay['reply']['data']
    assert submitted['type'] == 'additional_tools' and stored['role'] == 'developer'
    assert 'strict' not in submitted['tools'][0] and stored['tools'][0]['strict'] is None
    cases = {}

    def interrupted(name):
        sample = deepcopy(samples[name])
        body, resource = sample['request'], sample['resource']
        events = [json.loads(s[6:]) for s in (sample['wire'] or '').splitlines() if s.startswith('data: ')]
        if status == 'cancelled':
            body['background'] = resource['background'] = True
            for event in events:
                if 'response' in event:
                    event['response']['background'] = True
        resource.update(status=status, completed_at=None,
                        error=dict(code='server_error', message='fixture') if status == 'failed' else None,
                        incomplete_details=dict(reason='max_output_tokens') if status == 'incomplete' else None)
        if events:
            assert len(events) == 16
            events[-1].update(type='response.' + status, response=resource)
        return body, resource, events

    def add(label, stream=None, cut=0, conflict=False, old_rejected=False):
        frames = stream[cut:] if stream else []
        mode = 'get'
        if frames:
            if frames[-1]['type'] == 'response.' + status:
                assert frames[-1]['response'] == resource and status != 'cancelled'
                mode = 'numeric' if cut else 'stream'
            else:
                mode = 'lookup'
        key = '/'.join((status, label, mode))
        assert key not in cases
        wire = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in frames)
        cases[key] = dict(body=deepcopy(body), rid=resource['id'], saved=json.dumps(resource), wire=wire,
                          after=cut-1 if cut else None, beta=mode == 'numeric', mode=mode,
                          last=frames[-1]['sequence_number'] if frames else None,
                          old='rejected' if old_rejected else status, new='rejected' if conflict else status)

    for status in ('failed', 'incomplete', 'cancelled'):
        for name in ('json', 'json-reordered', 'json-parameters', 'json-no-output', 'json-no-parameters',
                     'json-no-strict', 'json-strict', 'inferred-valid', 'json-custom-all'):
            body, resource, _ = interrupted(name)
            add(name, conflict=not samples[name]['valid'])
        for name, record in [('input', submitted), ('view', stored)]:
            body, resource, _ = interrupted('json')
            body['input'] = [record, dict(type='message', role='user', content='Find a document')]
            add('history-' + name)
        for variant in ('original', 'all', 'added', 'done', 'terminal'):
            body, resource, events = interrupted('sse-' + variant)
            bad = variant != 'original'
            for pos in (3, 5, 6):
                visible_conflict = ((variant == 'added' and pos == 5) or
                                    (variant == 'done' and pos == 6) or
                                    (variant == 'terminal' and pos >= 5))
                add(variant + '-' + str(pos), events[:pos],
                    conflict=visible_conflict or variant in ('all', 'terminal') or (variant == 'added' and pos == 6),
                    old_rejected=visible_conflict)
            if status != 'cancelled':
                add(variant, events, conflict=bad, old_rejected=variant in ('terminal', 'done'))
                add(variant, events, cut=6, conflict=variant in ('terminal', 'all'))
        for variant in ('opening', 'orphan', 'missing', 'repeated', 'active', 'changed-mode', 'client', 'skipped'):
            body, resource, events = interrupted('sse-original')
            call, result, _ = resource['output']
            resource['output'] = [call, result]
            if variant == 'opening':
                events[2]['item'].update(execution='client', call_id='other')
                add(variant, events[:3], conflict=True)
                continue
            if variant == 'orphan':
                resource['output'] = [result]
            elif variant == 'missing':
                resource['output'] = [call]
            elif variant == 'repeated':
                resource['output'].append(dict(result, id='extra'))
            elif variant == 'active':
                result['status'] = 'in_progress'
            elif variant == 'changed-mode':
                call.update(execution='client', call_id='other')
            elif variant == 'client':
                body['tools'] = [dict(type='tool_search', execution='client')]
                resource['output'] = [dict(call, execution='client', call_id='waiting')]
            else:
                resource['output'] = [dict(call, status='incomplete')]
            add(variant, conflict=variant not in ('skipped', 'client'))
        body, resource, events = interrupted('sse-original')
        opening = events[2]['item']
        resource['output'] = [dict(opening, status='in_progress' if status == 'cancelled' else 'incomplete')]
        add('unexecuted', events[:3])
        if status == 'failed':
            add('unexecuted', [*events[:3], dict(events[-1], sequence_number=3)])
            resource['output'][0]['arguments'] = {'paths': ['wrong']}
            add('unpublished', [*events[:3], dict(events[-1], sequence_number=3)], conflict=True)
        for family, payload in [('array', [7]), ('string', 'find'), ('null', None), ('boolean', True),
                                ('integer', 42), ('missing', None), ('default', []), ('wrong', [False])]:
            body, resource, _ = interrupted('json')
            search = dict(type='tool_search', execution='client')
            if family in ('array', 'wrong'):
                search['parameters'] = dict(type='array', items=dict(type='integer'))
            elif family != 'default':
                search['parameters'] = dict(type='null' if family == 'missing' else family)
            resource['tools'] = body['tools'] = [search]
            call = dict(resource['output'][0], execution='client', call_id='client', arguments=payload)
            if family == 'missing':
                del call['arguments']
            resource['output'] = [call]
            add('client-' + family, conflict=family in ('missing', 'default', 'wrong'))
        for n in (86, 256, 257):
            body, resource, _ = interrupted('json')
            resource['parallel_tool_calls'] = body['parallel_tool_calls'] = True
            resource['max_tool_calls'] = body['max_tool_calls'] = 1
            first = resource['output'][0]
            resource['output'].insert(1, dict(first, id='ts_2', status='incomplete',
                                               arguments={'paths': ['书' * n]}))
            add('skipped-' + str(n), conflict=n > 256)
    return cases
