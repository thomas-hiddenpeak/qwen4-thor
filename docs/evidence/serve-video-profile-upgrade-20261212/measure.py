"""Compare one immutable package transition using the specified shipped manager."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'candidate', 'manager'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--original', action='store_true')
    args = parser.parse_args()
    source = args.manager.resolve(strict=True) / 'source'
    sys.path.insert(0, str(source))
    from tools.serve_recovery import ledger, profile_manager, profile_migration
    if any(not Path(module.__file__).resolve().is_relative_to(source) for module in
           (ledger, profile_manager, profile_migration)):
        raise ValueError('Expected the specified manager')
    before, after = (json.loads((p / 'manifest.json').read_bytes())
                     for p in (args.previous, args.candidate))
    expected_error = ('migration would change application capabilities without an explicit '
                      'qualified extension; automatic recovery cannot lose or add features')
    def rejects(call):
        try:
            call()
        except ledger.LedgerError as error:
            if str(error) == expected_error:
                return True
            raise
        raise ValueError('Unexpected cross-capability permit')
    forward = lambda: profile_manager.compatible(before, after, args.previous, args.candidate)
    result = dict(previous=digest(args.previous / 'manifest.json'), candidate=digest(args.candidate / 'manifest.json'),
                  migration_reader=digest(source/'tools/serve_recovery/profile_migration.py'))
    if args.original:
        result['old_refusal'] = rejects(forward)
    else:
        permit = forward()
        # These deployed registries also bind the pre-existing voice assets.
        if (permit['automatic'] or permit['format'] != profile_migration.VOICE_FORMAT
                or permit['target_capabilities_sha256'] == permit['capabilities_sha256']
                or set(permit['target_profiles']) != {'primary', 'light'}):
            raise ValueError('Expected an explicit capability extension')
        result['explicit'] = ledger.digest(permit)
        result['permit_format'] = permit['format']
        result['reverse_refused'] = rejects(lambda: profile_manager.compatible(after, before, args.candidate, args.previous))
        # Bind both historical observations once; each negative exercises the production permit.
        pairs = [profile_manager.evidence(p, m) for p, m in ((args.previous, before), (args.candidate, after))]
        def authorize(**mode):
            return profile_migration.permit(before['recovery_profiles'], after['recovery_profiles'], *pairs,
                before['recovery_profile_policy'], after['recovery_profile_policy'], allow_capacity_change=True, **mode)
        result['implicit_refused'] = rejects(lambda: authorize(allow_capability_extension=False))
        result['automatic_refused'] = rejects(lambda: authorize(automatic=True, allow_capability_extension=True))
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
