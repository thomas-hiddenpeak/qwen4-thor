"""Check the saved traces or replay both independent reader archives without a network."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'serve-tool-event-name-20261220'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def collect(work, sdk, cases, pins):
    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == digest
    payload = json.dumps(cases).encode()

    def run(pair):
        side, tag = pair
        cmd = ([sdk[tag], '-IBWignore', HERE/'read.py', work/side] if tag.startswith('python-')
               else ['node', HERE/'read.mjs', work/side, sdk[tag]])
        result = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
        assert result.pop('tag') == tag
        return side, tag, result

    data = {side:{} for side in pins}
    with ThreadPoolExecutor(3) as pool:
        for side, tag, values in pool.map(run, [(s,t) for s in pins for t in TAGS]):
            data[side][tag] = values
    with (work/'observations.json.gz').open('xb') as f:
        f.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
    return data


def check(records, cases):
    assert set(records) == {'old', 'new'} and len(cases) == 195
    initial = json.loads(gzip.decompress((HERE/'initial.json.gz').read_bytes()))
    assert initial['head'] == '61e23c0dfc61eb3678fb495e494b71d1afbd7cea' and len(initial['cases']) == 4
    for tag, modes in [('python-3.55.1', ['sync', 'asynchronous']), ('node-7.47.0', ['node'])]:
        prior = initial[tag.split('-')[0]]
        assert prior['tag'] == tag
        for name, row in initial['cases'].items():
            changed = name.replace('/truncated/', '/missing-incomplete/')
            assert all(row[k] == cases[changed][k] for k in ('body','rid','saved','wire','after','beta'))
            for mode in modes:
                assert prior[mode][name] == [[True], 'incomplete', True, 6]
                assert records['new'][tag][mode][changed] == [[True], 'rejected', False, 2]
    totals, fixes = Counter(), Counter()
    for side, sdks in records.items():
        assert set(sdks) == set(TAGS)
        for tag, results in sdks.items():
            assert set(results) == ({'sync','asynchronous'} if tag.startswith('python-') else {'node'})
            for variant, rows in results.items():
                assert set(rows) == set(cases)
                for name, actual in rows.items():
                    row = cases[name]
                    expected = row[side]
                    lookup = row['mode'] == 'lookup'
                    early = side == 'new' and row['early']
                    reads = [True, False] if lookup and not early else [True]
                    terminal = not lookup and expected != 'rejected'
                    position = row['last'] if terminal else row['held']
                    assert actual == [reads, expected, terminal, position], (side, tag, variant, name, actual)
                    if side == 'new':
                        if row['old'] != expected:
                            category = name.split('/')[0]
                            if category not in ('program','parallel'):
                                category = 'interrupted' if row['old'] == 'incomplete' else 'direct'
                            fixes[category] += 1
                        else:
                            totals['calls' if isinstance(expected, list) else expected] += 1
    assert fixes == dict(direct=280, interrupted=640, parallel=20, program=100)
    assert totals == dict(calls=450, incomplete=200, rejected=260)
    print('1950 SDK comparisons, corrected', dict(fixes), 'unchanged', dict(totals))


def main():
    pins = {side:json.loads((p/'readback.json').read_bytes()) for side, p in [('old', PREVIOUS), ('new', HERE)]}
    prev, current = pins.values()
    assert current['previous_archive_sha256'] == prev['final_archive_sha256']
    assert set(prev['files']) == set(current['files']) and len(current['files']) == 8
    changes = sorted(k for k, v in current['files'].items() if v != prev['files'][k])
    assert changes == current['changed'] == ['tools/serve_responses/stream_client.mjs',
                                             'tools/serve_responses/stream_client.py']
    for path, digest in current['files'].items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == digest
    cases = runpy.run_path(str(HERE/'cases.py'))['cases']()
    if len(sys.argv) == 3:
        work, sdk = map(Path, sys.argv[1:])
        records = collect(work, json.loads(sdk.read_bytes()), cases, pins)
    else:
        assert len(sys.argv) == 1
        records = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    check(records, cases)


if __name__ == '__main__':
    main()
