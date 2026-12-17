"""Check the Evals pagination observations and their pinned package inputs."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-eval-pass-threshold-20261217'
PYTHON = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
NODE = {'node-6.34.0', 'node-7.47.0'}


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def check_suite(before, current):
    assert before.keys() == current.keys() == PYTHON | {
        sdk + '-test_eval_' + name + '.mjs'
        for sdk in NODE for name in ('pages', 'required_fields')}
    refused = 0
    for key, result in current.items():
        old = before[key]
        assert result['exit'] == 0
        if key in PYTHON:
            assert old['exit'] == 1
            assert old['output'].strip().endswith('FAILED (failures=36)')
            assert old['output'].count('not raised') == 36
            refused += 36
            assert 'Ran 11 tests' in result['output'] and result['output'].strip().endswith('OK')
            continue
        node = json.loads(result['output'])
        assert key.startswith('node-' + node['version'] + '-')
        if 'required_fields' in key:
            assert old == result
            assert node['source_responses'] == 175 and node['distinct_bodies'] == 99
            continue
        assert old['exit'] == 1
        missed = {line[5:].rstrip("',") for line in old['output'].splitlines()
                  if line.startswith("+   '")}
        assert len(missed) == 17
        assert {'wrong initial run', 'after in middle', 'earlier page',
                'same ID new index', 'same index new ID', 'wrong next eval'} <= missed
        refused += len(missed)
        assert node['identity_scenarios'] == 20 and node['independent_iterators'] == 2
        assert node['explicit_scope'] and node['bound_run_requests'] and node['repeated_cursor']
        assert node['verified_pages'] == 2 and node['foreign_status'] == 404
    assert refused == 178


def check_bundle():
    bundle = read(HERE / 'standalone.json')
    assert len(bundle['files']) == 5 and 'LICENSE' in bundle['files']
    files = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in bundle['files']}
    assert files == bundle['files']
    assert (HERE / 'client-files.sha256').read_text() == ''.join(
        f'{files[name]}  {name}\n' for name in sorted(files) if name != 'LICENSE')
    earlier = read(PRIOR / 'readers.json.gz')
    assert earlier['standalone']['sha256'] != bundle['sha256']
    assert earlier['standalone']['files'].keys() == files.keys()
    assert bundle['sha256'] in (HERE / 'README.md').read_text()
    replay = read(HERE / 'archive-sdk.json.gz')
    for name, pin in replay['clients'].items():
        assert files['tools/serve_responses/' + name] == pin
    assert replay['results'] == earlier['archive-sdk']['results']
    cases = runpy.run_path(str(PRIOR / 'readers.py'))['variants']()
    expected = {label: valid for label, _, valid, _ in cases}
    assert replay['expected'] == expected and len(expected) == 38 and sum(expected.values()) == 18
    assert replay['results'].keys() == PYTHON | NODE
    for key, result in replay['results'].items():
        assert result['version'] == key.split('-')[1]
        assert result['requests'] == len(expected) and result['accepted'] == expected
    types = read(HERE / 'typescript.json')
    assert types.keys() == NODE
    for check in types.values():
        assert check['exit'] == 0 and not check['output'] and check['version'] == 'Version 5.9.3'
        assert {'--strict', '--noEmit', 'test_eval_types.mts'} <= set(check['flags'])


if __name__ == '__main__':
    check_suite(read(HERE / 'old-suites.json.gz'), read(HERE / 'reader-suites.json'))
    check_bundle()
    print('Evals L1: 178 false accepts fixed, 6 SDKs, 228 preserved decisions, 2 TS contracts')
