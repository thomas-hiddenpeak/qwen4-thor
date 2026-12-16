"""Check the reviewed pair offline without opening a package, Git repository or device."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-storage-guard-release-20261216'
MEMORY = HERE.parent / 'serve-conversation-read-memory-20261216'
CLIENT = HERE.parent / 'serve-response-checkpoint-20261216'
ADDED = 'src/server/stored_read.h'
PRIVATE = {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h',
           'src/server/eval_runs.cpp'}


def read(name, directory=HERE):
    data = (directory / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def protocol(inputs):
    return digest(''.join(f'{k}:{v}\n' for k, v in sorted(inputs.items())).encode())


def check_rejections(primary, fallback, before):
    trials = read('negative.json')
    assert before == dict(exit=1, error=trials['no_second']['error'], bytes=0)
    omit = lambda inputs: {k: v for k, v in inputs.items() if k != ADDED}
    cases = {
        'no_second': ([primary], 'source membership'),
        'role_replaced': ([primary, primary], 'role projection'),
        'missing_fallback': ([primary, omit(fallback)], 'role projection'),
        'same_omission': ([omit(primary), omit(fallback)], 'omits committed inputs'),
        'same_fake': ([x | {ADDED: '0' * 64} for x in [primary, fallback]], 'committed file'),
        'private_input': ([fallback, fallback], 'role-specific')}
    assert trials.keys() == cases.keys()
    for name, (maps, reason) in cases.items():
        row = trials[name]
        assert row['code'] == 1 and reason in row['error']
        assert row['manifests'] == [
            digest((json.dumps(m, sort_keys=True, separators=(',', ':')) + '\n').encode()) for m in maps]


def verify():
    issued = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    plan = read('native-plan.json')
    preview = plan['preview']
    checks = read('checks.json.gz')
    logs = checks['logs']
    assert 'Ran 44 tests' in logs['tests.log'] and logs['tests.log'].rstrip().endswith('OK')
    assert 'rev792 ' in logs['status.log'] and 'STOPPED' in logs['status.log']
    assert issued['desired'] == 'STOPPED' and issued['protected_files'] == 13
    assert checks['models'] == 0 and checks['issued'] is False
    assert checks['native_plan_sha256'] == digest((HERE / 'native-plan.json').read_bytes())
    pair = read('projection.json')
    review = read('review.json.gz')
    impact, dist = review['impact'], review['distribution']
    client = read('client.json')
    assert plan['publication_revision'] == dist['publication_revision'] == issued['publication_revision'] == 792
    assert plan['source_commit'] == dist['source_commit'] == impact['source_commit'] == client['commit']
    assert plan['source_commit'] == '536591e0a6cdb307e9632de73bcd36e4b577dfb8'
    assert impact['source_delta']['base_commit'] == '74e3915e4a97b98e4b81a9efd5ce455768da8d4a'
    assert client['files'] == 8 and client['sha256'] == read('readback.json', CLIENT)['final_archive_sha256']
    receipts = impact['receipts']
    assert len(receipts) == 26 and sum(r['level'] == 2 for r in receipts.values()) == 12
    assert not any(r['changed_artifacts'] for r in receipts.values())
    same = {k for k, r in receipts.items() if not r['changed_inputs']}
    assert same == set(impact['impact']['unchanged_receipts']) and len(same) == 5
    delta, changes = impact['source_delta']['inputs'], plan['changes']
    assert len(delta) == 80 and len(changes) == 74
    assert {k for k, v in delta.items() if not v['references_at_level']} == {'docs/serve-master-goals-v2.json'}
    assert sum(k.startswith('tests/') for k in changes) == 9
    assert {k for k in changes if k.startswith(('src/', 'include/'))} == set(preview['changes'])
    for name, change in changes.items():
        if not name.endswith('.md'):
            assert all(delta[name][side] == change[side] for side in ('before', 'after'))
    assert preview['mode'] == 'independent' and preview['removed_inputs'] == []
    assert preview['source_count'] == preview['fallback_source_count'] == 1153
    assert len(preview['changes']) == 21 and changes[ADDED]['before'] is None
    assert set(preview['retained_fallback_inputs']) == PRIVATE and PRIVATE.isdisjoint(changes)
    assert preview['candidate_packages_verified'] is False and 'candidate' not in preview['manifests']
    assert len(preview['transitions']) == preview['needs_review'] == 6
    assert all(r['status'] == 'needs_review' for r in preview['transitions'])
    assert {(r['source'], r['target']) for r in preview['transitions']} == {
        (g + '/' + a, 'candidate/' + b) for g in ['previous', 'candidate']
        for a in pair for b in pair if g == 'previous' or a != b}
    primary = read('sources.json.gz', MEMORY)
    fallback = read('fallback-sources.json.gz')
    assert primary.keys() == fallback.keys()
    assert {k for k in primary if primary[k] != fallback[k]} == PRIVATE
    assert fallback == primary | preview['retained_fallback_inputs']
    assert protocol(primary) == read('native.json', MEMORY)['protocol']
    check_rejections(primary, fallback, checks['prior_result'])
    assert set(pair) == set(packages) == set(plan['roles']) == {'primary', 'fallback'}
    assert pair['primary']['verified']['sha256'] != pair['fallback']['verified']['sha256']
    for role, row in pair.items():
        old = json.loads(read('registered.json.gz', MEMORY)[role])
        new = primary if role == 'primary' else fallback
        pkg, source = packages[role], plan['roles'][role]
        proof, compare = row['verified'], row['comparison']
        assert len(old) == 1152 and new.keys() - old.keys() == {ADDED}
        assert new == old | preview['changes']
        assert {k: v for k, v in new.items() if v != old.get(k)} == preview['changes']
        assert protocol(old) == pkg['protocol'] == compare['registered_protocol']
        assert protocol(new) == compare['candidate_protocol'] == compare['computed']
        assert compare['computed'] == preview['bindings']['candidate'][role]['protocol_sha256']
        assert proof['role'] == compare['role'] == role
        assert proof['parent'] == source['parent'] == pkg['native_source']
        assert proof['plan_sha256'] == checks['native_plan_sha256']
        assert proof['source_commit'] == compare['observed_commit'] != row['negative']['commit']
        assert proof['sha256'] == source['candidate_sha256'] != source['previous_sha256']
        assert source['previous_files'] == 5864
        assert compare['exported_files'] == proof['files'] == source['files'] == 5867
        assert row['negative']['error'].endswith(role + ' native export differs from frozen source')
        assert compare['program_identity'] == 'changed' and compare['candidate_engine'] is None
        assert set(compare['registered_capacity_records']) == {'primary', 'light'}
        seal = compare['prior_seal']
        members = dist['roles'][role]
        assert seal['manifest'] == compare['manifest'] == members['manifest'] == issued[role] == pkg['manifest_sha256']
        changed = {k for k, v in compare['schemas'].items() if v['changed']}
        assert changed == {'schemas/application.json', 'schemas/completion_request.json',
                           'schemas/message.json', 'schemas/openapi.json'}
        for k in changed:
            item = compare['schemas'][k]
            assert k in compare['prior_mismatch'] and item['candidate'] != item['registered'] == seal['schemas'][k]
        assert len(members['files']) == 203 and len(members['changes']) == 6
        assert sum(k.startswith('engine/clients/') for k in members['changes']) == 5
        assert 'source/tools/serve_recovery/profile_migration.py' in members['changes']
        for name, before in members['changes'].items():
            path = name.removeprefix('engine/clients/').removeprefix('source/')
            assert before == changes[path]['before']['sha256']
            assert members['files'][name] == changes[path]['after']['sha256']
    print('L1 verified. Two independent manifests, eight rejections, six open transitions. No registration.')


if __name__ == '__main__':
    verify()
