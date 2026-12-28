"""Vary the original image settings and echoes in two recorded project workflows."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE.parent/'serve-response-operation-20261220'/'verify.py'))
VERSIONS = OLD['TAGS']
AUTO = dict(context_compression='auto')
ON = dict(context_compression='enabled')
OFF = dict(context_compression='disabled')
DEFAULT = dict(image={})


def cases():
    rows = {}
    for family, original, wire, calls in OLD['samples'](OLD['BASE']['STOCK']['cases']()):
        if family == 'custom/native':
            continue
        frames = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
        assert [i for i, event in enumerate(frames) if 'response' in event] == [0, 1, len(frames)-1]
        assert 'image' not in original and 'prompt' not in original
        assert all('image' not in event['response'] for event in frames if 'response' in event)

        def add(name, count, fields, policy, *, position=-1, conflict=..., invalid=False):
            body, events = dict(original, **fields), deepcopy(frames)
            # Keep the function result in the second turn. Only direct user
            # images participate, regardless of how many turns were retained.
            if count:
                items = body['input']
                if isinstance(items, str):
                    items = [dict(role='user', content=items)]
                pictures = [dict(role='user', content=[dict(type='input_image', detail='auto', file_id='file_a')])]
                body['input'] = [*items, *(pictures * count)]
            if policy is not None:
                for event in events:
                    if 'response' in event:
                        event['response']['image'] = policy
            if conflict is not ...:
                frame = events[position]['response']
                if conflict == 'missing':
                    del frame['image']
                else:
                    frame['image'] = conflict
            final = events[-1]['response']
            routes = ('direct','key-stream') if position != -1 else (
                'direct','eof','get','resume','key-json','key-stream')
            for route in routes:
                start = 2 if route == 'resume' else 0
                suffix = events[start:-1] if route == 'eof' else events[start:]
                raw = OLD['SAMPLES']['wire'](suffix, start)
                sent = body
                if route == 'key-json':
                    sent = dict(body, stream=False)
                    sent.pop('stream_options', None)
                for beta in (False, True):
                    label = '/'.join((family, name, route, 'beta' if beta else 'ordinary'))
                    rows[label] = dict(body=sent, saved=json.dumps(final), wire=raw, rid=final['id'],
                                       after=1 if start else None, beta=beta, calls=calls, last=len(events)-1,
                                       mode='lookup' if route in ('direct','eof') else route,
                                       valid=conflict is ... and not invalid, position=position,
                                       invalid=invalid, route=route)

        for name, count, fields, resolved in [
                ('none', 0, {}, None), ('one', 1, {}, None), ('two', 2, {}, ON),
                ('empty', 1, DEFAULT, OFF), ('empty-two', 2, DEFAULT, ON),
                ('auto', 1, dict(image=AUTO), OFF), ('auto-two', 2, dict(image=AUTO), ON),
                ('force', 1, dict(image=ON), ON), ('disable', 2, dict(image=OFF), OFF)]:
            add(name, count, fields, resolved)
            add(name+'/conflict', count, fields, resolved, conflict=OFF if resolved == ON else ON)
        for name, value in [('missing','missing'), ('null',None), ('unresolved',AUTO),
                            ('empty',{}), ('extra',dict(OFF,extra=True))]:
            add('echo/'+name, 1, DEFAULT, OFF, conflict=value)
        for name, fields in [('null',None), ('member-null',dict(context_compression=None)),
                             ('unknown',dict(axis=1))]:
            add('input/'+name, 1, dict(image=fields), OFF, invalid=True)
        for position in (0,1):
            add('progress/'+str(position), 2, dict(image=AUTO), ON, conflict=OFF, position=position)
    return rows
