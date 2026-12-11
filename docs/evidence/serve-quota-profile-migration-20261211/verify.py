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
    parser.add_argument('--original-reader', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        raise ValueError('Run with assertions enabled')
    packages = {}
    for i, role in enumerate(('primary', 'fallback')):
        for side, root in [('old', args.previous), ('new', args.candidate)]:
            path = root / role / 'bundle'
            assert sha(path / 'manifest.json') == EXPECTED[side][i]
            packages[side, role] = path, json.loads((path / 'manifest.json').read_bytes())
    candidate, manifest = packages['new', 'primary']
    reader = candidate / 'source' if args.original_reader else ROOT
    if args.original_reader:
        for name, expected in manifest['files'].items():
            if name.startswith('source/'):
                assert (candidate/name).resolve() == candidate/name and sha(candidate/name) == expected
    sys.path.insert(0, str(reader))
    from tools.serve_recovery import ledger, profile_manager, profile_migration
    assert Path(profile_migration.__file__).resolve().is_relative_to(reader)
    def grant(first, second, **flags):
        old, new = first[1], second[1]
        return profile_migration.permit(old['recovery_profiles'], new['recovery_profiles'],
            profile_manager.evidence(*first), profile_manager.evidence(*second),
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
        if args.original_reader:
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
    print(json.dumps(dict(packages=EXPECTED, roles=evidence, model_starts=0,
        reader={n:sha(reader/'tools/serve_recovery'/n) for n in
                ('profile_migration.py', 'profile_live_reuse.py')},
        automatic_candidate_fallback_sha256=ledger.digest(auto)), sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
