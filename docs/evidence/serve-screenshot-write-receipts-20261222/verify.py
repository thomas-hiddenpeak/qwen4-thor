"""Compare archive contents, real SDK requests and native stored receipts."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as client

FIXTURES = runpy.run_path(str(HERE/'cases.py'))
TAGS = ['python-' + v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')] + ['node-6.34.0','node-7.47.0']


def receipts():
    old = json.loads((HERE.parent/'serve-replay-operation-20261222/readback.json').read_bytes())
    new = json.loads((HERE/'readback.json').read_bytes())
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert new['files'] == {k:sha256((ROOT/k).read_bytes()).hexdigest() for k in client.FILES}
    assert len(client.FILES) == 8 and old['files'].keys() == new['files'].keys()
    changed = [k for k in client.FILES if new['files'][k] != old['files'][k]]
    assert changed == new['changed'] == ['tools/serve_responses/stream_client.' + k for k in ('d.mts','mjs','py')]
    return {'old':old, 'new':new}


def collect(directory, paths, cases, proofs):
    sdk = json.loads(paths.read_bytes())
    prior = FIXTURES['PREV']
    payloads = {}
    for version, receipt in proofs.items():
        data = (directory/(version + '.tar.gz')).read_bytes()
        client.verify_archive(io.BytesIO(data), receipt['final_archive_sha256'], receipt['files'])
        for path, digest in receipt['files'].items():
            assert sha256((directory/version/path).read_bytes()).hexdigest() == digest
        # Both versions receive the same original evidence. Older readers
        # reject unsupported local items before the first SDK request.
        key = 'old_posts' if version == 'old' else 'posts'
        rows = [dict(row, posts=row[key]) for row in cases['rows']]
        payloads[version] = json.dumps(dict(cases, rows=rows)).encode()

    def probe(version, tag):
        root = directory/version
        command = ([sdk[tag], '-IBWignore', prior/'targets.py', root, 'bound'] if tag.startswith('python-')
                   else ['node', prior/'targets.mjs', root, sdk[tag], 'bound'])
        reply = json.loads(subprocess.check_output(command, input=payloads[version], timeout=90))
        assert list(reply) == [tag]
        return reply[tag]

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {(v, t):pool.submit(probe, v, t) for v in proofs for t in TAGS}
        return {v:{t:jobs[v, t].result() for t in TAGS} for v in proofs}


def verify(value, cases):
    previous = json.loads(gzip.decompress((FIXTURES['PREV']/'observed.json.gz').read_bytes()))
    assert set(value) == {'old','new'}
    assert len(cases['rows']) == len({r['name'] for r in cases['rows']}) == 274
    for version, observed in value.items():
        valid, posts = ('prior','old_posts') if version == 'old' else ('valid','posts')
        assert set(observed) == set(TAGS)
        totals = Counter()
        for tag, entries in observed.items():
            modes = ['sync', 'async'] if tag.startswith('python-') else ['async']
            expected = [[mode,row['name'],row[valid],row[posts]] for mode in modes for row in cases['rows']]
            for actual, target in zip(entries, expected, strict=True):
                assert actual == target, (version, tag, actual, target)
                if not actual[1].startswith('prior/'):
                    totals[actual[2],actual[3]] += 1
            assert all(a == b for a,b in zip(entries, value['old'][tag], strict=True) if a[1].startswith('prior/'))
            assert [[m,n[6:],ok,p] for m,n,ok,p in entries if n.startswith('prior/')] == previous[tag]['new-retained']
        print(version, 'scenarios by (accepted, POST count)', dict(totals))
        assert sum(totals.values()) == 870
    changes = Counter((a[2], b[2]) for tag in TAGS for a,b in zip(value['old'][tag], value['new'][tag], strict=True)
                      if not a[1].startswith('prior/'))
    assert changes == {(True, False):270, (False, True):170, (True, True):170, (False, False):260}
    print('1870 earlier outcomes and dispatch counts unchanged')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    tests = FIXTURES['fixtures']()
    pins = receipts()
    coords = runpy.run_path(str(HERE/'coordinates.py'))
    assert json.loads((HERE/'first.json').read_bytes())['final_archive_sha256'] == 'd4a002ffcf35cb7655c260c2f4b48c51ceed6a295e06ca0791b703d796da40c0'
    for phase in ('first', 'final'):
        coords['verify'](json.loads(gzip.decompress((HERE/(phase + '-coordinates.json.gz')).read_bytes())),
                         phase == 'first')
    path = HERE/'observed.json.gz'
    if len(sys.argv) > 1:
        observed = collect(Path(sys.argv[1]), Path(sys.argv[2]), tests, pins)
        path.write_bytes(gzip.compress(json.dumps(observed).encode(), mtime=0))
    verify(json.loads(gzip.decompress(path.read_bytes())), tests)
