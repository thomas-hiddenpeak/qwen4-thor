"""Check package deltas, original evidence references and the migration preview."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-runtime-safety-release-20261215/registration'


def read(name):
    path = HERE / name
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def identity(inputs):
    return hashlib.sha256(''.join(f'{p}:{h}\n' for p, h in sorted(inputs.items())).encode()).hexdigest()


def missing(review):
    return {p for p, r in review['source_delta']['inputs'].items() if not r['references_at_level']}


tip = (HERE / 'frozen.txt').read_text().strip()
initial = read('initial.json.gz')
review = read('review.json.gz')
dist = read('distribution.json.gz')
pair = read('pair.json')
preview = read('preview.json')
inputs = read('sources.json.gz')
packages = read(ISSUED / 'packages.json')
parent = read(ISSUED / 'distribution-plan.json')
queue = read(ROOT / 'docs/serve-master-goals-v2.json')['execution_queue']
assert tip == review['source_commit'] == pair['source_commit'] == dist['source_commit']
assert review['source_delta']['base_commit'] == parent['source_commit'] == pair['previous']
assert len(initial['groups']) == len(review['groups']) == 4
assert len(missing(initial)) == 13 and not missing(review)
assert sorted(queue['next_integrated_release']['evidence_supplements']) == review['supplements']
records = review['receipts']
assert len(records) == 13 and sum(r['artifacts'] for r in records.values()) == 162
assert not any(r['changed_artifacts'] for r in records.values())
assert sum(not r['changed_inputs'] for r in records.values()) == 3
assert not any(g['without_level_reference'] for g in review['impact']['groups'])
delta = review['source_delta']['inputs']
assert Counter(r['level'] for r in delta.values()) == {1: 27, 2: 21}
assert sum(bool(r['unchanged_at_level']) for r in delta.values()) == 14
for path, row in delta.items():
    assert sha(path) == row['after']['sha256']
    assert all(records[p]['level'] >= row['level'] and path not in records[p]['changed_inputs']
               for p in row['references_at_level'])
    assert set(row['unchanged_at_level']) == {
        p for p in row['references_at_level'] if not records[p]['changed_inputs']}
assert len(inputs) == preview['source_count'] == 1152 and preview['mode'] == 'incremental'
updates = preview['changes']
retained = preview['retained_fallback_inputs']
assert len(updates) == 13 and all(p.startswith('src/server/mcp_provider') for p in updates)
assert all(inputs[k] == v for k, v in updates.items())
assert set(retained) == {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h',
                         'src/server/eval_runs.cpp'}
assert not set(retained).intersection(updates)
prior = inputs | {k:delta[k]['before']['sha256'] for k in updates}
assert not pair['candidate_packages_built'] and not pair['device_registration_changed']
assert pair['migration_grants'] == pair['model_starts'] == 0
assert dist['publication_revision'] == 784 and dist['live_workers'] == parent['live_workers']
assert set(pair['roles']) == set(packages) == set(dist['roles']) == {'primary', 'fallback'}
for role, package in packages.items():
    observed = pair['roles'][role]
    planned = dist['roles'][role]
    assert planned['manifest'] == observed['manifest'] == package['manifest_sha256']
    assert len(planned['files']) == observed['member_count'] == 203
    assert len(planned['changes']) == 7
    assert planned['files'] | planned['changes'] == parent['roles'][role]['files']
    assert len(observed['schemas']) == 11
    assert all(s['registered'] == s['candidate'] and not s['changed']
               for s in observed['schemas'].values())
    assert observed['binary'] == observed['media']['engine'] == package['binary']
    assert observed['media']['files'] == dist['live_workers']['files']
    assert observed['media']['record_sha256'] == dist['live_workers']['sha256']
    for member, original in planned['changes'].items():
        path = member.removeprefix('engine/').split('/', 1)[1]
        assert delta[path]['before']['sha256'] == original
        assert delta[path]['after']['sha256'] == planned['files'][member]
    extras = retained if role == 'fallback' else {}
    old = preview['bindings']['previous'][role]
    new = preview['bindings']['candidate'][role]
    assert old['protocol_sha256'] == package['protocol'] == identity(prior | extras)
    assert new == dict(old, protocol_sha256=identity(inputs | extras))
assert dist['roles']['primary']['changes'] == dist['roles']['fallback']['changes']
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert preview['registry_sha256'] == sha('tools/project_tasks/compatible_protocols.json')
directions = {(group + '/' + source, 'candidate/' + target)
              for group in preview['bindings'] for source in packages for target in packages
              if group == 'previous' or source != target}
assert len(preview['transitions']) == len(directions) == 6
for row in preview['transitions']:
    directions.remove((row['source'], row['target']))
    assert row['status'] == 'needs_review' and row['reason'] == 'protocol_unsupported'
print('4 groups, 48 traceable inputs, 2 installed roles, 6 transitions pending, no release')
