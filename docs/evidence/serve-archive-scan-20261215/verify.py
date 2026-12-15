"""Check the retained four-registration Thor scan without accessing the device."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def test_results(log):
    return {key: result for key, result in re.findall(
        r'^test_\w+ \((tools\.serve_recovery\.\S+)\) \.\.\. (\w+)$', log, re.M)}


def verify(root, candidate, prior):
    device = read(HERE / 'thor.json')
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert not device['active_state_used'] and not device['model_actions']
    meta = read(HERE / 'source-data.json')
    assert meta['before'] == sha(prior) and meta['after'] == sha(candidate)
    assert meta['before'] in candidate.read_text() and meta['before'] != meta['after']
    assert [r['revision'] for r in meta['records']] == list(range(300, 304))
    manifests = set()
    for row in meta['records']:
        record = read(root / 'docs/evidence' / row['source'] / 'issued.json')
        pool = record['maintenance']['pools']['versions']
        assert pool['unchanged_bytes_and_inodes'] and pool['archived'] == [row['cycle']]
        assert pool['sha256'] == row['plan']
        assert all(re.fullmatch('[0-9a-f]{64}', row[k]) for k in ('input', 'receipt'))
        assert set(row['role_manifests']) == {'primary', 'fallback'}
        manifests.update(row['role_manifests'].values())
    assert len(manifests) == 8
    before, after = (read(HERE / (label + '.json')) for label in ('before', 'after'))
    for name, result in (('before', before), ('after', after)):
        assert result['scan'] == name and result['source'] == meta[name]
        assert result['registers'] == sha(HERE / 'source-data.json')
        assert result['files_unchanged'] and result['scope_closed']
        assert result['returned_original_values'] and result['model_actions'] == 0
        assert set(result['results']) == {r['cycle'] for r in meta['records']}
        rows = result['traversals']
        assert sorted(i['revision'] for i in rows) == [300, 301, 302, 303]
        assert all(row['counts']['package'] == row['counts']['program_binding'] == 3
                   and row['counts']['capacity'] == 6 for row in rows)
        assert 0 < sum(i['seconds'] for i in rows) <= result['seconds'] + .01
        for key, count in result['counts'].items():
            assert count == sum(i['counts'].get(key, 0) for i in rows)
    assert before['results'] == after['results']
    assert [r['revision'] for r in before['traversals']] == [r['revision'] for r in after['traversals']]
    assert before['counts']['history'] == 1284 and after['counts']['history'] == 324
    assert after['traversals'][0]['counts'] == before['traversals'][0]['counts']
    assert after['traversals'][-1]['counts']['history'] == 4
    first = (HERE / 'initial.log').read_text()
    terminal = (HERE / 'isolated.log').read_text()
    original = test_results(first)
    rerun = test_results(terminal)
    assert len(original) == 35 and list(original.values()).count('ok') == 15
    assert first.count('BlockingIOError: [Errno 11]') == 20
    assert len(rerun) == 20 and set(rerun) == {key for key, status in original.items() if status == 'ERROR'}
    assert all(status == 'ok' for status in rerun.values()) and terminal.rstrip().endswith('OK')
    print('Matched four archived versions, eight manifests, 12 bindings, 24 capacity checks and 35 CPU tests.')


def verify_comparison(root, source, base, integrated):
    before, narrow, after = [read(HERE / ('pair-' + name + '.json'))
                             for name in ('before', 'after', 'paired')]
    assert before['source'] == base and after['source'] == sha(source / 'deployment.py')
    assert before['inputs'] == narrow['inputs'] == after['inputs']
    assert before['results'] == narrow['results'] == after['results']
    seals = [read(root / 'docs/evidence' / name / 'registration/packages.json')['primary']
             for name in ('serve-runtime-safety-release-20261215',
                          'serve-reader-provider-release-20261215')]
    assert seals[0]['manifest_sha256'] == seals[1]['parent']
    for value, count in ((before, 1316), (narrow, 988), (after, 330)):
        assert value['model_actions'] == 0 and value['files_unchanged'] and value['scope_closed']
        assert value['accepted'] and value['seconds'] > 0
        assert value['counts']['history'] == count
        assert value['counts']['capacity'] == 4 and value['counts']['program_binding'] == 2
        for package, row in zip(seals, value['details'], strict=True):
            key = row['manifest']
            assert package['manifest_sha256'] == key == value['inputs'][key]['manifest.json']
            assert package['binary'] == value['inputs'][key]['engine/q4t']
            assert row['counts']['program_binding'] == 1 and row['counts']['capacity'] == 2
    assert after['counts']['current_observation'] == 8 and after['counts']['migration_review'] == 2
    assert after['details'][1]['counts']['history'] == 2
    assert integrated['fixture'] == read(HERE / 'source-data.json')['before'] + '.py.txt'
    assert len(integrated['changed']) == 4
    state = read(HERE / 'legacy-default.json')
    original = read(HERE / 'origin.json')
    snapshot = source / 'testdata/deployment-store-153aa795e.py.txt'
    assert original['legacy_source'] == sha(snapshot) == state['store']
    assert state['before'] == integrated['changed']['test_deployment.py']
    for key, pin in integrated['changed'].items():
        assert sha(source / key) == (state['after'] if key == 'test_deployment.py' else pin)
    assert (HERE / 'legacy-default.log').read_text().rstrip().endswith('OK')
    rejection = (HERE / 'legacy-negative.log').read_text()
    assert 'AssertionError:' in rejection and state['store'] in rejection
    assert 'modified store executed' not in rejection
    assert state['loaded_from_verified_bytes'] and state['initial_loader'] != state['after']
    case = ('tools.serve_recovery.test_deployment.DeploymentTests.'
            'test_actual_retained_legacy_store_cannot_grant_after_upgrade')
    for label in ('pinned-default', 'pinned-source'):
        text = (HERE / (label + '.log')).read_text()
        assert test_results(text) == {case: 'ok'} and text.rstrip().endswith('OK')
    rejected = (HERE / 'pinned-negative.log').read_text()
    assert case in rejected and 'AssertionError:' in rejected and state['store'] in rejected
    assert 'modified store executed' not in rejected
    first = (HERE / 'targets-01.log').read_text()
    assert 'OK (skipped=1)' in first and 'requires explicitly pinned pre-deployment store source' in first
    initial = (HERE / 'integration-01.log').read_text()
    assert initial.count('FileNotFoundError:') == 4 and 'config-1.json' in initial
    for name, expected in (('targets-02', 1), ('targets-03', 29), ('integration-02', 4)):
        text = (HERE / (name + '.log')).read_text()
        result = test_results(text)
        assert len(result) == expected and set(result.values()) == {'ok'} and text.rstrip().endswith('OK')
    print('Both sealed deployment checks and current migration assertions passed, including 29 tests and four combined cases.')


if __name__ == '__main__':
    tools = ROOT / 'tools/serve_recovery'
    previous = read(HERE / 'source-data.json')['before'] + '.py.txt'
    verify(ROOT, tools / 'version_archive.py', tools / 'testdata/archive_sources' / previous)
    verify_comparison(ROOT, tools, read(HERE / 'origin.json')['deployment'], read(HERE / 'integration-source.json'))
