"""Verify the fixed rev794 comparison without a full Git history or a device."""
from collections import Counter
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.check_change import file_digest, level_for
from tools.ci.release_evidence import impact, publication, receipts

BASE = '9d895dd79f1b03821ebcbd4745f3c8f616abc36c'
TIP = '503c051702c783eacc5a5547fa6f69aaa0c0d4ca'
GAPS = {
    '.github/workflows/host-checks.yml',
    'tools/serve_audit/physical_limit_preflight.py',
    'tools/serve_audit/test_physical_limit_preflight.py',
    'tools/serve_audit/test_release_handoff.py',
}


def read(path):
    return json.loads(path.read_bytes())


def compare(report):
    delta = report['source_delta']
    assert delta['base_commit'] == BASE and report['source_commit'] == TIP
    records = report['receipts']
    assert Counter(v['level'] for v in records.values()) == {1: 202, 2: 75}
    assert delta['receipts'] == dict(added=sorted(records), modified=[], removed=[])
    result = report['impact']
    assert result == impact(report)
    assert len(result['unchanged_receipts']) == 2
    assert len(result['changed_input_receipts']) == 275 and not result['changed_artifact_receipts']
    assert {k: len(v) for k, v in result['source_inputs'].items()} == {
        'unchanged_receipt': 15, 'reference_only': 313, 'without_level_reference': 4}
    assert set(result['source_inputs']['without_level_reference']) == GAPS
    inputs = delta['inputs']
    assert len(inputs) == 332 and all(v['after'] for v in inputs.values())
    assert sum(v['before'] is None for v in inputs.values()) == 64
    for path in GAPS:
        assert inputs[path]['level'] == level_for(path) == 1
        assert inputs[path]['after']['sha256'] == file_digest(ROOT / path)
    grouped = {p for g in report['groups'] for p in g['receipts']}
    critical = {p: v for p, v in inputs.items() if v['level'] == 2}
    assert len(critical) == 142 and all(v['references_at_level'] for v in critical.values())
    assert {p for p, v in critical.items() if grouped.isdisjoint(v['references_at_level'])} == {
        'tools/project_tasks/compatible_protocols.json', 'tools/project_tasks/compatible_runtimes.json',
        'tools/serve_recovery/profile_live_reuse.py', 'tools/serve_recovery/test_profile_migration.py'}
    return set(result['ungrouped_l2_receipts'])


def check_channels(report, queue):
    todo = compare(report)
    mapping = read(HERE / 'channels.json')
    assert mapping.keys() == todo and len({v['pr'] for v in mapping.values()}) == 24
    assert Counter(v['channel'] for v in mapping.values()) == {
        'registered': 3, 'example': 18, 'beta': 2, 'phase_and_example': 1}
    for name, row in mapping.items():
        assert file_digest(ROOT / name) == report['receipts'][name]['sha256']
        if row['channel'] == 'example':
            paths = set(row['outside_docs'])
            assert 'tools/examples/response_project_receipt.py' in paths
            assert paths <= {
                'tools/examples/response_project_receipt.py',
                'tools/examples/test_response_project_receipt.py',
                'tools/examples/js/response_project_receipt.mjs',
                'tools/examples/js/test_response_project_receipt.mjs',
                'tools/examples/js/response_project_store.py',
                'tools/ci/check_change.py', 'tools/ci/test_check_change.py'}
        elif row['channel'] == 'beta':
            assert not row['outside_docs'] and row['pr'] in (867, 939)
        elif row['channel'] == 'phase_and_example':
            assert row['pr'] == 902
            for ext in ('py', 'mjs'):
                assert 'tools/serve_responses/stream_client.' + ext in row['outside_docs']
        else:
            assert row['pr'] in (794, 795, 796)

    groups = queue['conditional_deployment_blockers']
    old = report['groups']
    assert len(groups) == 35 and len(old) == 33
    for before, after in zip(old, groups):
        assert before['condition'] == after['condition']
        assert before['receipts'] == sorted(set(receipts(after)))
        assert before.get('source_cases') == after.get('source_cases')
    for channel, group in zip(('beta', 'phase_and_example'), groups[33:]):
        expected = {k for k, v in mapping.items() if v['channel'] == channel}
        if channel == 'beta':
            expected.add('docs/evidence/serve-sdk-beta-recovery-20261219/change-validation.json')
        assert sorted(receipts(group)) == sorted(expected)
        for name in expected:
            assert file_digest(ROOT / name) == report['receipts'][name]['sha256']
        assert group['package_status'] == 'source_qualified_not_in_registered_pair'


def check_clients(report, queue):
    pair = publication(read(ROOT / 'docs' / queue['registration']))
    prior = HERE.parent / 'serve-compute-package-20261221'
    receipt = read(prior / 'change-validation.json')
    snapshot = prior / 'thor.json'
    assert receipt['artifacts'][str(snapshot.relative_to(ROOT))] == file_digest(snapshot)
    bundles = read(snapshot)
    assert queue['registered_baseline'] == bundles['registered'] == 794
    for decision in queue['conditional_deployment_blockers'][33:]:
        assert decision['observed_packages'] == pair and decision['observed_on_revision'] == 794
    delta = report['source_delta']['inputs']
    for role, manifest in pair.items():
        data = bundles['packages'][role]
        assert data['bundle'] == manifest and len(data['files']) == 13
        for ext in ('py', 'mjs', 'd.mts'):
            stream = 'tools/serve_responses/stream_client.' + ext
            writer = 'tools/serve_responses/write_client.' + ext
            assert data['files'][stream] == delta[stream]['before']['sha256']
            assert delta[stream]['after']['sha256'] != data['files'][stream]
            assert writer not in data['files'] and delta[writer]['before'] is None


def check_observations():
    groups = (HERE / 'conditions.txt').read_text()
    assert groups.count(' ... ok') == 9 and groups.endswith('\nOK\n')
    units = (HERE / 'audit-units.txt').read_text()
    assert units.count('tools.serve_audit.test_physical_limit_preflight.') == 8
    assert units.count('tools.serve_audit.test_release_handoff.') == 9
    assert units.count(' ... ok') == 17 and units.endswith('\nOK\n')
    screen = read(HERE / 'platform.json')
    assert screen['status'] == 'PREREQUISITES_MISSING'
    assert screen['aggregate_limit_verified'] is False and screen['device_accessed'] is False
    assert screen['cuda_header_version'] == 13030
    assert screen['missing'] == ['nvmlDeviceGetMemoryLimits_v1', 'nvmlDeviceSetMemoryLimits_v1',
                                 'CUDA toolkit >= 13.4']
    workflow = (HERE / 'workflow.txt').read_text()
    assert workflow.count(' ... ok') == 2 and workflow.endswith('\nOK\n')
    log = gzip.decompress((HERE / 'lookup-pr.log.gz').read_bytes()).decode()
    assert re.search(r'\nRan 145 tests in [\d.]+s\n\nOK\n93eeceaf7909 ', log)
    assert (HERE / 'version.txt').read_text().split() == ['v24.18.0', '7.47.0']
    sdk = (HERE / 'lookup-sdk.tap').read_text()

    def passed(text, count):
        for label, value in (('pass', count), ('fail', 0), ('cancelled', 0), ('skipped', 0)):
            assert f'\n# {label} {value}\n' in text
        names = set(re.findall(r'^ok \d+ - (.+)$', text, re.M))
        assert len(names) == count
        return names

    normal, installed = passed(log, 37), passed(sdk, 39)
    assert normal < installed and installed - normal == {
        'shared query changes during project lookup keep the original target, beta=' + beta
        for beta in ('false', 'true')}


def check_history(mapping):
    """Optional attribution check for a complete clone, independent of the working tree."""
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT, text=True).splitlines()

    for path, row in mapping.items():
        head = row['merge']
        assert git('log', '--first-parent', '-1', '--format=%H', TIP, '--', path) == [head]
        subject, = git('log', '-1', '--format=%s', head)
        assert subject.startswith(f"Merge pull request #{row['pr']} ")
        paths = git('diff', '--name-only', head + '^', head, '--')
        assert row['outside_docs'] == [p for p in paths if not p.startswith('docs/') and
                                       not p.endswith('.md')]


if __name__ == '__main__':
    report = json.loads(gzip.decompress((HERE / 'impact.json.gz').read_bytes()))
    queue = read(ROOT / 'docs/serve-master-goals-v2.json')['execution_queue']
    check_channels(report, queue)
    check_clients(report, queue)
    check_observations()
    if sys.argv[1:] == ['--history']:
        check_history(read(HERE / 'channels.json'))
    print('277 receipts, 24 classified, 4 L1 paths, 33 prior + 2 pending package conditions')
