"""Compare source versions in isolated Thor state directories, without sockets."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import samples

ROOT = '/v1/conversations'


@contextmanager
def session(binary, directory, scope='client:fixture'):
    with subprocess.Popen([binary, directory], stdin=-1, stdout=-1, text=True) as proc:
        def call(op, **args):
            print(json.dumps(dict(dict(op=op, scope=scope), **args)), file=proc.stdin, flush=True)
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError((op, args))
            return json.loads(line)

        yield call
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0


def success(result):
    assert result['status'] == 200, result
    return result['value']


def inspect(binary, directory):
    with session(binary, directory) as call:
        rows = {}
        for i, (label, items) in enumerate(samples()):
            scope = 'client:row' + str(i)
            arg = dict(scope=scope)
            request = dict(model='cpu', input=items)
            create = call('POST', path=ROOT, body=dict(items=items), **arg)
            conv = success(call('POST', path=ROOT, body={}, **arg))['id']
            path = ROOT + '/' + conv + '/items'
            append = call('POST', path=path, body=dict(items=items), **arg)
            page = success(call('GET', path=path + '?order=asc', **arg))['data']
            assert (append['status'] == 200 and page == append['value']['data']
                    or append['status'] != 200 and not page), (label, append, page)
            records = {}
            for key, response in [('create', create), ('append', append),
                                  ('prepare', call('prepare', body=request, **arg)),
                                  ('count', call('count', body=request, **arg))]:
                records[key] = ([200] if response['status'] == 200 else
                                [response['status'], response['code'], (response['value'] or {}).get('param')])
            rows[label] = dict(observed=records, page=page)
        return rows


def main(work):
    old, new = work / 'probe', work / 'after'
    result = {}
    for name, binary in (('before', old), ('after', new)):
        link = json.loads((work / (binary.name + '-link.json')).read_bytes())
        assert link['binary'] == sha256(binary.read_bytes()).hexdigest()
        assert link['inputs']['probe.cpp'] == sha256((HERE / 'probe.cpp').read_bytes()).hexdigest()
        with TemporaryDirectory(dir=work) as tmp:
            result[name] = dict(link=link, rows=inspect(binary, Path(tmp) / 'objects'))
    with TemporaryDirectory(dir=work) as tmp:
        result['upgrade'] = upgrade(old, new, Path(tmp) / 'objects')
    model = Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode()
    assert 'Thor' in model and platform.machine() == 'aarch64'
    host = dict(arch=platform.machine(), model=model)
    (work / 'host.json').write_text(json.dumps(host, indent=2) + '\n')
    print(json.dumps(result, separators=(',', ':')))


def upgrade(old, new, directory):
    prior = dict(items=[dict(role='user', phase='commentary', content='retained')])
    messages = [dict(role='developer', content='Read the version', phase=None),
                dict(role='assistant', phase='commentary', content='791'),
                dict(role='assistant', phase='final_answer', content='792'),
                dict(role='user', content='confirm', phase=None)]

    def create(request, key):
        return success(call('POST', path=ROOT, body=request, key=key))['id']

    def page(cid, query=''):
        return success(call('GET', path=ROOT+'/'+cid+'/items?order=asc'+query))

    with session(old, directory) as call:
        legacy = create(prior, 'legacy')
        valid = create(dict(items=messages), 'valid')
        original = page(legacy)
        good = page(valid)
        submitted = dict(model='cpu', input=good['data'])
        base = dict(read=call('prepare', body=submitted), count=call('count', body=submitted),
                    legacy=original, valid=good)
    with session(new, directory) as call:
        assert original == page(legacy)
        assert legacy == create(dict(prior, q4t_replay_only=True), 'legacy')
        ref = dict(type='item_reference', id=original['first_id'])
        other = create(dict(items=[]), 'other')
        path = ROOT + '/' + other + '/items'
        bad = dict(items=[ref])
        rejected = call('POST', path=path, body=bad, key='bad')
        absent = call('POST', path=path, body=dict(bad, q4t_replay_only=True), key='bad')
        assert page(other)['data'] == []
        old_page = dict(legacy=page(legacy), reference=rejected, missing=absent,
                        compact=call('compact', body=original['data']),
                        conversation=call('prepare', body=dict(model='cpu', conversation=legacy, input='go')))
        first = page(valid, '&limit=2')
        last = page(valid, '&limit=2&after='+first['last_id'])
        rows = first['data'] + last['data']
        assert first['has_more'] and not last['has_more'] and rows == good['data']
        refs = [dict(type='item_reference', id=x['id']) for x in rows]
        actual = {}
        for name, body in [('full', submitted), ('refs', dict(model='cpu', input=refs)),
                           ('conv', dict(model='cpu', conversation=valid, input='verify'))]:
            actual[name] = [call(op, body=body) for op in ('prepare', 'count')]
        mismatch = dict(items=[dict(rows[1], phase='final_answer')])
        conflict = call('POST', path=path, body=mismatch, key='conflict')
        assert page(other)['data'] == []
        compact = call('compact', body=rows)
        appended = success(call('POST', path=path, body=dict(items=rows), key='append'))
        assert page(other)['data'] == rows == appended['data']
        assert page(legacy) == original and page(valid) == good
    with session(new, directory) as call:
        again = page(other)
        assert page(legacy) == original and page(valid) == good and again['data'] == rows
    return dict(before=base, old=old_page, current=actual, pages=[first, last],
                conflict=conflict, compact=compact, appended=appended, reopened=again)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
