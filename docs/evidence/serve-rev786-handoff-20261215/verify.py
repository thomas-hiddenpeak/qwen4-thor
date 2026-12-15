"""Replay the scoped file checks and verify the read-only package preview."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-reader-provider-release-20261215'
REG = BASE / 'registration'
CHANGED = {'docs/serve-master-goals-v2.json', 'tools/ci/release_conditions.py',
           'tools/ci/test_release_conditions.py'}


def read(file):
    path = HERE / file
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def sha(file):
    return hashlib.sha256((ROOT / file).read_bytes()).hexdigest()


def identity(files):
    text = ''.join(f'{k}:{v}\n' for k, v in sorted(files.items()))
    return hashlib.sha256(text.encode()).hexdigest()


def check_records():
    log = (HERE / 'unit.log').read_text()
    assert log.count(' ... ok\n') == 25 and 'Ran 25 tests in ' in log and log.endswith('OK\n')
    assert "No module named 'tools'" in (HERE / 'import-error.log').read_text()
    before, current = read('before.json'), read('current.json')
    runner = runpy.run_path(str(HERE / 'replay.py'))
    assert current == runner['replay']()
    assert before.keys() == current.keys() and set(before.values()) == {'accepted'}
    assert {k for k, v in current.items() if v == 'accepted'} == {'control'}
    assert Counter(k.split('/')[0] for k in current) == {
        'control': 1, 'stale': 16, 'missing': 16, 'plan': 16, 'unclaimed': 8, 'omitted': 8}
    assert read('matched-786.json') == dict(read(REG / 'condition-match.json'), issued_revision=786)
    old = runner['OLD']
    previous = HERE.parent / 'serve-inference-contract-release-20261214'
    result = runner['audit'].match(read(old / 'registration/condition-baseline.json'),
                                   read(previous / 'issued.json'), old / 'registration',
                                   issued=read(old / 'issued.json'))
    assert len(result['groups']) == 12 and result['issued_revision'] == 784


def check_inputs(queue):
    review = read('review.json.gz')
    delta = review['source_delta']['inputs']
    records = review['receipts']
    assert [len(group['receipts']) for group in review['groups']] == [4, 2]
    assert [g['condition'] for g in review['groups']] == [
        row['condition'] for row in queue['conditional_deployment_blockers']]
    assert set(queue['next_integrated_release']['evidence_supplements']) == {
        *review['supplements'], str(HERE.relative_to(ROOT) / 'change-validation.json')}
    assert len(records) == 10 and sum(r['artifacts'] for r in records.values()) == 150
    assert not any(r['changed_artifacts'] for r in records.values())
    assert sum(not r['changed_inputs'] for r in records.values()) == 4
    assert all(sha(p) == r['sha256'] for p, r in records.items())
    assert Counter(r['level'] for r in delta.values()) == {1: 10, 2: 19}
    assert {p for p, r in delta.items() if not r['references_at_level']} == CHANGED
    assert sum(bool(r['unchanged_at_level']) for r in delta.values()) == 23
    for path, row in delta.items():
        if path not in CHANGED:
            assert sha(path) == row['after']['sha256']
        assert all(records[p]['level'] >= row['level'] and path not in records[p]['changed_inputs']
                   for p in row['references_at_level'])
    return review


def check_pair(review):
    packages, parent = read(REG / 'packages.json'), read(REG / 'distribution-plan.json')
    pair, dist = read('pair.json'), read('distribution.json.gz')
    preview, files = read('preview.json'), read('sources.json.gz')
    delta = review['source_delta']['inputs']
    assert pair['source_commit'] == review['source_commit'] == dist['source_commit']
    assert pair['previous'] == review['source_delta']['base_commit'] == parent['source_commit']
    assert not pair['candidate_packages_built'] and not pair['device_registration_changed']
    assert pair['model_starts'] == pair['migration_grants'] == preview['needs_review'] == 0
    assert dist['publication_revision'] == 786 and dist['live_workers'] == parent['live_workers']
    assert set(packages) == set(dist['roles']) == set(pair['roles']) == {'primary', 'fallback'}
    assert len(files) == preview['source_count'] == 1152 and preview['changes'] == {}
    assert not preview['candidate_packages_verified'] and preview['mode'] == 'incremental'
    assert preview['registry_sha256'] == sha('tools/project_tasks/compatible_protocols.json')
    retained = preview['retained_fallback_inputs']
    assert set(retained) == {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h',
                             'src/server/eval_runs.cpp'}
    assert preview['bindings']['candidate'] == preview['bindings']['previous']
    directions = {(label + '/' + src, 'candidate/' + dst)
                  for label in ('previous', 'candidate') for src in packages for dst in packages
                  if label == 'previous' or src != dst}
    assert len(preview['transitions']) == len(directions) == 6
    for row in preview['transitions']:
        directions.remove((row['source'], row['target']))
        if row['source'].split('/')[1] == row['target'].split('/')[1]:
            assert row['status'] == 'unchanged'
        else:
            assert row['status'] == 'reviewed' and row['archive_sha256'] == sha(row['evidence'])
    for role, package in packages.items():
        observed, planned = pair['roles'][role], dist['roles'][role]
        assert planned['manifest'] == observed['manifest'] == package['manifest_sha256']
        assert planned['manifest'] == preview['manifests']['previous'][role]
        assert len(planned['files']) == observed['member_count'] == 203
        assert len(planned['changes']) == 9 and len(observed['schemas']) == 11
        assert planned['files'] | planned['changes'] == parent['roles'][role]['files']
        assert all(v['registered'] == v['candidate'] == sha(k) and not v['changed']
                   for k, v in observed['schemas'].items())
        assert observed['binary'] == observed['media']['engine'] == package['binary']
        assert observed['media']['files'] == dist['live_workers']['files']
        assert observed['media']['record_sha256'] == dist['live_workers']['sha256']
        for member, old in planned['changes'].items():
            path = member.removeprefix('engine/').split('/', 1)[1]
            assert old == delta[path]['before']['sha256'] != planned['files'][member]
            assert delta[path]['after']['sha256'] == planned['files'][member]
        inputs = files | retained if role == 'fallback' else files
        assert preview['bindings']['candidate'][role]['protocol_sha256'] == package['protocol']
        assert identity(inputs) == package['protocol']


def check_clients():
    policy = read(HERE.parent / 'serve-response-terminal-20261215/policy.json')
    for kind, accepted, total in [('directory', 10, 33), ('result', 15, 40)]:
        previous = read(HERE.parent / f'serve-response-mcp-{kind}-20261215/current.json')
        current = read(kind + '.json')
        assert previous['readers'] != current['readers'] == policy['readers']
        assert current == dict(previous, readers=policy['readers'])
        for name, value in current['readers'].items():
            assert sha('tools/serve_responses/' + name) == value
        assert len(current['results']) == 6
        for results in current['results'].values():
            assert len(results) == total and sum(v[0] for v in results.values()) == accepted


if __name__ == '__main__':
    check_records()
    check_clients()
    queue = read(ROOT / 'docs/serve-master-goals-v2.json')['execution_queue']
    assert queue['registered_baseline'] == 786
    check_pair(check_inputs(queue))
    print('Checked rev784/786, 64 rejected record changes, two SDK replays and the rev786 preview.')
