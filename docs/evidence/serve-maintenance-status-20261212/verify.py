"""Verify the recorded Thor maintenance inquiry and compare retained private command outputs."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PILOT = HERE.parent / 'serve-registration-history-cpu-20261212/result.json'
RELEASE = HERE.parent / 'serve-chat-uploads-release-20261212/issued.json'


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(value):
    pools = {}
    for name, row in value['pools'].items():
        kept, eligible = row['protected_ids'], row['candidate_ids']
        assert kept == sorted(set(kept)) and eligible == sorted(set(eligible))
        assert set(kept).isdisjoint(eligible) and len(kept) + len(eligible) == row['used']
        assert row['used'] + row['available'] == row['capacity'] and row['candidates_require_plan']
        assert row['initialized']
        pools[name] = dict(capacity=row['capacity'], used=row['used'],
                           protected=len(kept), candidates=len(eligible))
    return {k: value[k] for k in ('format', 'desired', 'model_actions', 'deleted_files',
                                  'publication_revision', 'manifest_sha256')} | {'pools': pools}


def compare(stage, package):
    baseline = stage / 'baseline/stdout'
    candidate = stage / 'candidate/stdout'
    assert baseline.read_bytes() == candidate.read_bytes()
    assert sha(baseline) == read(stage / 'baseline/capture.json')['stdout_sha256']
    assert sha(candidate) == read(stage / 'candidate/capture.json')['stdout_sha256']
    managers = [package.resolve(strict=True), (stage / 'entry/service-tools/current').resolve(strict=True)]
    manifests = [read(m / 'manifest.json') for m in managers]
    modules = [{k: v for k, v in m['files'].items() if k.startswith('source/') and k.endswith('.py')}
               for m in manifests]
    before, after = modules
    assert before.keys() <= after.keys()
    for root, rows in zip(managers, modules):
        assert all(sha(root / path) == v for path, v in rows.items())
    assert sha(managers[0] / 'engine/q4t') == sha(stage / 'entry/q4t')
    return dict(status=summarize(read(candidate)), common_python_modules=len(before),
                only_in_snapshot=sorted(after.keys()-before.keys()),
                changed={n: [before[n], after[n]] for n in sorted(before) if before[n] != after[n]},
                managers=[sha(root / 'manifest.json') for root in managers])


def verify():
    base, candidate = (read(HERE / name) for name in ('baseline.json', 'thor.json'))
    result = read(HERE / 'comparison.json')
    release = read(RELEASE)['publication']
    assert base['arch'] == candidate['arch'] == 'aarch64'
    assert base['model'] == candidate['model'] and 'Thor' in candidate['model']
    assert base['exit_code'] == candidate['exit_code'] == 0
    assert base['before'] == base['after'] == candidate['before'] == candidate['after']
    snapshot = base['before']
    assert snapshot['state_files'] == 165 and snapshot['runs'] == 0
    assert snapshot['phase'] == 'stable' and snapshot['desired'] == 'STOPPED'
    assert base['entry_sha256'] == candidate['entry_sha256'] == release['engine']
    assert base['stdout_sha256'] == candidate['stdout_sha256']
    assert base['stderr_sha256'] == candidate['stderr_sha256'] == hashlib.sha256(b'').hexdigest()
    assert base['model_history_sha256'] == candidate['model_history_sha256']
    assert base['seconds'] > 0 and candidate['seconds'] > 0
    assert result['managers'] == [base['manager_sha256'], candidate['manager_sha256']]
    assert base['manager_sha256'] == release['primary'] != candidate['manager_sha256']
    assert result['common_python_modules'] == 170
    assert result['only_in_snapshot'] == ['source/tools/serve_recovery/build_tools.py']
    changed = result['changed']
    assert set(changed) == {'source/tools/serve_recovery/'+n+'.py' for n in ('maintenance', 'profile_evidence')}
    assert all(a != b and b == sha(ROOT / name.removeprefix('source/')) for name, (a, b) in changed.items())
    status = result['status']
    assert status['desired'] == release['desired'] == 'STOPPED'
    assert status['format'] == 'q4t-service-maintenance-v1' and status['model_actions'] is False
    assert status['deleted_files'] == 0 and status['manifest_sha256'] == release['primary']
    assert status['publication_revision'] == snapshot['publication_revision'] == release['publication_revision']
    assert {k: (v['used'], v['capacity'], v['protected'], v['candidates']) for k, v in status['pools'].items()} == {
        'intents': (128, 128, 16, 112), 'generations': (32, 32, 17, 15), 'versions': (18, 18, 17, 1)}
    pilot, h = read(PILOT), read(HERE / 'history.json')
    assert h['manifests'] == [pilot['first_manifest'], pilot['second_manifest']]
    assert h['evidence_sha256'] == pilot['capacity_files'] and h['other_program'] == pilot['other_program']
    assert h['first'] == h['next_query'] == dict(history=286, capacity=2, program_binding=1)
    assert h['shared'] == dict(history=0, capacity=2, program_binding=1)
    assert h['rejected'] == pilot['shared_read_only_scope']['controls'] and len(h['rejected']) == 4
    assert h['scratch_removed']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--package', type=Path)
    args = parser.parse_args()
    if bool(args.stage) != bool(args.package):
        parser.error('Pass the capture stage and the sealed primary package together')
    if args.stage:
        print(json.dumps(compare(args.stage, args.package), indent=2))
    else:
        verify()
        print('Verified native status equality, stopped state preservation and transaction-local qualification.')
