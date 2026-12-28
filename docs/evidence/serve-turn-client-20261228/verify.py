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
    assert now['source_commit'] == 'd62481986ce32705bb8c59574bc9d3893bf1d7a7'
    assert not now['installed'] and now['cross_archive_rejections'] == 2
    assert set(now['files']) == set(before['files']) == set(files)
    assert now['files'] == {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    changes = sorted(name for name in files if before['files'][name] != now['files'][name])
    expected = ['tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    assert changes == now['changed'] == expected
    assert load(folder/'project.json.gz') == load(HERE.parent/previous/'project.json.gz')
    print(len(files), 'files. 1440 unchanged project checks', now['final_archive_sha256'])


def expected(row, fixed):
    route = row['route']
    skip = fixed and row['label'] == 'original_field'
    if not fixed and route in ('resume','replay') and not row['body'].get('stream'):
        skip = True
    if skip:
        return [[], 'rejected', row['after'], False]
    query = {'beta':'true'} if row['beta'] else {}
    if route in ('from_id', 'resume', 'replay'):
        query['stream'] = 'true'
        if route == 'resume' and row['after'] is not None:
            query['starting_after'] = '1'
        if row['include']:
            query['include[]'] = 'message.input_image.image_url'
    complete = route in ('resume','from_id')
    sent = ['POST' if route == 'key' else 'GET', sorted([k, v] for k, v in query.items())]
    if (fixed and not row['valid']) or row['label'] == 'delta':
        after = row['after']
        if route == 'resume' and row['label'] in ('lost_end','changed_end','delta','changed_progress'):
            # The reader retains only the verified prefix before the changed
            # progress event or the first uncommitted output item.
            after = 0 if row['label'] == 'changed_progress' else 1
        return [[sent], 'rejected', after, False]
    return [[sent], 'calls' if row['calls'] else 'answer', row.get('last', 9) if complete else row['after'], complete]


def verify():
    delivery(HERE, 'serve-background-client-20261228', clients.FILES)
    source = runpy.run_path(str(HERE/'cases.py'))
    evidence = load(HERE/'observations.json.gz')
    samples = source['cases']()
    assert len(samples) == 228 and len(source['VERSIONS']) == 6
    assert evidence.pop('samples') == sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    assert set(evidence) == {'old', 'new'}
    counts = Counter()
    for side, versions in evidence.items():
        assert versions.keys() == set(source['VERSIONS'])
        for tag, suites in versions.items():
            assert suites.keys() == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
            for api, observed in suites.items():
                assert observed.keys() == samples.keys()
                for key, row in samples.items():
                    want = expected(row, side == 'new')
                    assert observed[key] == want, (side, tag, api, key, observed[key], want)
                    if side == 'new':
                        before = evidence['old'][tag][api][key]
                        if row['valid']:
                            counts['valid'] += 1
                            if before[1] == 'rejected':
                                counts['recovered'] += 1
                            else:
                                assert before == want
                            if row['answer'] is not None:
                                counts['thor'] += 1
                        else:
                            counts['bad_request' if not want[0] else 'bad_reply'] += 1
                            if before[1] == 'calls':
                                counts['stopped_handoff'] += 1
                            if before[1] != 'rejected':
                                counts['prior_accepts'] += 1
    assert counts == dict(valid=580, recovered=60, thor=280, bad_request=460,
                          bad_reply=1240, stopped_handoff=400, prior_accepts=1360)
    print(counts)


if __name__ == '__main__':
    assert __debug__
    verify()
