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
    assert now['source_commit'] == '9781c2fc966e7b343c4e6f636c9ac6ab9e01fc2a'
    assert not now['installed'] and now['cross_archive_rejections'] == 2
    assert set(now['files']) == set(before['files']) == set(files)
    assert now['files'] == {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    changes = sorted(name for name in files if before['files'][name] != now['files'][name])
    expected = ['tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    if files == clients.PROJECT_TITLE_FILES:
        expected.insert(0, 'tools/examples/chat_client.py')
    assert changes == now['changed'] == expected
    prior = load(HERE.parent/'serve-response-local-target-20261223'/'after.json.gz')
    assert load(folder/'project.json.gz') == prior
    assert sum(len(v) for client in prior['results'].values()
               for k, v in client.items() if k != 'version') == 1440
    print(len(files), 'verified files, 1440 project controls per delivery', now['final_archive_sha256'])


def result(row, rejected):
    mode = row['route']
    reads = [True, False] if mode == 'eof' else [mode not in ('get','key-json')]
    state = 'rejected' if rejected else ('plain' if row['calls'] else 'answer')
    done = not rejected and mode in ('direct','resume')
    position = None
    if done:
        position = row['last']
    elif mode in ('resume','eof'):
        position = 1
    elif mode == 'direct':
        position = {0:None, 1:0, -1:1}[row['position']]
    return [reads, state, done, position]


def verify():
    delivery(HERE, 'native-idna-20261224', clients.FILES)
    source = runpy.run_path(str(HERE/'cases.py'))
    evidence = load(HERE/'observations.json.gz')
    rows = source['cases']()
    assert len(rows) == 360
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
                    expected = result(row, side == 'new' and not row['valid'])
                    assert observed[name] == expected, (side, version, api, name, observed[name], expected)
                    counts['matched' if row['valid'] else 'conflict'] += 1
        assert counts == dict(matched=960, conflict=2640)
        print(side, counts)


if __name__ == '__main__':
    assert __debug__
    verify()
