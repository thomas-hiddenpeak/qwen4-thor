"""Replay the native project call and the structured release answer with changed echoes."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE.parent/'serve-response-operation-20261220'/'verify.py'))
VERSIONS = OLD['TAGS']
FIELDS = dict(user='甲', safety_identifier='𐀀' * 128, personality='friendly')
OTHER = dict(user='乙', safety_identifier='other', personality='pragmatic')


def cases():
    rows = {}
    stock = OLD['BASE']['STOCK']['cases']()
    for family, original, wire, calls in OLD['samples'](stock):
        if family == 'custom/native':
            continue
        frames = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
        assert [e['type'] for e in frames if 'response' in e] == [
            'response.created', 'response.in_progress', 'response.completed']
        assert all(FIELDS.keys().isdisjoint(e['response']) for e in frames if 'response' in e)
        assert FIELDS.keys().isdisjoint(original)

        def add(name, fields, index=-1, key=None, change=None):
            body, events = dict(original, **fields), deepcopy(frames)
            for event in events:
                if 'response' in event:
                    event['response'].update({k:v for k,v in fields.items() if v is not None})
            if key:
                row = events[index]['response']
                if change == 'missing':
                    del row[key]
                else:
                    row[key] = OTHER[key]
            final = events[-1]['response']
            routes = ('direct','key-stream') if index != -1 else (
                'direct','eof','get','resume','key-json','key-stream')
            for route in routes:
                start = 2 if route == 'resume' else 0
                suffix = events[start:-1] if route == 'eof' else events[start:]
                raw = OLD['SAMPLES']['wire'](suffix, start)
                mode = 'lookup' if route in ('direct','eof') else route
                sent = body
                if route == 'key-json':
                    sent = dict(body, stream=False)
                    sent.pop('stream_options', None)
                for beta in (False, True):
                    label = '/'.join((family, name, route, 'beta' if beta else 'ordinary'))
                    rows[label] = dict(body=sent, saved=json.dumps(final), wire=raw,
                                       rid=final['id'], after=1 if start else None, beta=beta,
                                       mode=mode, calls=calls, last=len(events)-1,
                                       valid=key is None, position=index, route=route)

        add('omitted', {})
        add('explicit-null', dict(user=None, safety_identifier=None))
        add('match', FIELDS)
        add('old', dict(user='', safety_identifier='𐀀' * 129, personality='pragmatic'))
        for key in FIELDS:
            add(key+'/unexpected', {}, key=key, change='unexpected')
            add(key+'/missing', FIELDS, key=key, change='missing')
            for stage, index in [('opening', 0), ('progress', 1), ('terminal', -1)]:
                add(key+'/'+stage, FIELDS, index, key, 'conflict')
    return rows
