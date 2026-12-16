"""Projection checks on three prior Thor pages and isolated offline mutations."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
E = ROOT/'docs/evidence'


def samples():
    raw = json.loads(gzip.decompress((E/'serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
    first, last = [json.loads(r['body']) for r in raw[3:5]]
    media = json.loads((E/'serve-stored-content-parts-20261126/business.json').read_bytes())['wire_history']
    yield 'first', first, True
    yield 'last', last, True
    yield 'media', media, True
    for name in ['text', 'original', 'joined', 'both', 'no-refusal', 'null-refusal', 'override']:
        page = deepcopy(first)
        row = page['data'][1]
        if name in ('text', 'both'):
            row['content_parts'][0]['text'] = 'Changed. '
        if name == 'original':
            row['original_content_parts'][0]['text'] = 'Changed. '
        if name in ('joined', 'both'):
            row['content'] = 'Changed. Read access granted.'
        if name == 'no-refusal':
            del row['refusal']
        if name == 'null-refusal':
            row['refusal'] = None
        if name == 'override':
            row['refusal'] = 'Separate explanation'
        yield name, page, name == 'override'
    for name in ['missing-frame', 'extra-frame', 'raw-png', 'replace-image', 'null-parts',
                 'clip-text', 'marker-end', 'marker-start', 'swap', 'ordered']:
        page = deepcopy(media)
        row = page['data'][2]
        parts, source = row['content_parts'], row['original_content_parts']
        if name == 'missing-frame':
            parts.pop(3)
        if name == 'extra-frame':
            parts.insert(2, parts[2])
        if name == 'raw-png':
            parts[1]['image_url']['url'] = source[1]['image_url']
        if name == 'replace-image':
            parts[1]['image_url']['url'] = 'https://example.invalid/a'
        if name == 'null-parts':
            row['content_parts'] = None
        if name == 'clip-text':
            row['content'] = parts[0]['text']
        if name.startswith('marker'):
            marker = dict(mode='explicit', ttl='30m')
            source[2]['prompt_cache_breakpoint'] = marker
            parts[3 if name == 'marker-end' else 2]['prompt_cache_breakpoint'] = marker
        if name in ('ordered','swap'):
            frame = dict(url=source[2]['video_frames'][0], detail='auto')
            source[2]['video_frames'][0] = parts[2]['image_url'] = frame
            assert parts[2] != parts[3]
            if name == 'swap':
                parts[2], parts[3] = parts[3], parts[2]
        yield name, page, name in ('ordered','marker-end')
    def page(**row):
        return dict(object='list', first_id='msg_1', last_id='msg_1', has_more=False,
                    data=[dict(id='msg_1', role='user', **row)])
    text = dict(type='text', text='')
    for name, value in [('empty', ''), ('missing-empty', None)]:
        yield name, page(content=value, content_parts=[text]), name == 'empty'
    for kind, data, change in [('file',dict(file_id='file_a'),dict(file_id='file_b')),
                               ('input_audio',dict(format='wav',data='AQ=='),dict(data='Ag=='))]:
        source = [dict(text='a'),dict(type=kind,**{kind:data})]
        view = [dict(type='text',text='a'),deepcopy(source[1])]
        yield kind, page(content='a',content_parts=deepcopy(view),original_content_parts=source), True
        view[1][kind].update(change)
        yield kind+'-changed', page(content='a',content_parts=view,original_content_parts=source), False
