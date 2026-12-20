"""Verify the cancellation GET observation set against the existing SDK matrix."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = runpy.run_path(str(HERE / 'cases.py'))
BETA, ROUTES = SOURCE['BETA'], SOURCE['ROUTES']
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
FILES = ('write_client.py', 'write_client.mjs', 'write_client.d.mts')
CASES = SOURCE['fixtures']()


def pins(root):
    return {f: sha256((root / 'tools/serve_responses' / f).read_bytes()).hexdigest() for f in FILES}


def check_identity(data, before):
    expected = {}
    for tag in TAGS:
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        auth = ('key',) if tag == 'python-2.8.1' else ('key', 'workload')
        row = {}
        for mode in auth:
            count = 2 if before and mode == 'workload' else 1
            for method, suffix in [('POST', '/cancel'), ('GET', '')]:
                row[mode + '/' + method] = [[method, '/v1/batches/batch_fixture' + suffix, '0']] * count
        expected[tag] = {name: row for name in modes}
    assert data == expected, 'Unexpected business requests after 401'


def collect(sdk, root):
    previous = json.loads(gzip.decompress((BETA / 'results.json.gz').read_bytes()))['post']

    def run(tag):
        def probe(directory, stem, args, payload):
            cmd = ([sdk[tag], '-IB', directory / (stem + '.py'), root, *args] if tag.startswith('python-')
                   else ['node', directory / (stem + '.mjs'), root, *args, sdk[tag]])
            env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}
            r = subprocess.run(cmd, input=payload, capture_output=True, timeout=60, env=env)
            if r.returncode:
                raise RuntimeError(tag, stem, r.stderr[-1400:])
            return json.loads(r.stdout)

        assert probe(BETA, 'post_probe', ['post'], b'') == previous[tag], tag
        assert probe(HERE, 'identity', [], b'') == after[tag], tag
        return tag, probe(HERE, 'read', [], json.dumps(CASES).encode())

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(run, TAGS))


def verify(data):
    assert set(data) == set(TAGS) and len(CASES) == len({c['name'] for c in CASES}) == 86
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(['sdk', 'original_method', 'original_target', 'observed_access', 'get_target',
                     'beta', 'pairs', 'cancelled', 'pending', 'other_terminal', 'reject', 'unknown'])
    with (BETA / 'sdk.csv').open() as f:
        index = {(r['sdk'], r['method'], r['target']): r for r in csv.DictReader(f)}
    for tag in TAGS:
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        assert data[tag]['version'] == tag.split('-')[1] and set(data[tag]) == {'version', *modes}
        for mode in modes:
            result = data[tag][mode]
            assert set(result) == {c['name'] for c in CASES}
            for c in CASES:
                destination = '/gateway' + c['target']
                expected = [[method, path, '0', c['beta'], None]
                            for method, path in [('POST', destination), ('GET', destination[:-7])]]
                outcome = c['state']
                if outcome not in ('reject', 'unknown'):
                    outcome = dict(id=c['id'], object=c['reply']['object'], status=c['reply']['status'],
                                   state=outcome)
                assert result[c['name']] == [expected, outcome], (tag, mode, c['name'], result[c['name']])
        for group, (route, *_rest) in ROUTES.items():
            target = route + '/cancel'
            prior = index[tag, 'POST', target]
            read = index[tag, 'GET', route]
            generic = group == 'evals' and tag in ('python-2.8.1', 'python-2.33.0', 'node-6.34.0')
            assert prior['observed_access'] == ('sdk_post' if generic else 'resource')
            assert prior['single_attempt_only'] == 'yes' and read['declaration'] == 'exact_success'
            subset = [c for c in CASES if c['group'] == group]
            totals = [len(modes) * sum(c['state'] == state for c in subset) for state in
                      ('cancelled', 'pending', 'other_terminal', 'reject', 'unknown')]
            writer.writerow([tag, 'POST', target, prior['observed_access'], route, subset[0]['beta'],
                             len(modes) * len(subset), *totals])
    print('860 cancel/GET pairs, 170 classified, 450 rejected, 240 unknown, 24 SDK route combinations')
    return stream.getvalue().encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if args.save and not args.sdk:
        parser.error('Saving requires actual SDK execution')
    observed, table, files = (HERE / name for name in ('observed.json.gz', 'checks.csv', 'helpers.json'))
    after = json.loads(gzip.decompress((HERE / 'identity-after.json.gz').read_bytes()))
    check_identity(json.loads(gzip.decompress((HERE / 'identity-before.json.gz').read_bytes())), True)
    check_identity(after, False)
    print('401 controls: 20 unchanged, 16 replays prevented')
    helpers = dict(previous=json.loads((BETA / 'helpers.json').read_bytes())['current'], current=pins(args.source))
    records = (collect(json.loads(args.sdk.read_bytes()), args.source.resolve()) if args.sdk else
               json.loads(gzip.decompress(observed.read_bytes())))
    matrix = verify(records)
    if args.save:
        outputs = {observed: gzip.compress(json.dumps(records, separators=(',', ':')).encode(), mtime=0),
                   table: matrix, files: (json.dumps(helpers, indent=2) + '\n').encode()}
        for path, payload in outputs.items():
            with path.open('xb') as f:
                f.write(payload)
    else:
        assert matrix == table.read_bytes()
        assert helpers == json.loads(files.read_bytes())
        assert records == json.loads(gzip.decompress(observed.read_bytes()))
