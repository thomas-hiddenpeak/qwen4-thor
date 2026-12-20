"""Check older metadata on a pinned handler pair in a private Thor object store."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'serve-history-text-metadata-20261217'
PHASES = HERE.parent/'serve-history-phases-20261219'
ops = runpy.run_path(str(PHASES/'native.py'))
ROOT, session, success = (ops[k] for k in ('ROOT', 'session', 'success'))
SHOW = '?include=message.output_text.logprobs'


def snapshot(root):
    return {str(p.relative_to(root)):sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}


def inputs():
    for i, sample in enumerate(runpy.run_path(str(OLD/'cases.py'))['cases']()):
        for j, mode in enumerate(('create', 'hidden', 'shown')):
            yield sample['case'] + '/' + mode, dict(items=sample['items']), 'client:row' + str(i*3+j), mode


def capture(work, folder):
    records = {}
    with session(work/'early', folder) as call:
        for key, body, scope, mode in inputs():
            target = ROOT
            if mode != 'create':
                conv = success(call('POST', path=ROOT, body={}, scope=scope))
                target += '/' + conv['id'] + '/items' + (SHOW if mode == 'shown' else '')
            wrote = call('POST', path=target, body=body, scope=scope, key='original')
            assert wrote['status'] == 200, (key, wrote)
            records[key] = dict(target=target, reply=wrote['value'])
    before = snapshot(folder)
    with session(work/'current', folder) as call:
        for key, body, scope, mode in inputs():
            item = records[key]
            target = item['target']
            def lookup(value, token='original'):
                return call('POST', path=target, body=dict(value, q4t_replay_only=True),
                            scope=scope, key=token)
            found = lookup(body)
            assert found['status'] == 200 and found['value'] == item['reply'], (key, found)
            item.update(found=found['status'], missing=lookup(body, 'missing')['status'],
                        changed=lookup(dict(items=[]))['status'])
            assert item['missing'] == item['changed'] == 409, (key, item)
    after = snapshot(folder)
    assert before and before == after
    with session(work/'current', folder) as call:
        for key, body, scope, mode in inputs():
            if key.split('/')[0] in ('valid', 'empty'):
                continue  # Avoid introducing an extra write into this store.
            item = records[key]
            fresh = call('POST', path=item['target'], body=body, scope=scope, key='new')
            assert fresh['status'] == 400, (key, fresh)
            item.update(fresh=fresh['status'])
    assert before == snapshot(folder)
    return dict(rows=records, files=len(before), before=sha256(json.dumps(before, sort_keys=True).encode()).hexdigest(),
                after=sha256(json.dumps(after, sort_keys=True).encode()).hexdigest())


def main(work, destination):
    pins = {}
    for binary in ('early', 'current'):
        link = json.loads((work/(binary+'-link.json')).read_bytes())
        assert link['binary'] == sha256((work/binary).read_bytes()).hexdigest()
        assert link['inputs']['probe.cpp'] == sha256((PHASES/'probe.cpp').read_bytes()).hexdigest()
        pins[binary] = link
    with TemporaryDirectory(dir=work) as temp:
        data = capture(work, Path(temp)/'objects')
    data.update(links=pins)
    with destination.open('xb') as out:
        out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
    print('Native replies', len(data['rows']), 'retained files', data['files'])


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
