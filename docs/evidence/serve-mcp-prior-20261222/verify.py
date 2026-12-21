"""Reconcile all SDK observations and archive pins offline."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CHANGED = {'id', 'arguments', 'target', 'receipt', 'failed-turn', 'incomplete-turn', 'status'}


def check(side, rows):
    clients = json.loads(gzip.decompress((HERE/(side + '.json.gz')).read_bytes()))
    review = side in ('initial', 'revised')
    assert set(clients) == set(TAGS)
    count = Counter()
    for tag, result in clients.items():
        assert result.pop('version') == tag.split('-')[1]
        assert set(result) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
        for run in result.values():
            assert run.keys() == rows.keys()
            for name, value in run.items():
                outcome, change, mode, selector = name.split('/')
                bad = change in CHANGED
                state = change.split('-')[0] if change.endswith('-turn') else 'completed'
                terminal = mode != 'get'
                position = 12 if terminal else None
                if review:
                    bad = (change not in ('output', 'output-changed') if side == 'initial'
                           else change.endswith('-changed') or change == 'null-output')
                if bad and side != 'old':
                    state, terminal = 'rejected', False
                    position = dict(get=None, stream=0, suffix=5)[mode]
                assert json.dumps(value) == json.dumps([state, terminal, position]), (tag, name, value)
                count[state] += 1
    assert count == dict(old=dict(completed=1080, failed=120, incomplete=120),
                         new=dict(completed=540, rejected=780), initial=dict(completed=120, rejected=240),
                         revised=dict(completed=180, rejected=180))[side]
    print(side, count)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    previous = json.loads((HERE.parent/'serve-sdk-query-20261222/readback.json').read_bytes())
    info = json.loads((HERE/'readback.json').read_bytes())
    assert info['previous_archive_sha256'] == previous['final_archive_sha256'] != info['final_archive_sha256']
    assert len(info['files']) == 8 and info['files'].keys() == previous['files'].keys()
    assert sorted(p for p, h in info['files'].items() if previous['files'][p] != h) == info['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert all(sha256((ROOT/p).read_bytes()).hexdigest() == h for p, h in info['files'].items())
    rows = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(rows) == 132 and sum(row['beta'] for row in rows.values()) == 66
    assert sha256(json.dumps(rows).encode()).hexdigest() == (
        'e419a236fdf29df4106b7d4e8e60f066ededb9cc6a9a1d9e2d31eac44655c0f0')
    for side in ('old', 'new'):
        check(side, rows)
    initial = json.loads((HERE/'initial-readback.json').read_bytes())
    assert initial['previous_archive_sha256'] == previous['final_archive_sha256']
    assert initial['final_archive_sha256'] not in (previous['final_archive_sha256'], info['final_archive_sha256'])
    review = dict(runpy.run_path(str(HERE/'cases.py'))['cases'](True))
    assert len(review) == 36 and sum(row['beta'] for row in review.values()) == 18
    for side in ('initial', 'revised'):
        check(side, review)
