"""Retain a result under Responses and append both references and literals."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
HISTORY = HERE.parent/'serve-history-media-pages-20261221'
VECTORS = runpy.run_path(str(HISTORY/'native.py'))


def exercise(send):
    base = '/v1/conversations'
    source_file = VECTORS['FILE']
    strict = {k: v for k, v in source_file.items() if v is not None}
    for label, part in [('null', source_file), ('strict', strict)]:
        def request(step, method, path=None, body=None, *, code=200, owner='client:fixture'):
            task = dict(op=method, scope=owner)
            if path is not None:
                task['path'] = path
            if body is not None:
                task['body'] = body
            reply = send(label+'-'+step, task)
            assert reply['status'] == code, (label, step, reply)
            return reply['value']

        src = request('first', 'POST', base, {})['id']
        call = dict(type='function_call', call_id='c', name='read', arguments='{}')
        result = VECTORS['result'](part)
        entries = request('source', 'page', body=dict(
            model='cpu', conversation=src, input=[call, result]))['data']
        assert entries[-1]['output'] == result['output']
        path = base+'/'+src+'/items'
        saved = request('list', 'GET', path+'?order=asc')['data']
        assert saved[:2] == entries
        single = path+'/'+entries[1]['id']
        assert request('item', 'GET', single) == entries[1]
        request('other', 'GET', single, owner='client:other', code=404)
        refs = [dict(type='item_reference', id=r['id']) for r in entries]
        assert request('resolve', 'resolve', body=refs)['data'] == entries
        request('foreign', 'resolve', body=refs, owner='client:other', code=404)
        for mode, items in [('explicit', refs), ('implicit', [dict(id=e['id']) for e in entries]),
                            ('literal', [call, result])]:
            dest = request(mode+'-conv', 'POST', base, {})['id']
            path = base+'/'+dest+'/items'
            page = request(mode, 'POST', path, dict(items=items), code=400 if label=='null' else 200)
            observed = request(mode+'-list', 'GET', path+'?order=asc')
            if label == 'null':
                param = 'items[1]' + ('.output[0].file_url' if mode == 'literal' else '')
                assert page['param'] == param and observed['data'] == []
            else:
                rows = page['data']
                assert len(rows) == 2 and rows == observed['data']
                assert rows[-1]['output'] == result['output']
                if mode != 'literal':
                    assert rows == entries


def collect(binary, work):
    link = json.loads((HISTORY/'native-link.json').read_bytes())
    assert sha256(binary.read_bytes()).hexdigest() == link['binary']
    steps = {}
    with tempfile.TemporaryDirectory(dir=work) as root, subprocess.Popen(
            [binary, Path(root)/'store'], text=True, stdin=-1, stdout=-1) as child:
        def send(key, task):
            print(json.dumps(task), file=child.stdin, flush=True)
            reply = json.loads(child.stdout.readline())
            steps[key] = dict(task=task, reply=reply)
            return reply
        exercise(send)
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    return steps


if __name__ == '__main__':
    data = collect(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    with Path(sys.argv[3]).open('x') as sink:
        json.dump(data, sink, indent=2)
        sink.write('\n')
    print(len(data), 'native operations')
