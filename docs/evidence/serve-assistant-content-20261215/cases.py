"""Mutate one part of an actual native Assistants stream, preserving its owners."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HISTORY = HERE.parent / 'serve-assistant-stream-binding-20261214'
original = runpy.run_path(str(HISTORY / 'cases.py'))
events = original['events']
SDKS = original['original'].CLIENTS


def augmented(sdk):
    matrix = original['matrix'](sdk)
    changes = {}

    def variant(name, source, edit):
        row = deepcopy(matrix[source])
        frames = list(events(row['sse']))
        deltas = [f for f in frames if f['event'] == 'thread.message.delta']
        end = next(f['data'] for f in frames if f['event'] in
                   ('thread.message.completed', 'thread.message.incomplete'))
        parts = [f['data']['delta']['content'][0] for f in deltas]
        edit(parts, end, frames, deltas)
        row['sse'] = ''.join('event: ' + f['event'] + '\r\ndata: ' + json.dumps(f['data']) +
                             '\r\n\r\n' for f in frames) + 'event: done\r\ndata: [DONE]\r\n\r\n'
        assert row['sse'] != matrix[source]['sse']
        changes[name] = dict(row, reject=True)

    variant('text_fragment', 'completed', lambda p, *_: p[0]['text'].update(value='other'))
    variant('text_terminal', 'completed',
            lambda p, m, *_: m['content'][0]['text'].update(value='other'))
    variant('text_omitted', 'completed', lambda p, m, fs, ds: fs.remove(ds[0]))
    variant('returned_extra_part', 'completed',
            lambda p, m, *_: m['content'].append(deepcopy(m['content'][0])))
    variant('missing_terminal_part', 'completed', lambda p, m, *_: m['content'].clear())
    variant('cancelled_refusal', 'device_cancelled', lambda p, *_: p[-1].update(refusal='other'))
    variant('incomplete_answer', 'run_failed',
            lambda p, m, *_: m['content'][0]['text'].update(value='other'))
    variant('message_role', 'tool_submit', lambda p, m, *_: m.update(role='user'))
    variant('message_content_type', 'tool_submit',
            lambda p, m, *_: m.update(content=[dict(type='refusal', refusal='not a result')]))
    variant('missing_middle', 'tool_submit', lambda p, m, fs, ds: fs.remove(ds[1]))
    variant('repeated_fragment', 'tool_stream',
            lambda p, m, fs, ds: fs.insert(fs.index(ds[0]), deepcopy(ds[0])))
    variant('out_of_position', 'tool_stream', lambda p, *_: p[-1].update(index=1))

    def ref(parts):
        return next(p['text']['annotations'][0] for p in parts if 'annotations' in p['text'])

    def final(message):
        return message['content'][0]['text']['annotations'][0]

    variant('citation_delta_id', 'file_search',
            lambda p, *_: ref(p)['file_citation'].update(file_id='file_other'))
    variant('citation_terminal_id', 'file_search',
            lambda p, m, *_: final(m)['file_citation'].update(file_id='file_other'))
    variant('citation_changed_text', 'file_search', lambda p, *_: ref(p).update(text='different'))
    variant('citation_changed_offset', 'file_search', lambda p, *_: ref(p).update(start_index=0))
    variant('citation_missing', 'file_search',
            lambda p, m, *_: m['content'][0]['text']['annotations'].clear())
    variant('citation_omitted', 'file_search',
            lambda p, m, fs, ds: fs.remove(next(f for f in ds if
                'annotations' in f['data']['delta']['content'][0]['text'])))
    variant('citation_both_outside', 'file_search',
            lambda p, m, *_: [a.update(end_index=999999) for a in (ref(p), final(m))])
    variant('citation_both_wrong_id', 'file_search',
            lambda p, m, *_: [a['file_citation'].update(file_id='file_other')
                              for a in (ref(p), final(m))])
    return matrix, changes


def image_controls(sdk):
    """SDK shape controls only. Do not make any request for an image."""
    source = original['matrix'](sdk)['completed']
    results = {}
    for kind, field, identity in (('image_file', 'file_id', 'file_example'),
                                  ('image_url', 'url', 'https://example.invalid/image')):
        part = {'type': kind, kind: {field: identity, 'detail': 'low'}}
        frames = list(events(source['sse']))
        for frame in frames:
            if frame['event'] == 'thread.message.delta':
                frame['data']['delta']['content'] = [dict(index=0, **part)]
            if frame['event'] == 'thread.message.completed':
                frame['data']['content'] = [part]
                message = frame['data']
        wire = ''.join('event: ' + f['event'] + '\r\ndata: ' + json.dumps(f['data']) +
                       '\r\n\r\n' for f in frames) + 'event: done\r\ndata: [DONE]\r\n\r\n'
        results['control_' + kind] = dict(source, sse=wire, messages=[message])
    return results


def inputs(sdk):
    matrix, changes = augmented(sdk)
    return sha256(json.dumps(matrix | changes | image_controls(sdk), sort_keys=True).encode()).hexdigest()
