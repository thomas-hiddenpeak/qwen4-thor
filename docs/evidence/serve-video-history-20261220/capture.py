"""Compare a privately stored uploaded clip across the two native host probes."""
import base64
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'docs/evidence/serve-history-phases-20261219'))
from native import ROOT as API, session, success


def capture(build, work, image):
    def pages():
        path = f'{API}/{cid}/items?order=asc&limit=2'
        first = success(call('GET', path=path))
        return [first, success(call('GET', path=path+'&after='+first['last_id']))]

    def pair(items, *, scope='client:fixture', **settings):
        return [call(op, body=dict(model='cpu', input=items, **settings), scope=scope)
                for op in ('prepare', 'count')]

    def create(items):
        return success(call('POST', path=API, body=dict(items=items)))['id']

    def sources():
        return dict(public=[pair([row]) for row in items],
                    reference=[pair([row]) for row in refs],
                    raw=[pair([row]) for row in raw],
                    continued=pair('continue', conversation=cid))

    with session(build/'before', work) as call:
        data = (ROOT / 'tests/fixtures/file_video/h264.mp4').read_bytes()
        fid = success(call('upload', body=dict(name='clip.mp4', data=base64.b64encode(data).decode())))['id']
        file = dict(type='input_file', file_id=fid)
        raw = [dict(role=role, content=[dict(type='input_text', text='Before'), file,
                                        dict(type='input_text', text='After')])
               for role in ['system', 'developer', 'assistant', 'user']]
        raw[2]['phase'] = 'commentary'
        cid = create(raw)
        public = pages()
        items = [row for p in public for row in p['data']]
        refs = [dict(type='item_reference', id=r['id']) for r in items]
        out = dict(cid=cid, pages=public, items=items, raw=raw, refs=refs, before=sources())
    with session(build/'after', work) as call:
        assert pages() == public
        out['after'] = sources()
        out['foreign'] = pair([refs[2]], scope='client:other')
        url = 'data:image/png;base64,' + base64.b64encode(image.read_bytes()).decode()
        picture = dict(type='input_image', image_url=url, detail='low')
        overflow = dict(raw[2], content=[file]+[picture]*8)
        mixed = dict(raw[2], content=[picture]*8+[file])
        settings = dict(instructions='Read the media.', text=dict(verbosity='low'))
        other = create([overflow])
        saved = success(call('GET', path=API+'/'+other+'/items'))['data'][0]
        out['later'] = pair([overflow], **settings)
        out['last'] = pair([mixed], **settings)
        out['indirect'] = pair([dict(type='item_reference', id=saved['id'])])
        out['inherited'] = pair('continue', conversation=other)
        out['tool'] = pair([dict(type='function_call', call_id='f', name='clip', arguments='{}'),
                            dict(type='function_call_output', call_id='f', output=overflow['content'])])
        bad = dict(type='input_video_frames', video_frames=[url, url], video_timestamps=[0, 1])
        dest = API + '/' + create([]) + '/items'
        out['forged'] = []
        for row in raw:
            forged = dict(row, content=[bad])
            out['forged'].append([*pair([forged]), call('POST', path=dest, body=dict(items=[forged]))])
        out['unchanged'] = success(call('GET', path=dest))
        out['recovered'] = pair([items[2]])
        assert pages() == public
    return out


if __name__ == '__main__':
    build, directory, picture = map(Path, sys.argv[1:4])
    with TemporaryDirectory(dir=directory) as temp:
        print(json.dumps(capture(build, temp, picture)))
