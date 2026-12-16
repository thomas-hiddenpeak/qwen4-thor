"""Verify the frozen L1 review without opening a Git repository or GPU device."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-responses-group-20261215'


def read(path, root=HERE):
    raw = (root / path).read_bytes()
    return json.loads(gzip.decompress(raw) if path.endswith('.gz') else raw)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def protocol(mapping):
    return digest(''.join(f'{k}:{v}\n' for k, v in sorted(mapping.items())).encode())


def verify():
    pub = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    checks = read('checks.json.gz')
    plan = read('native-plan.json')
    reviewed = read('review.json.gz')
    pair = read('projection.json')
    preview = plan['preview']
    dist, impact = reviewed['distribution'], reviewed['impact']
    client = read('client.json')
    assert checks['native_plan_sha256'] == digest((HERE / 'native-plan.json').read_bytes())
    for log, count in [('contract.log', 36), ('handoff.log', 8)]:
        assert f'Ran {count} tests' in checks['logs'][log]
        assert checks['logs'][log].rstrip().endswith('OK')
    assert plan['publication_revision'] == dist['publication_revision'] == pub['publication_revision'] == 790
    assert reviewed['installed'] == pub['desired'] == 'STOPPED'
    assert reviewed['protected_files'] == pub['protected_files'] == 13
    assert not reviewed['issued'] and reviewed['model_starts'] == 0
    assert plan['source_commit'] == dist['source_commit'] == impact['source_commit'] == client['commit']
    assert client['files'] == 8
    assert client['sha256'] == read('readback.json', HERE.parent / 'serve-container-citation-checks-20261216')['final_archive_sha256']
    changes = plan['changes']
    native = {k for k in changes if k.startswith(('src/', 'include/'))}
    header = 'include/q4t/quant/moe_gemm.h'
    assert len(changes) == 61 and len(native) == 19
    assert sum(k.startswith('tests/') for k in changes) == 8
    assert len(preview['changes']) == 18 and native == set(preview['changes']) | {header}
    moe = read('native.json', HERE.parent / 'serve-moe-stream-release-20261216')
    assert moe['headers'] == {header: changes[header]['after']['sha256']}
    assert preview['changes'] == {k: pair[1] for k, pair in moe['changed'].items()}
    assert len(preview['transitions']) == preview['needs_review'] == 6
    assert not preview['candidate_packages_verified']
    assert all(r['status'] == 'needs_review' for r in preview['transitions'])
    assert {(r['source'], r['target']) for r in preview['transitions']} == {
        (a + '/' + b, 'candidate/' + c) for a in ['previous', 'candidate']
        for b in pair for c in pair if a == 'previous' or b != c}
    assert len(preview['retained_fallback_inputs']) == 3
    assert changes.keys().isdisjoint(preview['retained_fallback_inputs'])
    assert [len(g['receipts']) for g in impact['groups']] == [10, 5]
    assert [row['condition'] for row in reviewed['evidence_queue']] == [g['condition'] for g in impact['groups']]
    names = set(impact['supplements'])
    assert len(names) == 3
    for group in impact['groups']:
        names.update(group['receipts'])
    assert names == impact['receipts'].keys() and len(names) == 18
    assert not any(r['changed_artifacts'] for r in impact['receipts'].values())
    same = {k for k, v in impact['receipts'].items() if not v['changed_inputs']}
    assert same == set(impact['impact']['unchanged_receipts']) and len(same) == 3
    delta = impact['source_delta']['inputs']
    assert len(delta) == 64
    assert {k for k, v in delta.items() if not v['references_at_level']} == {
        'docs/serve-master-goals-v2.json', 'tools/ci/test_client_handoff.py'}
    manager = 'tools/serve_recovery/profile_live_reuse.py'
    assert {k for k in changes if k not in delta and not k.endswith('.md')} == {manager}
    for k in changes.keys() & delta.keys():
        assert changes[k]['after'] == delta[k]['after']
    assert set(pair) == set(plan['roles']) == {'primary', 'fallback'}
    assert pair['primary']['verified']['sha256'] != pair['fallback']['verified']['sha256']
    registered = read('sources.json.gz', HERE.parent / 'serve-eval-sampling-memory-20261216')
    for role, results in pair.items():
        issued = packages[role]
        source = plan['roles'][role]
        verified, compare = results['verified'], results['comparison']
        assert verified['parent'] == source['parent'] == issued['native_source']
        assert verified['role'] == compare['role'] == role
        assert verified['plan_sha256'] == checks['native_plan_sha256']
        assert source['files'] == verified['files'] == 5864 and source['previous_files'] == 5858
        assert verified['sha256'] == source['candidate_sha256'] != source['previous_sha256']
        assert verified['source_commit'] != results['negative']['commit']
        assert results['negative']['error'].endswith(role + ' native export differs from frozen source')
        assert compare['manifest'] == dist['roles'][role]['manifest'] == pub[role] == issued['manifest_sha256']
        assert compare['program_identity'] == 'changed' and compare['candidate_engine'] is None
        assert set(compare['registered_capacity_records']) == {'primary', 'light'}
        assert {k for k, v in compare['schemas'].items() if v['changed']} == {
            'schemas/application.json', 'schemas/message.json', 'schemas/openapi.json'}
        old, new = json.loads(registered[role]), read(role + '-sources.json.gz')
        assert new == old | preview['changes'] and len(new) == len(old) == 1152
        assert protocol(old) == issued['protocol'] == compare['registered_protocol']
        assert protocol(new) == compare['candidate_protocol'] == preview['bindings']['candidate'][role]['protocol_sha256']
        members = dist['roles'][role]
        assert len(members['files']) == 203 and len(members['changes']) == 5
        assert members['files']['source/' + manager] == changes[manager]['after']['sha256']
        for key, before in members['changes'].items():
            assert key.startswith('engine/clients/')
            path = key.removeprefix('engine/clients/')
            assert changes[path]['before']['sha256'] == before
            assert changes[path]['after']['sha256'] == members['files'][key]
    print('L1 source projection. 44 contracts, two exports, two rejected variants, six open task transitions.')


if __name__ == '__main__':
    verify()
