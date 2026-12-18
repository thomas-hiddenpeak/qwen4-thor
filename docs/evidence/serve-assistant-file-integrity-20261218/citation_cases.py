"""Replay native Assistants citations. Change both sides of a matching SSE pair."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / 'serve-assistant-search-citations-20261213/wire.json.gz'
VALID = {'original', 'legacy_end', 'two_positions', 'two_reversed', 'exported_path', 'max_id'}
GUARDS = {'different_id', 'different_delta'}


def pack(row, frames, message):
    wire = ''.join('event: ' + name + '\r\ndata: ' + json.dumps(data) + '\r\n\r\n'
                   for name, data in frames)
    return dict(row, messages=[message], sse=wire + 'event: done\r\ndata: [DONE]\r\n\r\n')


def cases():
    captured = json.loads(gzip.decompress(SOURCE.read_bytes()))['after']
    sse = captured['stream'].split('\r\n\r\n', 1)[1]
    events = [(key[7:], json.loads(value[6:])) for block in sse.split('\r\n\r\n')
              if block.startswith('event: thread.') for key, value in [block.split('\r\n')]]
    run = events[-1][1]
    original = json.loads(captured['message'])
    assert original == next(v for k, v in events if k == 'thread.message.completed')
    row = dict(operation='stream', sse=sse, run=run, messages=[original],
               request=dict(assistant_id=run['assistant_id'], stream=True),
               path='/v1/threads/' + run['thread_id'] + '/runs',
               options=dict(thread_id=run['thread_id'], assistant_id=run['assistant_id']),
               steps=[v['id'] for k, v in events if k == 'thread.run.step.created'])
    rows = {'original': row}
    text = original['content'][0]['text']
    ref, = text['annotations']
    start, end = ref['start_index'], ref['end_index']
    marker = ref['text']
    assert text['value'][start:end] == marker == '[file:' + ref['file_citation']['file_id'] + ']'

    def variant(name, refs, value=None):
        frames = deepcopy(events)
        message = next(v for k, v in frames if k == 'thread.message.completed')
        parts = [v['delta']['content'][0]['text'] for k, v in frames if k == 'thread.message.delta']
        terminal = message['content'][0]['text']
        if value is not None:
            terminal['value'] = value
            fragments = [p for p in parts if 'value' in p]
            # Keep native event order and part indices, including the annotation-only delta.
            for i, p in enumerate(fragments):
                p['value'] = value[i:i+1] if i+1 < len(fragments) else value[i:]
        assert ''.join(part.get('value', '') for part in parts) == terminal['value']
        terminal['annotations'] = refs
        delta, = [p for p in parts if 'annotations' in p]
        delta['annotations'] = [dict(deepcopy(v), index=i) for i, v in enumerate(refs)]
        if name == 'different_delta':
            delta['annotations'][0]['file_citation']['file_id'] = 'file_changed'
        rows[name] = pack(row, frames, message)

    point = dict(ref, text='', start_index=end)
    variant('legacy_end', [point])
    variant('legacy_early', [dict(point, start_index=end-1, end_index=end-1)])
    variant('legacy_wrong_id', [dict(point, file_citation=dict(file_id='file_other'))])
    variant('empty_at_zero', [dict(point, start_index=0, end_index=0)])
    variant('ordinary_words', [dict(ref, start_index=0, end_index=3, text=text['value'][:3])])
    variant('partial_marker', [dict(ref, start_index=start+1, text=marker[1:])])
    variant('duplicate', [ref, ref])
    variant('duplicate_point', [point, ref])
    variant('different_delta', [ref])
    variant('different_id', [dict(ref, file_citation=dict(file_id='file_changed'))])
    repeated = text['value'] + '📚' + marker
    second = dict(ref, start_index=len(repeated)-len(marker), end_index=len(repeated))
    variant('two_positions', [ref, second], repeated)
    variant('two_reversed', [second, ref], repeated)
    for name, key in [('max_id', 'file_' + 'x' * 123), ('too_long', 'file_' + 'x' * 124),
                      ('foreign_id', 'thread_wrong'), ('non_id', 'file_abc/x')]:
        label = '[file:' + key + ']'
        variant(name, [dict(ref, text=label, end_index=start+len(label),
                            file_citation=dict(file_id=key))], text['value'][:start] + label)
    path = 'sandbox:/mnt/data/report.txt'
    export = dict(type='file_path', file_path=dict(file_id='file_out'), text=path,
                  start_index=start, end_index=start+len(path))
    body = text['value'][:start] + path
    variant('exported_path', [export], body)
    variant('invalid_export', [dict(export, file_path=dict(file_id='other'))], body)
    variant('empty_path', [dict(export, end_index=start, text='')], body)
    variant('duplicate_path', [export, export], body)
    return rows
