"""Verify recorded SDK comparisons, with optional offline replay of both archives."""
import argparse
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
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent/'serve-explicit-media-receipts-20261220'
RUNNERS = HERE.parent/'serve-sdk-reference-receipts-20261218'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def collect(work, sdk, cases, pins):
    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == digest
    payload = json.dumps(cases).encode()

    def run(pair):
        side, tag = pair
        cmd = ([sdk[tag], '-IBWignore', RUNNERS/'targets.py', work/side] if tag.startswith('python-')
               else ['node', RUNNERS/'targets.mjs', work/side, sdk[tag]])
        result = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
        assert list(result) == [tag]
        return side, tag, result[tag]

    data = {side:{} for side in pins}
    with ThreadPoolExecutor(3) as pool:
        for side, tag, values in pool.map(run, [(s,t) for s in pins for t in TAGS]):
            data[side][tag] = values
    return data


def check(cases, data):
    assert data.keys() == {'old','new'}
    assert all(set(side) == set(TAGS) for side in data.values())
    rows = cases['rows']
    assert len(rows) == 351
    counts = Counter()
    for tag in TAGS:
        modes = ['sync','async'] if tag.startswith('python') else ['async']
        answers = [(mode, r['name'], r['expected'], r['previous']) for mode in modes for r in rows]
        for (mode, name, ok, was), old, new in zip(answers, data['old'][tag], data['new'][tag], strict=True):
            assert old[:2] == new[:2] == [mode, name] and len(old) == len(new) == 4
            assert type(old[3]) is type(new[3]) is int and old[3] == new[3] == 1
            assert old[2] is was and new[2] is ok, (tag, mode, name, old, new, ok)
            counts[(old[2],new[2])] += 1
    assert counts == {(True,True):1950, (True,False):400, (False,False):1160}
    print(sum(counts.values()), 'pairs, 400 corrected, 1950 retained successes and 1160 retained rejections')


def review(cases, data):
    trace = json.loads(gzip.decompress((HERE/'first-trace.json.gz').read_bytes()))
    assert trace['head'] == '25d50b157b52159980ec725a86c710c101f11003'
    assert trace['readback']['final_archive_sha256'] == '459127731efd826c82c283c97d116b1af710b50bea2660ea9f6f88d78ad88d1c'
    names = {r['name'] for r in cases['rows']
             if r['name'].startswith(('metadata/', 'reference/', 'changed/', 'wrong-type/'))}
    assert len(names) == 88 and set(trace['results']) == set(TAGS)
    for tag in TAGS:
        filtered = [row for row in data['new'][tag] if row[1] in names]
        delta = Counter()
        for first, final in zip(trace['results'][tag], filtered, strict=True):
            assert first[:2] == final[:2] and first[3] == final[3] == 1
            mode, name, before, _ = first
            if before != final[2]:
                assert name.startswith('reference/' if before else 'metadata/')
                delta[mode, before] += 1
        modes = ['async', 'sync'] if tag.startswith('python-') else ['async']
        assert delta == {(m, v): 6 if v else 38 for m in modes for v in (True, False)}
    print('First candidate retained separately, 380 false rejections and 60 bad references fixed')


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--sdk', type=Path)
    cli.add_argument('--work', type=Path)
    cli.add_argument('--output', type=Path)
    opts = cli.parse_args()
    if bool(opts.sdk) != bool(opts.work) or (opts.output and not opts.work):
        cli.error('Replay requires --sdk and --work')
    cases = runpy.run_path(str(HERE/'cases.py'))['fixtures']()
    pins = {tag:json.loads((stage/'readback.json').read_bytes())
            for tag, stage in [('old', PREVIOUS), ('new', HERE)]}
    old, new = pins.values()
    assert old['final_archive_sha256'] == new['previous_archive_sha256']
    assert len(old['files']) == 8 and set(old['files']) == set(new['files'])
    assert sorted(k for k in new['files'] if new['files'][k] != old['files'][k]) == new['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    target = HERE/'observed.json.gz'
    if opts.work:
        data = collect(opts.work.resolve(), json.loads(opts.sdk.read_bytes()), cases, pins)
        check(cases, data)
        review(cases, data)
        if opts.output:
            with opts.output.open('xb') as dest:
                dest.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        else:
            assert data == json.loads(gzip.decompress(target.read_bytes()))
    else:
        data = json.loads(gzip.decompress(target.read_bytes()))
        check(cases, data)
        review(cases, data)


if __name__ == '__main__':
    main()
