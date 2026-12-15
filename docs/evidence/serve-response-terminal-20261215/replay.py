"""Compare reasoning events with native q4t receipts using pinned SDK transports."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
DRIVER = BASE / 'serve-responses-usage-reader-20261215/replay.py'
TRACES = {
    'tool': BASE / 'serve-responses-summary-business-20261109/business-02/tool',
    'compact': BASE / 'serve-compaction-business-20261109/automatic',
    'moderation': BASE / 'serve-moderation-business-20261110/combined',
}


def load(path):
    request = json.loads(path.with_suffix('.request.json').read_bytes())['request']
    wire = path.with_suffix('.wire').read_bytes().decode()
    events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
    assert request['stream'] is True and [e['sequence_number'] for e in events] == list(range(len(events)))
    return request, wire, events


def render(events):
    return ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in events)


def cases():
    rows = {}
    originals = {}
    for label, path in TRACES.items():
        request, wire, events = load(path)
        resource = events[-1]['response']
        originals[label] = events
        assert events[-1]['type'] == 'response.completed'
        rows[label] = dict(valid=True, mode='stream', start=None, stream=wire,
                           include=request.get('include', []), request=request,
                           id=resource['id'], raw=json.dumps(resource),
                           types=[v['type'] for v in resource['output']], answer=None)
    reference = originals['tool']
    assert len(reference) == 127
    assert reference[4]['type'] == 'response.reasoning_text.delta'
    assert reference[73]['type'] == 'response.reasoning_summary_text.delta'
    assert reference[117]['item'] == reference[-1]['response']['output'][0]
    assert reference[125]['item'] == reference[-1]['response']['output'][3]

    def add(name, frames, start=None, stop=None, origin='tool'):
        row = dict(rows[origin], valid='/' not in name, start=start, stream=render(
            frames[0 if start is None else start + 1:stop]))
        if stop is not None:
            row['mode'] = 'lookup'
        rows[name] = row

    for point in (5, 72, 77, 114, 124, 125):
        add('resume_' + str(point), reference, start=point)
    for point in (3, 9, 80, 118, 126):
        add('lookup_' + str(point), reference, stop=point)
    add('interval', reference, start=75, stop=83)
    for label, position, update in (
            ('body_delta', 6, dict(delta='!changed!')),
            ('body_id', 4, dict(item_id='rs_another')),
            ('body_slot', 5, dict(output_index=3)),
            ('body_part', 4, dict(content_index=1)),
            ('body_initial', 3, dict(part=dict(type='reasoning_text', text='unexpected'))),
            ('body_done', 115, dict(text='wrong')),
            ('body_end', 116, dict(part=dict(type='reasoning_text', text='wrong'))),
            ('summary_delta', 78, dict(delta='!changed!')),
            ('summary_id', 73, dict(item_id='rs_another')),
            ('summary_index', 75, dict(summary_index=1)),
            ('summary_initial', 72, dict(part=dict(type='summary_text', text='wrong'))),
            ('summary_done', 123, dict(text='wrong')),
            ('summary_end', 124, dict(part=dict(type='summary_text', text='wrong'))),
            ('wrong_family', 74, dict(type='response.reasoning_text.delta', content_index=0))):
        frames = deepcopy(reference)
        frames[position].update(update)
        add('sse/' + label, frames)
        if label in ('body_delta', 'summary_delta'):
            add('resume/' + label, frames, start=position - 2)
            add('lookup/' + label, frames, stop=position + 3)
            add('interval/' + label, frames, start=position - 2, stop=position + 3)
    for label, pos in (('body', 117), ('summary', 125)):
        frames = deepcopy(reference)
        field = 'content' if pos == 117 else 'summary'
        frames[pos]['item'][field][0]['text'] += '!'
        add('item/' + label, frames)
        add('lookup/item_' + label, frames, stop=pos + 1)
        frames = deepcopy(reference)
        frames[-1]['response']['output'][frames[pos]['output_index']][field][0]['text'] += '!'
        add('terminal/' + label, frames)
    for label, pos in (('body_open', 2), ('body_close', 117), ('summary_part', 72),
                       ('summary_done', 123), ('summary_close', 125), ('summary_all', None)):
        frames = deepcopy(reference)
        if pos is None:
            frames = [e for e in frames if e.get('output_index') != 3]
        else:
            del frames[pos]
        for i, event in enumerate(frames):
            event['sequence_number'] = i
        add('missing/' + label, frames)
    frames = deepcopy(reference)
    frames[123], frames[124] = frames[124], frames[123]
    frames[123]['sequence_number'], frames[124]['sequence_number'] = 123, 124
    add('sse/reversed', frames)
    frames = deepcopy(originals['compact'])
    sealed = next(e['item'] for e in frames if e['type'] == 'response.output_item.done'
                  and e['item']['type'] == 'reasoning')
    assert sealed['encrypted_content']
    sealed['encrypted_content'] += '!'
    add('item/opaque', frames, origin='compact')
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    rows = cases()
    data = runpy.run_path(str(DRIVER))['capture'](json.loads(plan.read_bytes()), source, rows)
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, results in data['results'].items():
        print(sdk, 'accepted', sum(v[0] for v in results.values()), 'of', len(rows),
              'valid rejected', [k for k, v in results.items() if rows[k]['valid'] and not v[0]])
