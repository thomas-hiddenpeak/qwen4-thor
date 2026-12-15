"""Frozen inputs for q4t stored message recovery. All transports are in memory."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path


def samples(evidence):
    def read(name):
        return json.loads((evidence / name).read_bytes())

    records = json.loads(gzip.decompress((evidence / 'serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
    cid = records[3]['path'].split('/')[4]
    pages = [json.loads(r['body']) for r in records[3:5]]
    raw = records[1]['request']['messages']
    stored = [row for page in pages for row in page['data']]
    media = read('serve-stored-content-parts-20261126/business.json')
    media_id = media['client']['chat_id']
    visual = [media['wire_history']]
    original = [dict(role=row['role'], content=row.get('original_content_parts', row['content']))
                for row in visual[0]['data']]
    result = {}

    def add(name, source, expected=None, key=cid, count=None, stop=None):
        result[name] = dict(pages=deepcopy(source), key=key, expected=expected,
                            count=count, requests=stop if stop is not None else len(source))

    def page(rows, more):
        return dict(object='list', data=deepcopy(rows), first_id=rows[0]['id'],
                    last_id=rows[-1]['id'], has_more=more)

    def split(rows, index):
        return [page(rows[:index], True), page(rows[index:], False)]

    add('real', pages, raw, count=6)
    for pos in (1, 3, 4, 5):
        add('split-' + str(pos), split(stored, pos), raw)
    add('one-at-a-time', [page([r], i < 5) for i, r in enumerate(stored)], raw)
    add('visual', visual, original, media_id)
    add('one-page', [page(stored, False)], raw)

    def generate(messages):
        rows = []
        for i, msg in enumerate(messages):
            row = dict(content=None, name=None, content_parts=None)
            row.update(deepcopy(msg))
            row['id'] = 'chatmsg_' + hashlib.sha256(f'{cid}:{i}'.encode()).hexdigest()
            if isinstance(row['content'], list):
                parts = row['content_parts'] = row['content']
                row['content'] = ''.join(p['text'] for p in parts)
            rows.append(row)
        return [page([row], i + 1 < len(rows)) for i, row in enumerate(rows)]

    fn = dict(name='read', arguments='{')
    calls = [dict(type='function', function=fn, id='one'),
             dict(type='custom', custom=dict(name='query', input='日报'), id='two')]
    batch = [dict(role='assistant', content=None, tool_calls=calls),
             dict(role='tool', content='second', tool_call_id='two'),
             dict(role='tool', content=[dict(type='text', text='part1'), dict(type='text', text='part2')],
                  tool_call_id='one')]
    legacy = [dict(role='assistant', content=None, function_call=fn),
              dict(role='function', name='read', content=None)]
    native = [dict(role='assistant', content=None, tool_calls=[dict(name='read', arguments={})]),
              dict(role='tool', content='one'), dict(role='tool', content='two')]
    for name, messages in [('reverse-custom', batch), ('reuse-ids', batch + batch),
                           ('legacy-null', legacy), ('anonymous', native),
                           ('mixed-batches', native + batch + legacy)]:
        add(name, generate(messages), messages)
    legacy_pages = generate(legacy)
    legacy_pages[0]['data'][0]['tool_calls'] = []
    add('legacy-unused', legacy_pages, legacy)
    r = deepcopy(pages)
    r[0]['data'][1]['refusal'] = 'Separate notice.'
    msg = deepcopy(raw)
    msg[1]['refusal'] = 'Separate notice.'
    add('refusal-explicit', r, msg)
    msg = [dict(role='assistant', content='A🙂B', audio=dict(id='audio_sample'),
                annotations=[dict(type='url_citation', url_citation=dict(
                    url='https://q4t.invalid/record', title='Index', start_index=1, end_index=2))])]
    add('audio-and-citation', generate(msg), msg)
    add('wrong-completion', pages, key='another', stop=1)
    add('duplicate-page', [pages[0], *pages], stop=2)
    add('out-of-order', pages[::-1], stop=1)
    add('skipped-position', [pages[0], page(stored[3:], False)])
    add('truncated', [page(stored[:3], False)], count=6)
    add('bad-count', pages, count=2, stop=1)
    add('unfinished-call', [page(stored[:4], False)])
    add('empty', [dict(object='list', data=[], first_id=None, last_id=None, has_more=False)])
    for label, field, value in [('first', 'first_id', 'x'), ('last', 'last_id', 'x'),
                                ('more-type', 'has_more', 1), ('object', 'object', 'data')]:
        add(label, [dict(pages[0], **{field: value})])
    for name, change in [('id', dict(id='chatmsg_other')), ('body', dict(content='changed')),
                         ('role', dict(role='tool')), ('wire-type', dict(content_parts=None)),
                         ('opaque', dict(original_content_parts=None)),
                         ('annotation', dict(annotations=[dict(type='url_citation', url_citation=dict(
                             url='file:x', title='x', start_index=0, end_index=9000))])),
                         ('name', dict(name=15)), ('reason', dict(reasoning='x', reasoning_content='y')),
                         ('audio', dict(audio={'id':'audio_sample','data':'partial'}))]:
        sample = deepcopy(pages)
        sample[0]['data'][1].update(change)
        add(name, sample, stop=1)
    for name, change in [('orphan', lambda r: r.pop(0)), ('foreign', lambda r: r[1].update(tool_call_id='x')),
                          ('missing', lambda r: r.pop()), ('duplicate', lambda r: r[2].update(tool_call_id='two')),
                          ('mixed', lambda r: r[0]['tool_calls'][0].pop('id')),
                          ('same-id', lambda r: r[0]['tool_calls'][0].update(id='two')),
                          ('late', lambda r: r.insert(1, dict(role='user', content='next'))),
                          ('extra-result', lambda r: r.append(dict(role='tool', content='extra')))]:
        damaged = deepcopy(batch)
        change(damaged)
        add(name, generate(damaged))
    add('legacy-name', generate([legacy[0], dict(legacy[1], name='other')]))
    add('legacy-orphan', generate(legacy[1:]))
    add('legacy-double', generate([dict(legacy[0], tool_calls=calls), legacy[1]]))
    add('unlabelled-bad-arguments', generate([dict(native[0], tool_calls=[fn]), *native[1:]]))
    # The original two video frames differ in URL spelling, not in pixels.
    # Substitute the distinct still image for one of them in both views first.
    frames = deepcopy(visual)
    row = frames[0]['data'][2]
    row['original_content_parts'][2]['video_frames'][0] = row['original_content_parts'][1]['image_url']
    row['content_parts'][2] = deepcopy(row['content_parts'][1])
    assert row['content_parts'][2] != row['content_parts'][3]
    inputs = deepcopy(original)
    inputs[2]['content'] = deepcopy(row['original_content_parts'])
    add('distinct-frames', frames, inputs, media_id)
    row['original_content_parts'][2]['video_frames'].reverse()
    add('frame-order', frames, key=media_id)
    for name, change in [
            ('time-order', lambda r: r['original_content_parts'][2].update(video_timestamps=[1, 0])),
            ('time-count', lambda r: r['original_content_parts'][2].update(video_timestamps=[0])),
            ('frame-label', lambda r: r['original_content_parts'][2].update(type='text')),
            ('media-source', lambda r: r['content_parts'][1]['image_url'].update(url='changed'))]:
        sample = deepcopy(visual)
        change(sample[0]['data'][2])
        add(name, sample, key=media_id)
    return result
