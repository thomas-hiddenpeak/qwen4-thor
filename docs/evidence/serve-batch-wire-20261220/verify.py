"""Check the recorded lookups, or reproduce them in six offline SDK environments."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
BATCH = HERE.parent/'serve-sdk-batch-receipts-20261218'
CANCEL = HERE.parent/'serve-cancellation-readback-20261220'
LOSS = HERE.parent/'serve-read-after-loss-20261220'
READER = HERE.parent/'serve-response-wire-20261220'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CASES = runpy.run_path(str(HERE/'cases.py'))['fixtures'](HERE.parent)


def saved(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def collect(sdk, source, old):
    current = source/'tools/serve_responses'
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    for key, root in [('previous', old), ('current', current)]:
        for path, digest in helpers[key].items():
            assert sha256((root/path).read_bytes()).hexdigest() == digest
    for path, digest in json.loads((READER/'readback.json').read_bytes())['files'].items():
        if 'stream_client.' in path:
            assert sha256((source/path).read_bytes()).hexdigest() == digest
    controls = {stage: runpy.run_path(str(stage/'cases.py'))['fixtures']() for stage in (BATCH, CANCEL, LOSS)}
    baseline = saved(BATCH/'results.json.gz')['new']
    cancellations = saved(CANCEL/'observed.json.gz')
    searches = saved(LOSS/'observed.json.gz')
    env = {k:v for k,v in os.environ.items() if not k.startswith('OPENAI_')}

    def run(tag):
        def probe(path, stage, data, py='probe.py', js='probe.mjs', *args):
            cmd = ([sdk[tag], '-IB', stage/py, path, *args] if tag.startswith('python-')
                   else ['node', stage/js, path, *args, sdk[tag]])
            result = subprocess.run(cmd, input=json.dumps(data).encode(), capture_output=True, env=env, timeout=60)
            if result.returncode:
                raise RuntimeError(tag, str(stage), result.stderr[-950:])
            return json.loads(result.stdout)

        results = dict(old=probe(old, HERE, CASES), new=probe(current, HERE, CASES))
        assert probe(current, BATCH, controls[BATCH], 'python_probe.py', 'node_probe.mjs', 'after') == baseline[tag]
        assert probe(source, CANCEL, controls[CANCEL], 'read.py', 'read.mjs') == cancellations[tag]
        assert probe(source, LOSS, controls[LOSS], 'read.py', 'read.mjs') == {
            k:v for k,v in searches[tag].items() if k not in ('previous', 'current')}
        return tag, results

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(pool.map(run, TAGS))
    print('1150 Batch, 860 cancellation and 560 search or deletion controls unchanged')
    return results


def expected(row):
    if row['action'] == 'cancel':
        return ['GET', row['target'].removesuffix('/cancel'), '0', None, None, None]
    if row['action'] == 'activity':
        return ['GET', row['target'].removesuffix('/search'), '0', None, None, 'assistants=v2']
    return ['POST', '/v1/batches', '0', CASES['key'], dict(row['request'], q4t_replay_only=True), None]


def verify(data):
    helpers = json.loads((HERE/'helpers.json').read_bytes())
    assert helpers['previous'] == json.loads((LOSS/'helpers.json').read_bytes())['current']
    assert helpers['current'].keys() == helpers['previous'].keys()
    assert sorted(k for k,v in helpers['current'].items() if v != helpers['previous'][k]) == [
        'write_client.mjs', 'write_client.py']
    assert set(data) == set(TAGS)
    rows = CASES['rows']
    assert len(rows) == 103
    totals, original = Counter(), 0
    for tag, sample in data.items():
        old, new = sample['old'], sample['new']
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        assert old.keys() == new.keys() == {'version', *modes}
        assert old['version'] == new['version'] == tag.split('-')[1]
        for mode in modes:
            assert old[mode].keys() == new[mode].keys() == {r['name'] for r in rows}
            for row in rows:
                name = row['name']
                prior, current = old[mode][name], new[mode][name]
                assert prior[0] == current[0] == expected(row), (tag, mode, name, current[0])
                assert current[1] == row['result'], (tag, mode, name, current[1])
                if row['request'] and name.split('/')[1] in (
                        '202', '206', r'duplicate-\u0069d', 'duplicate-status', 'duplicate-request_counts'):
                    assert prior[1] == 'ok' and current[1] == 'reject'
                    original += 1
                totals[prior[1], current[1]] += 1
    assert original == 100
    assert totals == {('ok', 'reject'): 436, ('reject', 'reject'): 286, ('syntax', 'reject'): 8,
                      ('ok', 'ok'): 146, ('reject', 'ok'): 34,
                      **{(str(n), str(n)): 40 for n in (401, 409, 503)}}, totals
    print('1030 pairs, 436 false accepts and 34 false rejects corrected, 730 rejections, 120 HTTP errors')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--old', type=Path)
    parser.add_argument('--source', type=Path, default=HERE.parents[2])
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.old) or (args.save and not args.sdk):
        parser.error('Use --sdk and --old together to run or save SDK observations')
    target = HERE/'observed.json.gz'
    results = (collect(json.loads(args.sdk.read_bytes()), args.source.resolve(), args.old.resolve())
               if args.sdk else saved(target))
    verify(results)
    if args.save:
        with target.open('xb') as out:
            out.write(gzip.compress(json.dumps(results, separators=(',', ':')).encode(), mtime=0))
    else:
        assert results == saved(target)
