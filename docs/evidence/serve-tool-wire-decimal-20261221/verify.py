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
from search import controls
from review import check as review_cases
from hosted import check as hosted_cases

VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PRIOR = HERE.parent / 'serve-tool-result-builder-20261221'
DATA = HERE / 'observed.json.gz'


def receipts():
    old, new = [json.loads((d/'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in new['files'].items() if old['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('mjs','py')]
    return dict(old=old, new=new)


def collect(sdk, work, rows):
    sample = json.dumps(rows).encode()
    def test(key):
        branch, version, legacy = key
        root = work/branch
        cmd = ([sdk[version], '-IB', HERE/'read.py', root] if version.startswith('python-')
               else ['node', HERE/'read.mjs', root, sdk[version]])
        if legacy:
            cmd.append('legacy')
        return json.loads(subprocess.check_output(cmd, input=sample, timeout=90))

    result = {}
    for label, pack in receipts().items():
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
        if action == 'append':
            path = case['target']
        method, key = 'POST', 'original'
        body = dict(case['request'], q4t_replay_only=True)
        # The original in-memory JS caller already sees the rounded integer.
        if node and case['name'].endswith('/large'):
            body = json.loads(json.dumps(body), parse_int=lambda x: int(float(x)))
    return [method, path + ('?' + '&'.join(args) if args else ''), key, body]


def verify(receipt, rows):
    assert receipt['archives'] == {k:v['final_archive_sha256'] for k,v in receipts().items()}
    assert receipt['legacy'] == {k:v for k,v in receipt['new'].items() if k.startswith('node-')}
    counts = Counter()
    assert len(rows['rows']) == 585
    for version in VERSIONS:
        before, after = (receipt[branch][version] for branch in ('old','new'))
        assert before['version'] == after['version'] == version.split('-')[1]
        node = version.startswith('node-')
        for mode in (['node'] if node else ['sync','async_']):
            assert before[mode].keys() == after[mode].keys() == {r['name'] for r in rows['rows']}
            for case in rows['rows']:
                name = case['name']
                old, new = before[mode][name], after[mode][name]
                assert old[1] == new[1] == request(case, version), (version,name,new[1])
                ok = case['valid'] is True or (case['valid']=='python' and not node)
                assert new[0] == ('ok' if ok else 'read'), (version,name,new[0])
                counts['accepted' if ok else 'rejected'] += 1
                if (old[0] == 'ok') != ok:
                    counts['old_false_reject' if ok else 'old_false_accept'] += 1
                if case['action'] == 'resume':
                    # On a Node resume from 0 the first in-progress large
                    # integer is itself inexact. Other corruption is terminal.
                    last = 0 if node and name.endswith('/large') and case['position']==0 else 1
                    assert new[2:] == ([9,True] if ok else [last,False]), (version,name,new[2:])
                    if not ok and old[3]:
                        counts['old_false_terminal'] += 1
                else:
                    assert new[2:] == [None,None]
    assert counts['old_false_accept']==1104 and counts['old_false_reject']==1038
    print('5850 paired reads and 1170 no-source controls', dict(counts))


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
    controls()
    review_cases()
    hosted_cases()
