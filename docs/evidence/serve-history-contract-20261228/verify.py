"""Verify saved SDK observations and the reader delivery without starting any service."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as clients


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes())


def delivery(folder, previous, files):
    now = load(folder/'readback.json')
    before = load(HERE.parent/previous/'readback.json')
    assert now['previous_archive_sha256'] == before['final_archive_sha256']
    assert now['source_commit'] == 'fbc98effec45d87c39f889cc855d79314f7206df'
    assert not now['installed'] and now['cross_archive_rejections'] == 2
    assert set(now['files']) == set(before['files']) == set(files)
    assert now['files'] == {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    changes = sorted(name for name in files if before['files'][name] != now['files'][name])
    expected = ['tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert changes == now['changed'] == expected
    prior = load(HERE.parent/'serve-response-local-target-20261223'/'after.json.gz')
    assert load(folder/'project.json.gz') == prior
    assert sum(len(v) for client in prior['results'].values()
               for k, v in client.items() if k != 'version') == 1440
    print(len(files), 'verified files, 1440 project controls per delivery', now['final_archive_sha256'])


def result(row, side):
    mode = row['mode']
    accepted = row['legacy_valid' if side == 'old' else 'valid']
    if not accepted and row['where'] != 'terminal':
        # A caller may already have opened a stream. Invalid local history
        # cannot justify a new SDK request, a fallback or a cursor update.
        return [[True] if mode == 'lookup' else [], 'rejected', False, row['after']]
    reads = [mode not in ('get', 'key-json')]
    if mode == 'lookup' and (accepted or side == 'first'):
        reads.append(False)
    done = accepted and mode in ('stream', 'numeric')
    position = row['last'] if done else (1 if mode in ('stream','lookup') else row['after'])
    return [reads, row['target'] if accepted else 'rejected', done, position]


def verify():
    delivery(HERE, 'serve-result-media-20261228', clients.FILES)
    source = runpy.run_path(str(HERE/'cases.py'))
    rows = source['cases']()
    assert len(rows) == 726 and sum(r['beta'] for r in rows.values()) == 363
    fingerprint = sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    evidence = load(HERE/'observations.json.gz')
    first = load(HERE/'first.json.gz')
    assert evidence.pop('samples') == first.pop('samples') == fingerprint
    assert set(evidence) == set(first) == {'old', 'new'} and first['old'] == evidence['old']
    candidate, final = [load(HERE/name) for name in ('first-readback.json','readback.json')]
    assert candidate['source_commit'] == '9ca981d5a6b9ef23cf76259c6322f2bf40ae0c5f'
    assert candidate['previous_archive_sha256'] == final['previous_archive_sha256']
    assert candidate['final_archive_sha256'] != final['final_archive_sha256']
    assert candidate['files'].keys() == final['files'].keys()
    assert sorted(k for k,v in candidate['files'].items() if final['files'][k] != v) == final['changed']
    versions = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    avoided = 0
    for side, readers in [('old', evidence['old']), ('first', first['new']), ('new', evidence['new'])]:
        counts = Counter()
        assert set(readers) == versions == set(source['VERSIONS'])
        for version, suites in readers.items():
            assert set(suites) == ({'node'} if version.startswith('node-') else {'sync','asynchronous'})
            for api, observed in suites.items():
                assert observed.keys() == rows.keys()
                for name, row in rows.items():
                    expected = result(row, side)
                    assert observed[name] == expected, (side, version, api, name, observed[name], expected)
                    counts[(row['legacy_valid'], row['valid'])] += 1
                    if side == 'new' and observed[name] != first['new'][version][api][name]:
                        assert row['where'] == 'terminal' and row['mode'] == 'lookup' and not row['valid']
                        avoided += 1
        assert counts == {(True, True): 3400, (True, False): 3780, (False, False): 80}
        print(side, counts)
    assert avoided == 120
    print(avoided, 'redundant GET requests avoided on conflicting events')


if __name__ == '__main__':
    assert __debug__
    verify()
