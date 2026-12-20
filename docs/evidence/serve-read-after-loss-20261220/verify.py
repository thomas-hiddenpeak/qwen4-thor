"""Check current-state observations and actual Node transport dispatches."""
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
SOURCE = runpy.run_path(str(HERE/'cases.py'))
ROUTES, CASES = SOURCE['ROUTES'], SOURCE['fixtures']()
PREVIOUS = HERE.parent/'serve-cancellation-readback-20261220'
BETA = HERE.parent/'serve-sdk-beta-recovery-20261219'
READER = HERE.parent/'serve-recovery-identity-20261220'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')


def saved(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def helpers(root):
    previous = json.loads((PREVIOUS/'helpers.json').read_bytes())['current']
    current = {f: sha256((root/'tools/serve_responses'/f).read_bytes()).hexdigest() for f in previous}
    reader = json.loads((READER/'readback.json').read_bytes())
    for name, digest in reader['files'].items():
        if 'stream_client.' in name:
            assert sha256((root/name).read_bytes()).hexdigest() == digest
    return dict(previous=previous, current=current, reader=reader['final_archive_sha256'])


def collect(sdk, root, old):
    previous = runpy.run_path(str(PREVIOUS/'cases.py'))['fixtures']()
    reference = saved(PREVIOUS/'observed.json.gz')
    identity = saved(PREVIOUS/'identity-after.json.gz')
    writes = saved(BETA/'results.json.gz')['post']
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}
    if old:
        assert sha256((old/'tools/serve_responses/write_client.mjs').read_bytes()).hexdigest() == (
            helpers(root)['previous']['write_client.mjs'])

    def run(tag):
        def probe(source, directory, stem, payload=b'', args=()):
            cmd = ([sdk[tag], '-IB', directory/(stem+'.py'), source, *args] if tag.startswith('python-')
                   else ['node', directory/(stem+'.mjs'), source, *args, sdk[tag]])
            r = subprocess.run(cmd, input=payload, capture_output=True, timeout=60, env=env)
            if r.returncode:
                raise RuntimeError(tag, stem, r.stderr[-1200:])
            return json.loads(r.stdout)

        assert probe(root, PREVIOUS, 'identity') == identity[tag]
        assert probe(root, PREVIOUS, 'read', json.dumps(previous).encode()) == reference[tag]
        assert probe(root, BETA, 'post_probe', args=['post']) == writes[tag]
        results = probe(root, HERE, 'read', json.dumps(CASES).encode())
        if tag.startswith('node-'):
            results['current'] = probe(root, HERE, 'pagination')
            results['previous'] = (probe(old, HERE, 'pagination') if old else
                                   saved(HERE/'observed.json.gz')[tag]['previous'])
        return tag, results

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(run, TAGS))


def pagination(data):
    path = '/v1/vector_stores/vs_fixture/search'
    for stage in ('previous', 'current'):
        previous = stage == 'previous'
        results = data[stage]
        expected = {'307': 'redirect_error', '308': 'redirect_error', '401': '401', '503': '503',
                    'reuse': 'blocked', 'post-first': 'blocked', 'list': 'blocked', 'page': 'no_next_page'}
        assert results.keys() == expected.keys()
        for name, outcome in expected.items():
            route = '/v1/containers' if name == 'post-first' else path
            first = ['POST', route, 'error' if route != path or not previous else 'follow']
            attempts = [first]
            if name == 'list':
                attempts = [['GET', '/v1/vector_stores', 'follow']] if previous else []
            if previous and name in ('401', '503', 'reuse', 'post-first'):
                attempts.append(['POST', path, 'follow'])
            dispatches = [a[:2] for a in attempts]
            if previous and name in ('307', '308'):
                dispatches.append(['POST', '/v1/other'])
            if previous and name != 'page':
                outcome = 'success'
            assert results[name] == dict(attempts=attempts, dispatches=dispatches, outcome=outcome), name


def expected(case):
    vector = case['group'] == 'vector'
    header = 'assistants=v2' if vector else 'responses_multi_agent=v1' if case['multi'] else None
    path = '/gateway' + case['target']
    sends = [['POST' if vector else 'DELETE', path, '0', header, None, case['request'] if vector else None],
             ['GET', path.removesuffix('/search') if vector else path, '0', header, None, None]]
    result = case['result']
    if result == 'activity':
        result = {k: case['reply'][k] for k in ('id', 'status', 'last_active_at', 'expires_at')}
    return [sends, result]


def verify(data):
    assert len(CASES) == len({c['name'] for c in CASES}) == 56 and set(data) == set(TAGS)
    with (BETA/'sdk.csv').open() as f:
        index = {(r['sdk'], r['method'], r['target']): r for r in csv.DictReader(f)}
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(['sdk', 'original_method', 'original_target', 'observed_access', 'get_target',
                     'pairs', 'visible', 'pending', 'activity', 'reject', 'unknown'])
    for tag in TAGS:
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        assert data[tag]['version'] == tag.partition('-')[2]
        if tag.startswith('node-'):
            pagination(data[tag])
        for mode in modes:
            records = data[tag][mode]
            assert records.keys() == {c['name'] for c in CASES}
            for c in CASES:
                assert records[c['name']] == expected(c), (tag, mode, c['name'], records[c['name']])
        for key, (method, target, get) in ROUTES.items():
            prior = index[tag, method, target]
            generic = key == 'delete' and tag in ('python-2.8.1', 'python-2.33.0', 'node-6.34.0')
            assert prior['observed_access'] == ('sdk_delete' if generic else 'resource')
            assert prior['single_attempt_only'] == 'yes' and index[tag, 'GET', get]['declaration'] == 'exact_success'
            part = [c for c in CASES if c['group'] == key]
            totals = [sum(c['result'] in kinds for c in part)*len(modes) for kinds in
                      [('visible',), ('queued', 'in_progress'), ('activity',), ('reject',), ('unknown',)]]
            assert sum(totals) == len(part)*len(modes)
            writer.writerow([tag, method, target, prior['observed_access'], get, sum(totals), *totals])
    print('560 write/GET pairs, 20 visible, 20 pending, 90 activity, 290 rejected, 140 unknown')
    print('16 Node page pairs, including 12 second sends and two unwanted reads prevented')
    return stream.getvalue().encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--source', type=Path, default=HERE.parents[2])
    parser.add_argument('--old', type=Path)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if args.save and not (args.sdk and args.old):
        parser.error('Saving requires actual execution with both source versions')
    observed, table, files = (HERE/name for name in ('observed.json.gz', 'checks.csv', 'helpers.json'))
    pins = helpers(args.source)
    records = (collect(json.loads(args.sdk.read_bytes()), args.source.resolve(), args.old) if args.sdk else
               saved(observed))
    matrix = verify(records)
    if args.save:
        outputs = {observed: gzip.compress(json.dumps(records, separators=(',', ':')).encode(), mtime=0),
                   table: matrix, files: (json.dumps(pins, indent=2) + '\n').encode()}
        for path, payload in outputs.items():
            with path.open('xb') as f:
                f.write(payload)
    else:
        assert matrix == table.read_bytes()
        assert pins == json.loads(files.read_bytes())
        assert records == saved(observed)
