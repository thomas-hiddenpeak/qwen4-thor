"""Audit recorded client work offline or regenerate it with the pinned SDKs."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import fixture
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PRIOR = HERE.parent / 'serve-tool-followup-recovery-20261221'
DRIVERS = HERE.parent / 'serve-tool-wire-decimal-20261221'
DATA = HERE / 'observed.json.gz'


def receipts():
    old, new = [json.loads((d/'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in new['files'].items() if old['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('mjs','py')]
    return dict(old=old, new=new)


def collect(sdk, work, rows, *, packages=None, prior='old'):
    packages = packages or receipts()
    sample = json.dumps(rows).encode()
    def test(key):
        branch, version, legacy = key
        root = work/(branch if branch=='new' else prior)
        cmd = ([sdk[version], '-IB', DRIVERS/'read.py', root] if version.startswith('python-')
               else ['node', DRIVERS/'read.mjs', root, sdk[version]])
        if legacy:
            cmd.append('legacy')
        return json.loads(subprocess.check_output(cmd, input=sample, timeout=90))

    result = {}
    for label, pack in packages.items():
        label = label if label=='new' else prior
        for file, expected in pack['files'].items():
            assert sha256((work/label/file).read_bytes()).hexdigest() == expected
            if label == 'new':
                assert sha256((ROOT/file).read_bytes()).hexdigest() == expected
    keys = [(branch, v, False) for branch in ('old','new') for v in VERSIONS]
    keys += [('new',v,True) for v in VERSIONS if v.startswith('node-')]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (branch,v,legacy), run in zip(keys, pool.map(test, keys), strict=True):
            result.setdefault("legacy" if legacy else branch, {})[v] = run
    return result


def request(case, version):
    node = version.startswith('node-')
    action = case['action']
    path = '/v1/responses'
    args = ['beta=true'] if case['beta'] else []
    if action in ('resume', 'retrieve', 'cancel'):
        path += '/' + case['id']
        if action == 'resume':
            suffix = ['stream=true', 'starting_after=' + str(case['position'])]
            args = suffix[::-1] + args if version.startswith('python-2.') else args + (suffix if node else suffix[::-1])
        if action == 'cancel':
            path += '/cancel'
        method, key, body = 'POST' if action == 'cancel' else 'GET', None, None
    else:
        method, key = 'POST', 'original'
        body = dict(case['request'], q4t_replay_only=True)
    return [method, path + ('?' + '&'.join(args) if args else ''), key, body]


def audit(receipt, rows, packages):
    assert receipt['archives'] == {k:v['final_archive_sha256'] for k,v in packages.items()}
    assert receipt['legacy'] == {k:v for k,v in receipt['new'].items() if k.startswith('node-')}
    counts = Counter()
    for version in VERSIONS:
        before, after = (receipt[branch][version] for branch in ('old','new'))
        assert before['version'] == after['version'] == version.split('-')[1]
        node = version.startswith('node-')
        for mode in (['node'] if node else ['sync','async_']):
            assert before[mode].keys() == after[mode].keys() == {r['name'] for r in rows['rows']}
            for case in rows['rows']:
                name = case['name']
                old, new = before[mode][name], after[mode][name]
                wanted = json.dumps(request(case,version),sort_keys=True)
                assert all(json.dumps(x[1],sort_keys=True)==wanted for x in (old,new)), (version,name,new[1])
                ok = case['valid']
                assert new[0] == ('ok' if ok else 'read'), (version,name,new[0])
                counts['accepted' if ok else 'rejected'] += 1
                if (old[0] == 'ok') != ok:
                    counts['old_false_reject' if ok else 'old_false_accept'] += 1
                if case['action'] == 'resume':
                    # A damaged first event must leave the starting position
                    # untouched. Only verified progress can precede a bad end.
                    last = case['position'] if case['early'] else 1
                    assert new[2:] == ([9,True] if ok else [last,False]), (version,name,new[2:])
                    if not ok and old[3]:
                        counts['old_false_terminal'] += 1
                else:
                    assert new[2:] == [None,None]
    return counts


def verify(receipt, rows):
    assert len(rows['rows']) == 486
    counts = audit(receipt,rows,receipts())
    assert counts == dict(accepted=1200,rejected=3660,old_false_accept=2894,
                          old_false_reject=40,old_false_terminal=586)
    # The 2.x model treats cache_write_tokens as a custom extension.
    # Retain its original false negatives and compare the actual requests.
    first = json.loads((HERE/'first.json').read_bytes())
    assert first['previous_archive_sha256']==receipt['archives']['old']
    assert first['final_archive_sha256'] not in receipt['archives'].values()
    reviewed = json.loads((HERE/'pre.json').read_bytes())
    assert sorted(name for name,h in first['files'].items() if reviewed['files'][name]!=h)==[
        'tools/serve_responses/stream_client.py']
    controls = json.loads(gzip.decompress((HERE/'first.json.gz').read_bytes()))
    expected = {}
    for version in VERSIONS[:2]:
        for mode in ('sync','async_'):
            for case in rows['rows']:
                if case['name'].endswith('/cache_write_tokens-alias'):
                    cursor = [1,False] if case['action']=='resume' else [None,None]
                    expected.setdefault(version,{}).setdefault(mode,{})[case['name']] = [
                        'read',request(case,version),*cursor]
    assert controls==expected
    print('4860 paired reads and 972 no-source controls', dict(counts))


if __name__ == '__main__':
    rows = fixture()
    if len(sys.argv) == 3:
        receipt = collect(json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]), rows)
        receipt['archives'] = {k:v['final_archive_sha256'] for k,v in receipts().items()}
        verify(receipt, rows)
        DATA.write_bytes(gzip.compress(json.dumps(receipt,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    else:
        assert len(sys.argv) == 1
        verify(json.loads(gzip.decompress(DATA.read_bytes())), rows)
    import review
    review.check()
