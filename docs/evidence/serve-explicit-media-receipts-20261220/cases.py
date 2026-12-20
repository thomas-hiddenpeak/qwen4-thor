"""Pair original append inputs with their projected replies and controlled errors."""
import ast
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MEDIA = HERE.parent/'serve-response-media-sources-20261218'
TARGET = '/v1/conversations/conv_media/items'
IMAGE = '?include%5B%5D=message.input_image.image_url'


def read(name):
    path = MEDIA/name
    raw = path.read_bytes()
    proof = json.loads((MEDIA/'change-validation.json').read_bytes())
    assert sha256(raw).hexdigest() == proof['artifacts'][str(path.relative_to(HERE.parents[2]))]
    return json.loads(gzip.decompress(raw))


def native():
    evidence = read('differential.json.gz')
    # Read the original fixture literals without executing the archived probe.
    loop, = [n for n in ast.parse(evidence['explore.py']).body
             if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple)]
    parts = [dict(type=kind, **entry) for kind, items in ast.literal_eval(loop.iter) for entry in items]
    rows = evidence['results-after.log'].splitlines()[1:]
    assert len(parts) == len(rows) == 18
    for i, (part, line) in enumerate(zip(parts, rows, strict=True), 1):
        verdict, status, _ = line.split('\t')
        valid = i in (5, 9, 14, 16)
        assert verdict[:5] == ('11111' if valid else '00000')
        assert status == ('ok' if valid else 'invalid_request')
        yield i, part, valid


def fixtures():
    source = json.loads((gzip.decompress((HERE/'references.json.gz').read_bytes())))
    rows = source['rows']
    assert len(rows) == 53
    for row in rows:
        row['name'] = 'reference/'+row['name']
    wire = {k:json.loads(v) for k, v in read('wire.json.gz').items()}

    def add(name, body, page, ok, include=False):
        rows.append(dict(name=name, body=body, target=TARGET+(IMAGE if include else ''),
                         reply=page, key='check-media', expected=ok))

    def explicit(name, items, ok, include=False):
        data = []
        for i, source_item in enumerate(items):
            row = deepcopy(source_item)
            row.setdefault('type', 'message')
            row.setdefault('id', 'item_'+str(i))
            if row['type'] != 'custom_tool_call_output':
                row['status'] = 'completed'
            if row['type'] == 'message':
                if isinstance(row['content'], str):
                    row['content'] = [dict(type='input_text', text=row['content'])]
                if not include:
                    for part in row['content']:
                        if part['type'] == 'input_image' and 'image_url' in part:
                            part['image_url'] = None
            data.append(row)
        page = dict(object='list', data=data, has_more=False, first_id=data[0]['id'], last_id=data[-1]['id'])
        add(name, dict(items=items), page, ok, include)

    for k in ('append-image', 'append-file'):
        add('original/'+k, wire[k+'.request'], wire[k+'.wire'], True)
    visible = wire['include.wire']
    assert wire['masked.wire'] == wire['append-image.wire']['data'][0]
    add('original/include', wire['append-image.request'],
        dict(wire['append-image.wire'], data=[visible]), True, True)
    # Native rejects these batches, so only the submitted body is real. A
    # synthetic matching list must never turn the rejected operation into success.
    for k in ('no-image', 'bad-image', 'two-sources', 'credentials', 'bad-file', 'bad-id'):
        assert wire[k+'.wire']['error']['code'] == 'invalid_request'
        for include in (False, True):
            explicit(f'rejected/{k}/{int(include)}', wire[k+'.request']['items'], False, include)
    for n, part, ok in native():
        for include in (False, True):
            explicit(f'native/{n}/{int(include)}', [dict(role='user', content=[part])], ok, include)

    image = visible['content'][0]
    file = wire['append-file.wire']['data'][0]['content'][0]
    for label, part, ok in (
            ('image', image, True), ('file', file, True),
            ('empty-file', dict(type='input_file', file_data=''), True),
            ('empty-image', dict(image, image_url=''), False),
            ('missing', dict(type='input_file'), False),
            ('two', dict(file, file_id='file_x'), False),
            ('two-images', dict(image, file_id='file_x'), False),
            ('null', dict(image, image_url=None), False),
            ('image-id', dict(image, image_url=None, file_id='file_x'), True),
            ('file-bits', dict(file, file_data='AB=='), False),
            ('image-bits', dict(image, image_url='data:image/png;base64,AB=='), False),
            ('bad-header', dict(image, image_url='data:text/plain;base64,AA=='), False),
            ('valid-ttl', dict(file, prompt_cache_breakpoint=dict(mode='explicit', ttl='30m')), True),
            ('bad-ttl', dict(file, prompt_cache_breakpoint=dict(mode='explicit', ttl='never')), False)):
        for include in (False, True):
            explicit(f'mixed/{label}/{int(include)}',
                     [dict(type='message', role='user', content=[dict(type='input_text', text='release'), part])],
                     ok, include)
        for kind in ('function_call_output', 'custom_tool_call_output'):
            explicit(kind+'/'+label, [dict(type=kind, call_id='call_a', output=[part])], ok)
    for kind in ('function_call_output', 'custom_tool_call_output'):
        explicit(kind+'/opaque', [dict(type=kind, call_id='call_a', output='[{"type":"input_file"}]')], True)
    assert len({r['name'] for r in rows}) == len(rows)
    return source
