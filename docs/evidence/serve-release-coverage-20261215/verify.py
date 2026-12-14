"""Check the #623 comparison offline. Neither Git history nor a device is required."""
from collections import Counter
import gzip
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pair import CLIENTS, HERE, LEGACY, NATIVE, RELEASE, evidence, preflight, read


def verify_review(report, observed):
    assert report['source_commit'] == observed['source_commit'] == (HERE / 'base.txt').read_text().strip()
    assert report['source_delta']['base_commit'] == observed['base_commit']
    assert len(report['groups']) == 12 and report['impact'] == evidence.impact(report)
    records = report['receipts']
    assert len(records) == 71 and sum(r['artifacts'] for r in records.values()) == 1721
    assert not any(r['changed_artifacts'] for r in records.values())
    assert len(report['impact']['unchanged_receipts']) == 1
    files = report['source_delta']['inputs']
    assert len(files) == 262 and len(report['source_delta']['documentation']) == 23
    assert sum(v['before'] is None for v in files.values()) == 40
    assert len(files.keys() - report['impact']['inputs'].keys()) == 139
    assert Counter(v['level'] for v in files.values()) == {1: 108, 2: 154}
    assert sum(bool(v['unchanged_at_level']) for v in files.values()) == 7
    for path, v in files.items():
        assert v['before'] != v['after'] and v['after']['mode'] in ('100644', '100755')
        refs = v['references_at_level']
        assert refs and all(path not in records[r]['changed_inputs'] for r in refs)
        assert v == dict(before=v['before'], after=v['after'],
                         **evidence.input_references(records, path, refs))
    missing = {'tests/fixtures/legacy_functions.json', 'tools/examples/js/legacy_tools.mjs',
               'tools/examples/js/test_legacy_tools.mjs', 'tools/examples/test_legacy_tools.py'}
    assert set(observed['unreferenced_before']) == missing
    assert {p for p, row in files.items() if row['references_at_level'] == [LEGACY]} == missing
    assert len(records[LEGACY]['changed_inputs']) == 5
    return files


def verify_pair(files, observed):
    packages = read(RELEASE / 'registration/packages.json')
    plan = read(CLIENTS / 'plan.json')
    preview = read(NATIVE / 'preview.json')
    assert not observed['candidate_packages_verified'] and observed['model_starts'] == 0
    assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
    assert sum(t['status'] == 'needs_review' for t in preview['transitions']) == 6
    assert plan['publication_revision'] == 782
    assert set(observed['roles']) == {'primary', 'fallback'}
    current = read(NATIVE / 'sources.json.gz')
    native = {p for p in files if p == 'CMakeLists.txt' or
              p.startswith(('src/', 'cmake/', 'include/', 'dataflow-engine/', 'third_party/'))}
    assert len(native) == 117 and len(preview['changes']) == 110
    assert native - preview['changes'].keys() == {
        'CMakeLists.txt', 'cmake/NativeWebRTC.cmake', 'src/service/ingress_main.cpp',
        'src/service/live_sip_main.cpp', 'src/service/live_webrtc_main.cpp',
        'src/service/live_worker_limits.h', 'src/service/sip_media_main.cpp'}
    separate = preview['retained_fallback_inputs']
    assert set(separate) == {'src/server/' + n for n in
                             ('eval_model_grading.cpp', 'eval_model_grading.h', 'eval_runs.cpp')}
    assert native.isdisjoint(separate)
    for role, row in observed['roles'].items():
        pkg = packages[role]
        assert pkg['manager'] == observed['base_commit']
        assert row['manifest'] == pkg['manifest_sha256'] == plan['roles'][role]['manifest']
        assert row['binary'] == pkg['binary'] and row['locations'] == 203
        assert row['changes'] == plan['roles'][role]['changes'] and len(row['changes']) == 19
        names = set()
        for member, old in row['changes'].items():
            name = member.removeprefix('engine/').split('/', 1)[1]
            assert files[name]['before']['sha256'] == old
            assert files[name]['after']['sha256'] == plan['roles'][role]['files'][member]
            names.add(name)
        schemas = {k for k, v in row['schemas'].items() if v['changed']}
        assert len(schemas) == 3 and len(native | names | schemas) == 138
        for name in schemas:
            assert files[name]['before']['sha256'] == row['schemas'][name]['registered']
            assert files[name]['after']['sha256'] == row['schemas'][name]['candidate']
        original = HERE.parent / 'serve-recovery-distribution-20261214' / (role + '-inputs.json.gz')
        raw = gzip.decompress(original.read_bytes())
        assert sha256(raw).hexdigest() == pkg['shell']['source_manifest_sha256']
        before = read(original)
        assert preflight.protocol_hash(before) == pkg['protocol']
        after = current if role == 'primary' else current | separate
        assert before.keys() == after.keys() and len(after) == 1152
        assert {k: v for k, v in after.items() if before[k] != v} == preview['changes']
        for name in preview['changes']:
            assert files[name]['before']['sha256'] == before[name]
            assert files[name]['after']['sha256'] == after[name]
        assert preflight.protocol_hash(after) == preview['bindings']['candidate'][role]['protocol_sha256']


report, pair = read(HERE / 'review.json.gz'), read(HERE / 'pair.json')
verify_pair(verify_review(report, pair), pair)
for name, total in [('tests.log', 18), ('legacy-python.log', 12)]:
    text = (HERE / name).read_text()
    assert f'Ran {total} tests in ' in text and text.strip().endswith('OK')
node = (HERE / 'legacy-node.log').read_text()
assert all(f'ℹ {key} {n}\n' in node for key, n in [('tests', 4), ('pass', 4), ('fail', 0)])
print('Verified the release comparison, 18 coverage tests and 16 migration checks')
