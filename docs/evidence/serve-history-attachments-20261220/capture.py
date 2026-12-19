"""Compare the two local host probes and reopen only private test stores."""
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-history-phases-20261219'))
from native import ROOT, session, success

INCLUDE = 'include%5B%5D=message.input_image.image_url'
ROLES = ['system', 'developer', 'assistant', 'user']


def scenario(build, work, directory):
    def png(color):
        data = (build / ('solid-' + color + '.png')).read_bytes()
        return 'data:image/png;base64,' + base64.b64encode(data).decode()

    def create(messages):
        return success(call('POST', path=ROOT, body=dict(items=messages)))['id']

    def pages(cid, include):
        path = f'{ROOT}/{cid}/items?limit=2&order=asc' + ('&' + INCLUDE if include else '')
        first = success(call('GET', path=path))
        return [first, success(call('GET', path=path + '&after=' + first['last_id']))]

    def attempt(rows, **kw):
        return [call(op, body=dict(model='cpu', input=rows), **kw) for op in ('prepare', 'count')]

    raw = []
    for index, role in enumerate(ROLES):
        part = dict(type='input_image', image_url=png(('blue', 'green')[index % 2]),
                    detail=('auto', 'low', 'high', 'original')[index])
        row = dict(role=role, content=[dict(type='input_text', text='image-' + str(index)), part])
        if role == 'assistant':
            row['phase'] = 'commentary'
        raw.append(row)
    before, after = work / 'after', build / 'after'
    observed = dict(raw=raw)
    for key, binary in [('before', before), ('after', after)]:
        link = json.loads((binary.parent / 'after-link.json').read_bytes())
        assert hashlib.sha256(binary.read_bytes()).hexdigest() == link['binary']
        observed[key] = dict(link=link)
    with session(before, directory) as call:
        cid = create(raw)
        full, masked = pages(cid, True), pages(cid, False)
        items = full[0]['data'] + full[1]['data']
        hidden = masked[0]['data'] + masked[1]['data']
        refs = [dict(type='item_reference', id=r['id']) for r in items]
        observed.update(visible=full, masked=masked, refs=refs)
        variants = dict(raw=raw, visible=items, masked=hidden, refs=refs)
        observed['before']['result'] = {k: [attempt([row]) for row in rows] for k, rows in variants.items()}
    with session(after, directory) as call:
        assert pages(cid, True) == full and pages(cid, False) == masked
        result = {k: [attempt([row]) for row in rows] for k, rows in variants.items()}
        observed['after']['result'] = result
        observed['batch'] = {k: attempt(rows) for k, rows in variants.items()}
        observed['conversation'] = [call(op, body=dict(model='cpu', input='Next', conversation=cid))
                                    for op in ('prepare', 'count')]
        other = create([])
        path = ROOT + '/' + other + '/items'

        def append(rows, key, **kw):
            return call('POST', path=path, key=key, body=dict(items=rows, **kw))

        controls = {}
        for key in ('changed', 'changed_text', 'changed_role', 'mixed', 'duplicate', 'masked', 'extra'):
            batch = deepcopy(items)
            image = batch[2]['content'][1]
            if key == 'changed':
                image['image_url'] = png('green')
            if key == 'changed_text':
                batch[2]['content'][0]['text'] = 'other'
            if key == 'changed_role':
                batch[0]['role'] = 'developer'
            if key == 'mixed':
                batch[2]['content'].append(dict(type='refusal', refusal='no'))
            if key == 'duplicate':
                batch[3] = refs[2]
            if key == 'masked':
                batch[2] = hidden[2]
            if key == 'extra':
                image['file_id'] = 'file_2'
            controls[key] = dict(inputs=batch, prepare=attempt(batch), append=append(batch, key),
                                 lookup=append(batch, key, q4t_replay_only=True))
            controls[key]['remaining'] = success(call('GET', path=path))['data']
            assert not controls[key]['remaining'], key
        observed['controls'] = controls
        observed['foreign'] = attempt(refs, scope='client:other')
        observed['foreign_page'] = call('GET', path=ROOT + '/' + cid + '/items', scope='client:other')
        observed['foreign_create'] = call('POST', path=ROOT, body=dict(items=refs), scope='client:other')
        observed['saved'] = append(items, 'valid')
        observed['by_reference'] = create(refs)
        observed['compaction'] = call('compact', body=items)
    with session(after, directory) as call:
        observed['lookup'] = append(items, 'valid', q4t_replay_only=True)
        for key, copy in [('reopened', other), ('referenced', observed['by_reference']), ('original', cid)]:
            observed[key] = [pages(copy, True), pages(copy, False)]
    return observed


if __name__ == '__main__':
    build, work = (Path(arg).resolve() for arg in sys.argv[1:])
    with TemporaryDirectory(dir=work) as tmp:
        capture = scenario(build, work, Path(tmp) / 'objects')
    print(json.dumps(capture, separators=(',', ':')))
