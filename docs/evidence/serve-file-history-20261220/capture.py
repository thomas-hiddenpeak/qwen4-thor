"""Two linked host probes share a new private object store, never the installed state."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'docs/evidence/serve-history-phases-20261219'))
from native import ROOT as API, session, success

NOTE = b'Project restart verification. The approval number is 794.\n'
ROLES = ['system', 'developer', 'assistant', 'user']


def capture(b, work, image):
    encode = lambda blob: base64.b64encode(blob).decode()
    def upload(name, data):
        return success(call('upload', body=dict(name=name, data=encode(data))))['id']

    def pair(items, **kwargs):
        return [call(op, body=dict(model='cpu', input=items), **kwargs) for op in ['prepare', 'count']]

    def page():
        path = f'{API}/{cid}/items?order=asc&limit=2'
        first = success(call('GET', path=path))
        return [first, success(call('GET', path=path+'&after='+first['last_id']))]

    def message(role, part):
        item = dict(role=role, content=[dict(type='input_text', text='Record'), part])
        if role == 'assistant':
            item['phase'] = 'commentary'
        return item

    def create(items):
        return success(call('POST', path=API, body=dict(items=items)))['id']

    with session(b/'before', work) as call:
        txt = upload('note.txt', NOTE)
        pdf = upload('brief.pdf', (ROOT/'tests/fixtures/file_nested/page.pdf').read_bytes())
        png = upload('color.png', image.read_bytes())
        parts = dict(inline=dict(type='input_file', filename='note.txt', file_data=encode(NOTE)),
                     upload=dict(type='input_file', file_id=txt),
                     pdf=dict(type='input_file', file_id=pdf),
                     image=dict(type='input_image', file_id=png, detail='low'))
        original = {}
        for name, part in parts.items():
            raw = [message(role, part) for role in ROLES]
            cid = create(raw)
            pages = page()
            rows = [r for p in pages for r in p['data']]
            refs = [dict(type='item_reference', id=r['id']) for r in rows]
            original[name] = dict(cid=cid, pages=pages, items=rows, raw=raw, refs=refs)

    def observe(kind):
        for name, x in original.items():
            items = x['items']
            out = dict(compact=call('compact', body=items),
                       raw=pair([x['raw'][2]]), ref=pair([x['refs'][2]]),
                       public=[pair([item]) for item in items])
            target = create([])
            url = API + '/' + target + '/items'
            out['create'] = call('POST', path=API, body=dict(items=items))
            out['append'] = call('POST', path=url, body=dict(items=items), key=name+'-append-'+kind)
            out['read'] = call('GET', path=url+'?order=asc')
            out['continued'] = [call(op, body=dict(model='cpu', input='continue', conversation=x['cid']))
                                for op in ['prepare', 'count']]
            if kind == 'after':
                out['foreign'] = pair([x['refs'][2]], scope='client:other')
                if name != 'inline':
                    out['foreign_data'] = pair([items[2]], scope='client:other')
                row = deepcopy(items[2])
                part = row['content'][1]
                changed = dict(part, file_data='QUJD') if name == 'inline' else dict(part, file_id='file_forged')
                out['controls'] = {}
                for label, replacement in [('drop', []), ('change', [changed]),
                                           ('mixed', [part, dict(type='refusal', refusal='no')]),
                                           ('output', [part, dict(type='output_text', text='no', annotations=[])]),
                                           ('missing', [dict(type=part['type'])])]:
                    bad = dict(row, content=[row['content'][0], *replacement])
                    dest = API + '/' + create([]) + '/items'
                    out['controls'][label] = dict(request=bad, checks=pair([bad]),
                        append=call('POST', path=dest, body=dict(items=[bad])), read=call('GET', path=dest))
            x[kind] = out

    for kind in ['before', 'after']:
        with session(b/kind, work) as call:
            for x in original.values():
                cid = x['cid']
                assert page() == x['pages']
            observe(kind)

    with session(b/'after', work) as call:
        for name, x in original.items():
            cid = x['cid']
            assert page() == x['pages']
            if name == 'inline':
                continue
            fid = parts[name]['file_id']
            x['erase'] = call('erase', body=dict(id=fid))
            x['deleted'] = [pair([x[k][2]]) for k in ['raw', 'items', 'refs']]
            x['after_delete_page'] = page()
    return original


if __name__ == '__main__':
    b, w, image = map(Path, sys.argv[1:4])
    with TemporaryDirectory(dir=w) as work:
        print(json.dumps(capture(b, work, image)))
