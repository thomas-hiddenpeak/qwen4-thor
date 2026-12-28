"""Verify saved SDK observations and the reader delivery without starting any service."""
from collections import Counter
import gzip
import hmac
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
    assert now['source_commit'] == 'e24a95d40a8565ba53859912cfd67b11a4b3048d'
    assert not now['installed'] and now['cross_archive_rejections'] == 2
    assert set(now['files']) == set(before['files']) == set(files)
    assert now['files'] == {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    changes = sorted(name for name in files if before['files'][name] != now['files'][name])
    expected = ['tools/serve_responses/stream_client.d.mts','tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert changes == now['changed'] == expected
    assert load(folder/'project.json.gz') == load(HERE.parent/previous/'project.json.gz')
    print(len(files), 'files. 1440 unchanged project checks', now['final_archive_sha256'])


def sent(row):
    route = row['route']
    query = {'beta':'true'} if row['beta'] else {}
    if route in ('resume','replay'):
        query['stream'] = 'true'
    return [['POST' if route in ('key','cancel') else 'GET', sorted([k,v] for k,v in query.items())]]


def suites(phase, versions):
    assert phase.keys() == set(versions)
    for tag, records in phase.items():
        assert records.keys() == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
        yield from records.items()


def verify():
    delivery(HERE, 'serve-output-limit-20261228', clients.FILES)
    samples = runpy.run_path(str(HERE/'cases.py'))
    issue, follow = samples['cases']()
    evidence = load(HERE/'observations.json.gz')
    assert evidence.pop('cases') == sha256(json.dumps([issue,follow], sort_keys=True).encode()).hexdigest()
    assert evidence.keys() == {'old','new'}
    counts, sealed = Counter(), {}
    for side, phases in evidence.items():
        assert phases.keys() == {'issue','follow'}
        current = side == 'new'
        for api, records in suites(phases['issue'], samples['VERSIONS']):
            assert records.keys() == issue.keys()
            for name, row in issue.items():
                requests, state, position, terminal = records[name]
                assert requests == sent(row) and position is None and terminal is False
                if not current:
                    assert state == 'pending'
                    continue
                assert sealed.setdefault(name, state) == state and len(state) <= 512
                body, tag = state.rsplit('.',1)
                fields = body.split('.')
                assert len(fields) == 9 and fields[0] == 'q4t_rp1'
                flags = ('q' if row['status'] == 'queued' else 'i') + str(int(row['beta'])) + str(int(row['multi']))
                assert fields[1].startswith(flags)
                assert int(fields[3]) == json.loads(row['saved'])['max_output_tokens']
                data = '\0'.join(('q4t.responses.cursor.v1','fixture/project',row['rid'],body)).encode()
                assert hmac.digest(b'q'*32, data, 'sha256').hex() == tag
                counts['issued'] += 1
        for api, records in suites(phases['follow'], samples['VERSIONS']):
            assert records.keys() == follow.keys()
            for name, row in follow.items():
                rejected = current and not row['valid']
                complete = not rejected and row['route'] == 'resume'
                state = 'rejected' if rejected else 'calls' if row['calls'] else 'answer'
                expected = [sent(row), state, row['last'] if complete else None, complete]
                assert records[name] == expected, (side, api, name, records[name], expected)
                if current:
                    counts[('stopped_' if rejected else 'valid_') + ('calls' if row['calls'] else 'answer')] += 1
    assert len(sealed) == 42
    assert counts == dict(issued=420, stopped_calls=480, stopped_answer=2280,
                          valid_calls=360, valid_answer=900)
    print(counts)


if __name__ == '__main__':
    assert __debug__
    verify()
