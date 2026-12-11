"""Recheck the STOPPED migration with the original package/profile identities."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

EXPECTED = {
    'old': ('cdac849e7ea8a4d2b97accadd182c6020ad569b0bbad2c24532a960f2a91ee08',
            'c60ce427455d317d676d506507f35013e93bc02c6655240729b78010674f3713'),
    'new': ('e1a4c548751a44fe9a4b57bf7ad85d5e1174d7da6d127d4aad1ddcd8872ad7da',
            '0039d0651a769967e73ef5aae26b27568dab1398d57d747c7673ef0ffc60bf51'),
}
ROOT = Path(__file__).resolve().parents[3]


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path, help='previous paired package directory')
    parser.add_argument('candidate', type=Path, help='candidate paired package directory')
    parser.add_argument('--original-reader', action='store_true',
                        help='Reproduce the original explicit-upgrade refusal')
    parser.add_argument('--manager-package', type=Path,
                        help='Use the manager shipped in this service package')
    parser.add_argument('--manager-sha256', help='Expected SHA-256 of its manifest.json')
    args = parser.parse_args()
    if not __debug__:
        raise ValueError('Run with assertions enabled')
    if (args.manager_package is None) != (args.manager_sha256 is None):
        parser.error('--manager-package and --manager-sha256 must be supplied together')
    packages = {}
    for i, role in enumerate(('primary', 'fallback')):
        for side, root in [('old', args.previous), ('new', args.candidate)]:
            path = (root / role / 'bundle').resolve(strict=True)
            assert sha(path / 'manifest.json') == EXPECTED[side][i]
            packages[side, role] = path, json.loads((path / 'manifest.json').read_bytes())
    candidate, manifest = packages['new', 'primary']
    if args.manager_package is not None:
        candidate = args.manager_package.resolve(strict=True)
        if sha(candidate / 'manifest.json') != args.manager_sha256:
            raise ValueError('Manager manifest differs from the selected package')
        manifest = json.loads((candidate / 'manifest.json').read_bytes())
    reader = ROOT
    if args.original_reader or args.manager_package is not None:
        reader = candidate / 'source'
        modules = ('ledger.py', 'profile_manager.py', 'profile_live_reuse.py', 'profile_migration.py')
        assert all('source/tools/serve_recovery/' + name in manifest['files'] for name in modules)
        for name, expected in manifest['files'].items():
            if name.startswith('source/'):
                path = candidate / name
                assert path.resolve() == path and path.is_relative_to(reader) and sha(path) == expected
    sys.path.insert(0, str(reader))
    from tools.serve_recovery import profile_evidence
    with profile_evidence.qualification_scope():
        result = replay(packages, args.original_reader, reader)
    result['reader'] = {n: sha(reader/'tools/serve_recovery'/n) for n in
                        ('profile_migration.py', 'profile_live_reuse.py')}
    print(json.dumps(result, sort_keys=True, indent=2))


def replay(packages, original_reader, reader):
    from tools.serve_recovery import ledger, profile_evidence, profile_live_reuse
    from tools.serve_recovery import profile_manager, profile_migration

    for module in (ledger, profile_evidence, profile_live_reuse, profile_manager, profile_migration):
        assert Path(module.__file__).resolve().is_relative_to(reader)
    observations = {path: profile_manager.evidence(path, manifest)
                    for path, manifest in packages.values()}

    def grant(first, second, **flags):
        old, new = first[1], second[1]
        return profile_migration.permit(old['recovery_profiles'], new['recovery_profiles'],
            observations[first[0]], observations[second[0]],
            old['recovery_profile_policy'], new['recovery_profile_policy'], **flags)
    def refused(first, second, **flags):
        try:
            grant(first, second, **flags)
        except ledger.LedgerError as error:
            if 'application capabilities' in str(error):
                return True
            raise
        return False
    evidence = {}
    for role in ('primary', 'fallback'):
        old, new = packages['old', role], packages['new', role]
        explicit = dict(allow_capability_extension=True, allow_capacity_change=True)
        if original_reader:
            assert refused(old, new, **explicit)
            evidence[role] = {'original_explicit_change_refused': True}
            continue
        permit = grant(old, new, **explicit)
        profile_migration.validate(permit)
        assert permit['format'] == profile_migration.VOICE_FORMAT and not permit['automatic']
        assert permit['capabilities_sha256'] != permit['target_capabilities_sha256']
        for name in ('native_tts', 'native_tts_base', 'native_tts_design', 'native_asr'):
            assert permit['from_' + name] == permit['to_' + name]
        assert refused(old, new) and refused(old, new, automatic=True, **explicit)
        assert refused(new, old, **explicit)
        evidence[role] = dict(permit_sha256=ledger.digest(permit), explicit_upgrade=True,
            implicit_upgrade_rejected=True, automatic_upgrade_rejected=True,
            capability_loss_rejected=True)
    auto = grant(packages['new', 'primary'], packages['new', 'fallback'], automatic=True)
    profile_migration.validate(auto)
    assert auto['automatic']
    return dict(packages=EXPECTED, roles=evidence, model_starts=0,
                automatic_candidate_fallback_sha256=ledger.digest(auto))


if __name__ == '__main__':
    main()
