"""Replay the read-only comparison without Git history, an SDK, or a device."""
from functools import cache
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freeze import (HERE, ISSUED, ROLES, ROOT, SCORE, evidence, preflight, protocol,
                    read, reference_paths, registered)

plan = read(HERE/'distribution-plan.json')
impact = read(HERE/'impact.json')
result = read(HERE/'freeze.json')
old = read(ISSUED/'registration/distribution-plan.json')
initial = read(ISSUED/'distribution-plan.json')
packages = read(ISSUED/'registration/packages.json')
pub = read(ISSUED/'issued.json')['publication']
commit = (HERE/'base.txt').read_text().strip()
assert result['source_commit'] == impact['source_commit'] == plan['source_commit'] == commit
assert result['revision'] == plan['publication_revision'] == pub['publication_revision'] == 782
assert result['issued'] is False and result['model_starts'] == 0
assert set(result['roles']) == set(plan['roles']) == set(ROLES)
assert result['previous_distribution_source'] == old['source_commit']
assert result['native_baseline'] == initial['source_commit']
assert (HERE/'unit.log').read_text().endswith('\nOK\n')
assert 'Ran 8 tests' in (HERE/'unit.log').read_text()


@cache
def digest(name):
    path = ROOT/evidence.safe_path(name)
    assert path == path.resolve(strict=True) and path.is_file()
    return sha256(path.read_bytes()).hexdigest()


queue = read(ROOT/evidence.GOALS)['execution_queue']['conditional_deployment_blockers']
assert len(queue) == 11
assert impact['groups'] == [
    dict(condition=g['condition'], receipts=sorted(set(evidence.receipts(g)))) for g in queue]
references = {p for g in impact['groups'] for p in g['receipts']}
extra = set(impact['supplements'])
assert len(references) == 26 and len(extra) == 1
assert references | extra == impact['receipts'].keys()
changed = set()
counts = [0, 0]
for path, row in impact['receipts'].items():
    assert digest(path) == row['sha256']
    receipt = read(ROOT/path)
    assert row['level'] == receipt['level']
    assert len(receipt['inputs']) == row['inputs']
    assert len(receipt['artifacts']) == row['artifacts']
    counts[0] += row['inputs']
    counts[1] += row['artifacts']
    assert not row['changed_artifacts']
    assert all(digest(k) == v for k, v in receipt['artifacts'].items())
    # The queue gains a reference to this comparison in its own review.
    delta = sorted(k for k, v in receipt['inputs'].items()
                   if (result['frozen_goals'] if k == evidence.GOALS else digest(k)) != v)
    assert delta == row['changed_inputs']
    changed.update(delta)
assert counts == [1009, 374] and len(changed) == 49
assert sum(not r['changed_inputs'] for r in impact['receipts'].values()) == 1
pins = {k: result['frozen_goals'] if k == evidence.GOALS else digest(k) for k in changed}
links = reference_paths(impact, pins)
assert links == impact['current_input_references'] and all(links.values())
assert {k for k, v in links.items() if not references.intersection(v)} == {
    'tools/serve_protocol/build_probe.py', 'tools/serve_legacy_tools/test_acceptance.py'}

native = {role: registered(role) for role in ROLES}
assert native['primary'].keys() == native['fallback'].keys()
assert {k for k, v in native['primary'].items() if native['fallback'][k] != v} == SCORE
assert result['retained_role_differences'] == sorted(SCORE)
files = {k: digest(k) for k, v in native['primary'].items() if v != digest(k)}
assert len(files) == 13 and files == result['native_changes'] and not SCORE.intersection(files)
assert result['roles']['primary']['projected_protocol'] == read(
    HERE.parent/'serve-matroska-input-20261214/native.json')['candidate_protocol']
for role in ROLES:
    row = result['roles'][role]
    prior = old['roles'][role]['files']
    target = plan['roles'][role]
    assert packages[role]['manager'] == old['source_commit']
    assert target['manifest'] == packages[role]['manifest_sha256'] == pub[role]
    assert row['previous_readback'] == dict(role=role, predecessor=pub[role],
                                           source_commit=old['source_commit'], members=203)
    assert len(prior) == 203 and target['files'].keys() == prior.keys()
    wrong = initial['roles'][role]['files']
    assert sorted(k for k in prior if prior[k] != wrong[k]) == result['wrong_manager_control']
    assert len(result['wrong_manager_control']) == 2
    assert target['changes'] == {k: v for k, v in prior.items() if target['files'][k] != v}
    assert len(target['changes']) == 19
    assert sum(k.startswith('engine/clients/') for k in target['changes']) == 5
    for k, v in target['files'].items():
        source = k.removeprefix('engine/').split('/', 1)[1]
        assert digest(source) == v
        if k in target['changes']:
            files[source] = v
    assert row['registered_protocol'] == packages[role]['protocol']
    assert row['projected_protocol'] == protocol(native[role] | result['native_changes'])
    assert len(row['schemas']) == 11
    assert {k for k, item in row['schemas'].items() if item['changed']} == {
        'schemas/message.json', 'schemas/openapi.json'}
    for member, item in row['schemas'].items():
        name = 'docs/' + preflight.SCHEMAS[Path(member).stem]
        assert item['candidate'] == digest(name)
        assert item['changed'] == (item['candidate'] != item['registered'])
        if item['changed']:
            files[name] = item['candidate']
assert len(files) == 33
links = reference_paths(impact, files)
assert links == result['current_input_references'] and all(links.values())
print('11 conditions, 27 original records, 49 changed dependencies, 33 distribution inputs. Preview only.')
