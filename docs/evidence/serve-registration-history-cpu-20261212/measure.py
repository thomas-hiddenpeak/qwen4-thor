"""Compare capacity-history validation scopes on two immutable package records."""
import argparse
import copy
import json
import shutil
import sys
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import ledger, profile_bundle, profile_contract, profile_evidence, profile_live_reuse
from tools.serve_service import package

NAMES = profile_contract.NAMES


def load(directory, digest):
    directory = directory.resolve(strict=True)
    assert package.sha(directory / 'manifest.json') == digest
    manifest = package.read(directory / 'manifest.json')
    base = package.verify(directory / 'engine', manifest['engine_manifest_sha256'])
    assert package.sha(directory / 'bin/q4t-ingress') == manifest['files']['bin/q4t-ingress']
    hashes = {}
    for name in NAMES:
        member = f'profile-{name}.json'
        hashes[name] = package.sha(directory / member)
        assert hashes[name] == manifest['files'][member] == manifest['recovery_profiles']['qualifications'][name]['evidence_sha256']
    return directory, manifest, base, hashes


def counter(module, method, counts, key):
    original = getattr(module, method)

    def wrapped(*args, **kwargs):
        counts[key] += 1
        return original(*args, **kwargs)
    return patch.object(module, method, wrapped)


def rejected(operation):
    try:
        operation()
    except ledger.LedgerError as error:
        return str(error)
    raise AssertionError('Changed input passed capacity verification')


def controls(fixture, manifest, base, other_program):
    results = {}
    for key in ('program', 'capacity'):
        changed = copy.deepcopy(base)
        if key == 'program':
            assert other_program != base['files']['q4t']
            changed['files']['q4t'] = other_program
        else:
            changed['settings']['profile'] = manifest['recovery_profiles']['profiles']['light']
            assert changed['settings']['profile'] != base['settings']['profile']
        results[key] = rejected(lambda: profile_bundle.verify(fixture, manifest, changed))

    path = fixture / 'profile-primary.json'
    original = path.read_bytes()
    record = json.loads(original)
    assert record['environment']['env_abort'] is False
    record['environment']['env_abort'] = True
    try:
        path.write_bytes(ledger.canonical(record) + b'\n')
        results['same_path_changed_bytes'] = rejected(lambda: profile_bundle.verify(fixture, manifest, base))
        rebound = copy.deepcopy(manifest)
        digest = package.sha(path)
        rebound['files'][path.name] = digest
        rebound['recovery_profiles']['qualifications']['primary']['evidence_sha256'] = digest
        results['rebound_failed_environment'] = rejected(lambda: profile_bundle.verify(fixture, rebound, base))
    finally:
        path.write_bytes(original)
    for reason in results.values():
        assert reason
    return results


def measure(inputs, fixture, other_program, shared):
    counts = Counter()
    results = []
    with ExitStack() as stack:
        stack.enter_context(counter(profile_live_reuse, 'validate', counts, 'history'))
        stack.enter_context(counter(profile_bundle, 'verify_record', counts, 'capacity'))
        stack.enter_context(counter(profile_bundle, 'compatible', counts, 'program_binding'))
        if shared:
            stack.enter_context(profile_evidence.qualification_scope())
        for index, (source, manifest, base, hashes) in enumerate(inputs):
            with nullcontext() if shared else profile_evidence.qualification_scope():
                path = source if index == 0 else fixture
                assert all(package.sha(path / f'profile-{n}.json') == hashes[n] for n in NAMES)
                before = counts.copy()
                start = time.monotonic()
                profile_bundle.verify(path, manifest, base)
                delta = counts.copy()
                delta.subtract(before)
                results.append({'seconds': round(time.monotonic() - start, 3),
                                'history': delta['history'], 'capacity': delta['capacity'],
                                'program_binding': delta['program_binding']})
                if index == 1:
                    failures = controls(fixture, manifest, base, other_program)
    return {'packages': results, 'controls': failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--first', required=True, type=Path)
    parser.add_argument('--first-sha256', required=True)
    parser.add_argument('--second', required=True, type=Path)
    parser.add_argument('--second-sha256', required=True)
    parser.add_argument('--other-program', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path, help='Existing scratch directory')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    assert args.first_sha256 != args.second_sha256
    inputs = [load(args.first, args.first_sha256), load(args.second, args.second_sha256)]
    hashes = inputs[0][3]
    assert hashes == inputs[1][3] and len(set(hashes.values())) == 2
    other = package.sha(args.other_program)
    with tempfile.TemporaryDirectory(dir=args.work) as tmp:
        fixture = Path(tmp)
        for name in NAMES:
            member = f'profile-{name}.json'
            shutil.copyfile(inputs[1][0] / member, fixture / member)
        baseline = measure(inputs, fixture, other, False)
        scoped = measure(inputs, fixture, other, True)
    for rows in (baseline, scoped):
        assert all(r['capacity'] == 2 and r['program_binding'] == 1 for r in rows['packages'])
    assert baseline['controls'] == scoped['controls']
    assert baseline['packages'][0]['history'] == scoped['packages'][0]['history'] > 0
    assert baseline['packages'][1]['history'] > 0 and scoped['packages'][1]['history'] == 0
    result = dict(first_manifest=args.first_sha256, second_manifest=args.second_sha256,
                  program=inputs[0][2]['files']['q4t'], other_program=other, capacity_files=hashes,
                  per_package_scope=baseline, shared_read_only_scope=scoped, model_starts=0,
                  live_state_writes=0, scratch_removed=not fixture.exists())
    with args.output.open('x') as dst:
        json.dump(result, dst, indent=2)
        dst.write('\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
