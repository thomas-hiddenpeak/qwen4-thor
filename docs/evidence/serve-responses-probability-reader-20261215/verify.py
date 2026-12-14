"""Check six SDK decisions, cursor positions and exact distribution inputs."""
import hashlib
import json
from pathlib import Path

d = Path(__file__).resolve().parent
root = d.parents[2]
sdks = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}


def load(file):
    return json.loads((d / file).read_bytes())


def expected(stage):
    # An accepted terminal commits sequence 9. A lookup only commits the
    # prefix preceding the first unverified event. JSON has no stream cursor.
    rows = {}
    for name in ('create', 'get', 'repeated-include', 'top-only-create', 'redacted'):
        rows[name] = [True, None]
    for name in ('replay', 'resume-second', 'resume-done', 'resume-item', 'resume-terminal'):
        rows[name] = [True, 9]
    rows.update({'prefix-lookup': [True, 1], 'middle-lookup': [True, 4]})
    old = stage != 'current'
    for name in ('hidden-create', 'missing-get', 'visible-redacted', 'different-count',
                 'unrequested', 'positive', 'byte', 'invalid-candidate',
                 'candidate-byte', 'extra-candidate'):
        rows[name] = [old, None]
    for name in ('delta-score', 'positive-delta', 'suffix-token', 'suffix-candidate',
                 'done-score', 'part-bytes', 'item-bytes', 'terminal-bytes',
                 'terminal-score', 'empty-4', 'empty-6'):
        hold = 4 if name.startswith('suffix-') else 7 if name == 'item-bytes' else 1
        rows[name] = [old, 9 if old else hold]
    rows.update({'prefix-drift': [old, 1], 'lookup-hidden': [old, 1]})
    return rows


def check():
    from runpy import run_path
    matrix = run_path(str(d / 'replay.py'))['cases']()
    reference = expected('current')
    assert {k: v['valid'] for k, v in matrix.items()} == {k: v[0] for k, v in reference.items()}
    assert (d / 'tsc.log').read_text().strip() == 'Version 5.9.3'
    prior = load('../serve-responses-hosted-answer-20261215/plan.json')
    plan = load('plan.json')
    registration = load('../serve-inference-contract-release-20261214/registration/packages.json')
    assert plan['publication_revision'] == prior['publication_revision'] == 782
    assert plan['format'] == prior['format'] == 'q4t-incremental-distribution-v2'
    assert set(plan['roles']) == set(prior['roles']) == {'primary', 'fallback'}
    readers = {stage: load(stage + '.json') for stage in ('registered', 'before', 'current')}
    valid = {k for k, v in expected('current').items() if v[0]}
    assert len(valid) == 12
    for stage, data in readers.items():
        assert set(data['valid']) == valid and set(data['results']) == sdks
        target = expected(stage)
        for version, cases in data['results'].items():
            assert len(cases) == 35 and cases == target, (version, stage)
    for role, bundle in plan['roles'].items():
        old = prior['roles'][role]
        assert old['manifest'] == bundle['manifest'] == registration[role]['manifest_sha256']
        assert old['release'] == bundle['release'] and old['files'].keys() == bundle['files'].keys()
        changed = {k for k, v in bundle['files'].items() if old['files'][k] != v}
        assert changed == {'engine/clients/tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs', 'd.mts')}
        for name, digest in readers['current']['readers'].items():
            rel = 'tools/serve_responses/' + name
            path = 'engine/clients/' + rel
            assert registration[role]['client_files'][rel] == readers['registered']['readers'][name]
            assert old['files'][path] == readers['before']['readers'][name]
            assert bundle['files'][path] == digest == hashlib.sha256((root / rel).read_bytes()).hexdigest()
            assert bundle['changes'][path] == registration[role]['client_files'][rel]
    pylog = (d / 'python.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in pylog) == 77 and pylog[-1] == 'OK'
    node = (d / 'node.log').read_text().splitlines()
    assert all('ℹ ' + item in node for item in ('pass 73', 'skipped 0', 'fail 0'))
    print('Responses logprobs verified across 6 SDKs, 35 cases, 3 versions and both package plans')


if __name__ == '__main__':
    check()
