"""Compare actual SDK paths for tool discovery in interrupted responses."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-shell-receipt-ownership-20261220'
BASE = runpy.run_path(str(PRIOR / 'verify.py'))
TAGS = BASE['TAGS']
PREVIOUS = HERE.parent / 'serve-appended-actions-20261220'
fixtures = runpy.run_path(str(HERE / 'cases.py'))['fixtures']


def collect(sdk, directory):
    data = json.dumps(fixtures())
    results = {}
    for version, stage in (('old', PREVIOUS), ('new', HERE)):
        root = directory / version
        proof = json.loads((stage / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        results[version] = {}
        for tag in TAGS:
            cmd = ([sdk[tag], '-IB', PRIOR / 'read.py', root] if tag.startswith('python-')
                   else ['node', PRIOR / 'read.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            results[version][tag] = row
    return results


def verify(results):
    prior = json.loads((PREVIOUS / 'readback.json').read_bytes())
    proof = json.loads((HERE / 'readback.json').read_bytes())
    assert proof['previous_archive_sha256'] == prior['final_archive_sha256']
    assert prior['files'].keys() == proof['files'].keys() and len(proof['files']) == 8
    assert {p for p, digest in proof['files'].items() if prior['files'][p] != digest} == set(proof['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    assert len(cases) == 160 and sum(c['old'] != c['new'] for c in cases.values()) == 72
    assert sum(c['beta'] for c in cases.values()) == 10
    assert set(results) == {'old', 'new'}
    for version, clients in results.items():
        assert set(clients) == set(TAGS)
        for tag, modes in clients.items():
            expected_modes = {'sync', 'asynchronous'} if tag.startswith('python-') else {'node'}
            assert set(modes) == expected_modes
            for mode, records in modes.items():
                assert records.keys() == cases.keys()
                for key, row in records.items():
                    c = cases[key]
                    path = c['mode']
                    state = c[version]
                    terminal = path in ('numeric', 'stream') and state != 'rejected'
                    position = None if path == 'get' else c['after'] if path == 'numeric' else 1
                    reads = [True, False] if path == 'lookup' else [path != 'get']
                    expected = [reads, state, terminal, c['last'] if terminal else position]
                    assert row == expected, (version, tag, mode, key, row, expected)
    print('1600 pairs, 720 corrected, 880 preserved, 100 beta, 510 same-ID lookups per reader')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not args.sdk and (args.directory or args.output):
        parser.error('Supply --sdk to collect observations')
    if args.sdk:
        if not args.directory:
            parser.error('Supply extracted reader directories')
        results = collect(json.loads(args.sdk.read_bytes()), args.directory)
        verify(results)
        if args.output:
            with args.output.open('xb') as target:
                target.write(gzip.compress(json.dumps(results, separators=(',', ':')).encode(), mtime=0))
        else:
            assert results == json.loads(gzip.decompress((HERE / 'observed.json.gz').read_bytes()))
    else:
        verify(json.loads(gzip.decompress((HERE / 'observed.json.gz').read_bytes())))
