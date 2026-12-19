"""Isolate file header and media geometry failures on either side of planning."""
import base64
import json
import hashlib
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from capture import session, success, ROOT, INCLUDE


def thin():
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    header = struct.pack('>IIBBBBB', 201, 1, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(b'\x00' + b'\x00\xff\x00' * 201)) + chunk(b'IEND', b''))


def cases(probe, objects):
    def store(rows):
        return success(call('POST', path=ROOT, body=dict(items=rows)))['id']

    rows = []
    with session(probe, objects) as call:
        question = dict(role='user', content='what color')
        prior = store([question])
        for condition, data in [('header', b'a'), ('geometry', thin()),
                                ('valid', (probe.parent/'solid-green.png').read_bytes())]:
            image = dict(type='input_image', detail='auto',
                         image_url='data:image/png;base64,' + base64.b64encode(data).decode())
            item = dict(role='assistant', phase='commentary', content=[image])
            saved = store([item])
            page = success(call('GET', path=f'{ROOT}/{saved}/items?order=asc&{INCLUDE}'))
            ref = dict(type='item_reference', id=page['data'][0]['id'])
            tool = [dict(type='function_call', name='look', arguments='{}', call_id='a'),
                    dict(type='function_call_output', call_id='a', output=[image])]
            for name, history, contents in [('own', prior, [item, question]), ('ref', prior, [ref, question]),
                                            ('inherited', saved, [question]), ('tool', prior, tool)]:
                for truncate in ['disabled', 'auto']:
                    request = dict(model='cpu', input=contents, conversation=history,
                                   truncation=truncate, text=dict(verbosity='low'), instructions='Look')
                    for operation in ['prepare', 'count']:
                        r = call(operation, body=request)
                        rows.append([condition, name, truncate, operation, r['status'], r['code'],
                                     r['value'].get('param') if isinstance(r['value'], dict) else None])
    return dict(binary=hashlib.sha256(probe.read_bytes()).hexdigest(), results=rows)


if __name__ == '__main__':
    with TemporaryDirectory(dir=sys.argv[2]) as root:
        print(json.dumps(cases(Path(sys.argv[1]).resolve() / 'probe', Path(root).resolve()/'objects')))
