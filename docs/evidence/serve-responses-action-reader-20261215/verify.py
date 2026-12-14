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
    rows = {}
    fixed = stage == 'current'
    for label, start, end, hold in [('patch', 27, 35, 23), ('local', 88, 96, 84)]:
        def add(name, ok, seq=None):
            rows[label + '-' + name] = [ok or not fixed, seq]
        add('stored', True)
        add('stream', True, end)
        add('lookup', True, 1)
        for n in (start - 1, start, end - 2, end - 1):
            add('resume-' + str(n), True, end)
        for name in ('start', 'done', 'terminal'):
            add(name + '-mismatch', False, hold if fixed else end)
        add('lookup-mismatch', False, hold)
        add('wrong-done-id', False, end - 2 if fixed else end)
        for name in ('none', 'swapped-selector', 'unlisted', 'missing-required'):
            add(name, False)
        for name in ('bad-payload', 'unfinished', 'duplicate', 'caller'):
            add(name, False)
            add(name + '-get', False, 1)
            add(name + '-suffix', False, end - 1 if fixed else end)
    rows['program-stored'] = [True, None]
    for name in ('orphan', 'direct-only', 'bad-payload', 'unfinished', 'duplicate', 'caller'):
        ok = not fixed and (stage == 'registered' or name != 'caller')
        rows['program-' + name] = [ok, None]
    return rows


def check():
    prior = load('../serve-responses-structured-reader-20261215/plan.json')
    plan = load('plan.json')
    registration = load('../serve-inference-contract-release-20261214/registration/packages.json')
    assert plan['publication_revision'] == prior['publication_revision'] == 782
    assert plan['format'] == prior['format'] == 'q4t-incremental-distribution-v2'
    assert set(plan['roles']) == set(prior['roles']) == {'primary', 'fallback'}
    readers = {stage: load(stage + '.json') for stage in ('registered', 'before', 'current')}
    valid = {k for k, v in expected('current').items() if v[0]}
    assert len(valid) == 15
    for stage, data in readers.items():
        assert set(data['valid']) == valid and set(data['results']) == sdks
        target = expected(stage)
        for version, cases in data['results'].items():
            assert len(cases) == 63 and cases == target, (version, stage)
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
    assert 'FAILED (errors=1)' in (d / 'first-python.log').read_text()
    pylog = (d / 'python.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in pylog) == 72 and pylog[-1] == 'OK'
    node = (d / 'node.log').read_text().splitlines()
    assert all('ℹ ' + item in node for item in ('pass 68', 'skipped 0', 'fail 0'))
    print('Responses client actions verified across 6 SDKs, 63 cases, 3 versions and both package plans')


if __name__ == '__main__':
    check()
