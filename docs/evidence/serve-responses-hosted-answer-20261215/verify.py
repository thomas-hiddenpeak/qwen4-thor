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
    rows = {'mcp-approval-json': [True, None], 'mcp-approved-json': [True, None],
            'mcp-approved-no-answer-json': [stage != 'current', None]}
    for prefix, end, start, hold in [
            ('file-hidden-', 80, 7, 1), ('mcp-native-tunnel-', 74, 30, 5)]:
        rows[prefix + 'json'] = [True, None]
        rows[prefix + 'no-answer-json'] = [stage != 'current', None]
        for mode, error_cursor in [('lookup', 1), ('stream', hold),
                                   ('suffix', start-1), ('inside', start-3)]:
            rows[prefix + 'ok-' + mode] = [True, 1 if mode == 'lookup' else end]
            rows[prefix + 'no-answer-' + mode] = (
                [False, error_cursor] if stage == 'current' else
                [True, 1 if mode == 'lookup' else start])
    return rows


def check():
    prior = load('../serve-responses-action-reader-20261215/plan.json')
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
            assert len(cases) == 23 and cases == target, (version, stage)
    for role, bundle in plan['roles'].items():
        old = prior['roles'][role]
        assert old['manifest'] == bundle['manifest'] == registration[role]['manifest_sha256']
        assert old['release'] == bundle['release'] and old['files'].keys() == bundle['files'].keys()
        changed = {k for k, v in bundle['files'].items() if old['files'][k] != v}
        assert changed == {'engine/clients/tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs')}
        for name, digest in readers['current']['readers'].items():
            rel = 'tools/serve_responses/' + name
            path = 'engine/clients/' + rel
            assert registration[role]['client_files'][rel] == readers['registered']['readers'][name]
            assert old['files'][path] == readers['before']['readers'][name]
            assert bundle['files'][path] == digest == hashlib.sha256((root / rel).read_bytes()).hexdigest()
            assert bundle['changes'][path] == registration[role]['client_files'][rel]
    pylog = (d / 'python.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in pylog) == 73 and pylog[-1] == 'OK'
    node = (d / 'node.log').read_text().splitlines()
    assert all('ℹ ' + item in node for item in ('pass 69', 'skipped 0', 'fail 0'))
    print('Structured hosted answers verified across 6 SDKs, 23 cases, 3 versions and both package plans')


if __name__ == '__main__':
    check()
