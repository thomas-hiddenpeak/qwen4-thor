"""Omitting stored image parts must not detach their owner-scoped identity."""
from copy import deepcopy
import base64
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from capture import session, success, ROOT, INCLUDE, ROLES


def scenario(build, objects):
    url = 'data:image/png;base64,' + base64.b64encode((build/'solid-blue.png').read_bytes()).decode()
    image = dict(type='input_image', detail='auto', image_url=url)
    text = dict(type='input_text', text='test')
    with session(build / 'after', objects) as call:
        rows = [dict(role=r, content=[text, image]) for r in ROLES]
        rows[2]['phase'] = 'commentary'
        origin = success(call('POST', path=ROOT, body=dict(items=rows)))['id']
        target = success(call('POST', path=ROOT, body={}))['id']
        orig = f'{ROOT}/{origin}/items?order=asc&{INCLUDE}'
        empty = f'{ROOT}/{target}/items'
        items = success(call('GET', path=orig))['data']
        assert [row['role'] for row in items] == ROLES
        case = dict(source=items, rows={})
        for row in items:
            drop = deepcopy(row)
            drop['content'].pop()
            changed = dict(drop, content=[dict(text, text='edited')])
            other = dict(id=row['id'], type='reasoning', summary=[])
            fresh = dict(drop, id=row['id'] + '_new')
            for variant, item in [('drop', drop), ('edited', changed), ('retype', other),
                                  ('new', fresh), ('full', row)]:
                replies = [call(op, body=dict(input=[item], model='cpu')) for op in ('prepare', 'count')]
                if variant in ['drop', 'edited', 'retype']:
                    replies.append(call('POST', path=empty, body=dict(items=[item])))
                case['rows'][row['role'] + '-' + variant] = dict(item=item, replies=replies)
        case['target'] = success(call('GET', path=empty))['data']
        case['original'] = success(call('GET', path=orig))['data']
        return case


def positions(build, objects):
    url = 'data:image/png;base64,' + base64.b64encode((build/'solid-green.png').read_bytes()).decode()
    image = dict(type='input_image', detail='low', image_url=url)
    text = dict(role='user', content='test')
    with session(build / 'after', objects) as call:
        def conv(rows):
            return success(call('POST', path=ROOT, body=dict(items=rows)))['id']

        def rows(cid):
            return success(call('GET', path=f'{ROOT}/{cid}/items?order=asc&{INCLUDE}'))['data']

        prior = conv([text])
        replies = []
        for n in (8, 9):
            msg = dict(role='assistant', phase='commentary', content=[image]*n)
            saved = conv([msg])
            entry, = rows(saved)
            ref = dict(id=entry['id'], type='item_reference')
            tagged = dict(msg, content=[image]*(n-1))
            flow = [tagged, dict(type='function_call', call_id='a', name='look', arguments='{}'),
                    dict(type='function_call_output', call_id='a', output=[image])]
            for label, cid, body in [
                    ('own', prior, [msg, text]), ('full', prior, [entry, text]),
                    ('inherited', saved, [text]), ('ref', None, [ref, text]),
                    ('ref_history', prior, [ref, text]), ('tool', None, flow),
                    ('tool_history', prior, flow)]:
                for guide in (False, True):
                    request = dict(input=body, model='cpu')
                    if cid:
                        request['conversation'] = cid
                    if guide:
                        request.update(text=dict(verbosity='low'), instructions='inspect')
                    for op in ('prepare', 'count'):
                        r = call(op, body=request)
                        replies.append([label, n, guide, op, r['status'], r['code'],
                                        r['value'].get('param') if isinstance(r.get('value'), dict) else ''])
        return replies


if __name__ == '__main__':
    with TemporaryDirectory(dir=sys.argv[2]) as folder:
        build = Path(sys.argv[1]).resolve()
        objects = Path(folder).resolve() / 'objects'
        print(json.dumps(dict(history=scenario(build, objects), positions=positions(build, objects))))
