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
    assert now['source_commit'] == '3540932da73fae291e451dec0d5a8290212232d4'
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


def result(row, rejected):
    mode = row['route']
    if rejected:
        # Direct stream callers have already opened a stream. No SDK
        # fallback or original-key request should start on a bad input.
        reads = [True] if mode in ('direct', 'eof') else []
        return [reads, 'rejected', False, row['after']]
    reads = [True, False] if mode == 'eof' else [mode not in ('get', 'key-json')]
    state = 'plain' if row['calls'] else 'answer'
    done = mode in ('direct', 'resume')
    position = row['last'] if done else (1 if mode == 'eof' else None)
    return [reads, state, done, position]


def verify():
    delivery(HERE, 'serve-response-cache-20261228', clients.FILES)
    source = runpy.run_path(str(HERE/'cases.py'))
    evidence = load(HERE/'observations.json.gz')
    rows = source['cases']()
    assert len(rows) == 352
    assert evidence.pop('samples') == sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    assert set(evidence) == {'old', 'new'}
    for side, versions in evidence.items():
        counts = Counter()
        assert set(versions) == set(source['VERSIONS'])
        for version, suites in versions.items():
            assert set(suites) == ({'node'} if version.startswith('node-') else {'sync','asynchronous'})
            for api, observed in suites.items():
                assert observed.keys() == rows.keys()
                for name, row in rows.items():
                    key = 'valid' if side == 'new' else 'legacy_valid'
                    expected = result(row, not row[key])
                    assert observed[name] == expected, (side, version, api, name, observed[name], expected)
                    counts[(row['legacy_valid'], row['valid'])] += 1
        assert counts == {(True, True): 1600, (True, False): 1280, (False, False): 640}
        print(side, counts)


if __name__ == '__main__':
    assert __debug__
    verify()
