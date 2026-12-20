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
PREVIOUS = HERE.parent/'serve-search-declarations-20261220'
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
    assert set(records) == {'old', 'new'} and len(cases) == 248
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
                    # An observed wrong name is already conclusive if we saw the
                    # start. On a suffix we can only compare it with the saved item.
                    lookup = row['mode'] == 'lookup'
                    early = expected == 'rejected' and (row['after'] is None or '/readback-null/' in name)
                    reads = [True, False] if lookup and not early else [True]
                    terminal = not lookup and expected != 'rejected'
                    position = row['last'] if terminal else (row['after'] or 2)
                    assert actual == [reads, expected, terminal, position], (side, tag, variant, name, actual)
                    if side == 'new':
                        if row['old'] != expected:
                            fixes['incomplete' if row['old'] == 'incomplete' else
                                  'readback' if lookup else 'dispatch'] += 1
                        else:
                            totals['rejected' if expected == 'rejected' else
                                   'incomplete' if expected == 'incomplete' else 'dispatch'] += 1
    assert sum(fixes.values()) + sum(totals.values()) == 2480
    print('2480 SDK comparisons, corrected', dict(fixes), 'unchanged', dict(totals))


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
