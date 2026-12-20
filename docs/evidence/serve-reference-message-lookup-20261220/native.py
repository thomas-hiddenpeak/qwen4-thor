"""Use in-process handlers and real private object directories without a listener."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

BASE = Path.cwd()/'docs/evidence'
UPGRADE = BASE/'serve-message-append-history-20261220'
HELPERS = runpy.run_path(str(UPGRADE/'upgrade.py'))
ROOT, session, success, snapshot = (HELPERS[k] for k in ('ROOT','session','success','snapshot'))
CASES = runpy.run_path(str(HELPERS['OLD']/'cases.py'))['cases']
SHOW = HELPERS['SHOW']
TYPES = (('short', {}), ('null', {'type':None}), ('tagged', {'type':'item_reference'}))


def run(work, folder):
    source = json.loads(gzip.decompress((UPGRADE/'upgrade.json.gz').read_bytes()))
    for name in ('early', 'current'):
        assert source['links'][name]['binary'] == sha256((work/name).read_bytes()).hexdigest()
    samples = list(CASES())
    rows = []
    with session(work/'early', folder) as call:
        for i, sample in enumerate(samples):
            scope = 'client:reference'+str(i)
            creator = success(call('POST', path=ROOT, body={}, scope=scope))
            path = ROOT+'/'+creator['id']+'/items'+SHOW
            initial = success(call('POST', path=path, body=dict(items=sample['items']), scope=scope))
            item, = initial['data']
            for j, (kind, options) in enumerate(TYPES):
                target = success(call('POST', path=ROOT, body={}, scope=scope))
                query = '' if j == 1 else SHOW
                dest = ROOT+'/'+target['id']+'/items'+query
                ref = dict(items=[dict(id=item['id'], **options)])
                key = 'ref_'+str(j)
                result = call('POST', path=dest, scope=scope, key=key, body=ref)
                assert result['status'] == 200, (sample['case'], kind, result)
                rows.append(dict(name=sample['case']+'/'+kind, scope=scope, key=key, target=dest,
                                 body=ref, reply=result['value'], original=item))
    before = snapshot(folder)
    with session(work/'current', folder) as call:
        for row in rows:
            def post(body, key=row['key']):
                return call('POST', path=row['target'], scope=row['scope'], key=key,
                            body=dict(body, q4t_replay_only=True))
            found = post(row['body'])
            assert found['status'] == 200 and found['value']==row['reply'], (row['name'], found)
            row['lookup'] = found['status']
            row['changed'] = post(dict(items=[]))['status']
            row['missing'] = post(row['body'], 'unseen')['status']
            assert row['changed'] == row['missing'] == 409
    assert before and before == snapshot(folder)
    with session(work/'current', folder) as call:
        for row in rows:
            if row['name'].split('/')[0] in ('valid', 'empty'):
                continue
            fresh = call('POST', path=row['target'], scope=row['scope'], key='fresh', body=row['body'])
            row['fresh'] = [fresh['status'],(fresh['value'] or {}).get('param')]
            assert row['fresh'] == [400, 'items[0]'], (row['name'], fresh)
    assert before == snapshot(folder)
    return dict(rows=rows, files=len(before), digest=sha256(json.dumps(before,sort_keys=True).encode()).hexdigest())


if __name__=='__main__':
    work,dest=map(Path,sys.argv[1:])
    with TemporaryDirectory(dir=dest.parent) as tmp:
        captured=run(work.resolve(),Path(tmp)/'objects')
    with dest.open('xb') as out:
        out.write(gzip.compress(json.dumps(captured,separators=(',', ':')).encode(), mtime=0))
    print('Native',len(captured['rows']),'lookups, retained',captured['files'],'files')
