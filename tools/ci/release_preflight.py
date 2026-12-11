"""Compare a planned release or verify the public schemas inside a sealed package."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import profile_contract, profile_record
from tools.serve_service import package

SCHEMAS = {
    **package.BUNDLED_SCHEMAS,
    'message': 'serve-message-profile-v3.schema.json',
    'openapi': 'serve-openapi-bundle-v1.json',
    'reasoning': 'serve-reasoning-v1.schema.json',
    'stop': 'serve-stop-v1.schema.json',
    'thinking': 'serve-thinking-v1.schema.json',
}


def checked(path, digest):
    if package.sha(path) != digest:
        raise ValueError(f'File differs from its recorded digest: {path}')
    return path


def protocol_identity(root, manifest):
    inputs = package.read(manifest)
    if not isinstance(inputs, dict) or not inputs:
        raise ValueError('Expected the CMake protocol source manifest')
    result = hashlib.sha256()
    for name, digest in sorted(inputs.items()):
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or '..' in path.parts or
                path.as_posix() != name or '\n' in name or ':' in name or
                not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)):
            raise ValueError(f'Invalid protocol input: {name}')
        checked(root / name, digest)
        result.update(f'{name}:{digest}\n'.encode())
    return result.hexdigest()


def compare_schemas(engine, core, docs):
    metadata = package.read(checked(engine / 'q4t.release.json', core['files']['q4t.release.json']))
    declarations = metadata['release_declarations']
    members = set(package.declaration_files(declarations['profile']))
    prefix = 'declarations/'
    if (members != set(declarations['files']) or members !=
            {name[len(prefix):] for name in core['files'] if name.startswith(prefix)}):
        raise ValueError('Declared and packaged file sets differ')
    schemas = {}
    for member in sorted(members):
        old = declarations['files'][member]
        if core['files'][prefix + member] != old:
            raise ValueError(f'Declaration digest differs between the release and manifest: {member}')
        checked(engine / prefix / member, old)
        if member.startswith('schemas/'):
            key = Path(member).stem
            if key not in SCHEMAS:
                raise ValueError(f'Missing source mapping for {member}')
            candidate = package.sha(docs / SCHEMAS[key])
            schemas[member] = {'registered': old, 'candidate': candidate, 'changed': old != candidate}
    return declarations['profile'], schemas


def verify_seal(bundle, digest, docs, expected_profile=package.APPLICATION_DECLARATION_PROFILE):
    service = package.read(checked(bundle / 'manifest.json', digest))
    engine = bundle / 'engine'
    core = package.read(checked(engine / 'manifest.json', service['engine_manifest_sha256']))
    profile, schemas = compare_schemas(engine, core, docs)
    if profile != expected_profile:
        raise ValueError(f'Expected declarations {expected_profile}, found {profile}')
    changed = [name for name, row in schemas.items() if row['changed']]
    if changed:
        raise ValueError('Frozen schemas differ from sealed members: ' + ', '.join(changed))
    return {'manifest': digest, 'profile': profile,
            'schemas': {name: row['registered'] for name, row in schemas.items()}}


def compare(registration, role, bundle, source_root, sources, docs, binary=None):
    if role not in ('primary', 'fallback'):
        raise ValueError('Expected a registered primary or fallback role')
    previous = registration.get('publication', registration)
    service = package.read(checked(bundle / 'manifest.json', previous[role]))
    engine = bundle / 'engine'
    core = package.read(checked(engine / 'manifest.json', service['engine_manifest_sha256']))
    registry = service['recovery_profiles']
    identity = registry['identity']
    old_engine = core['files']['q4t']
    old_protocol = core['protocol_sha256']
    checked(engine / 'q4t', old_engine)
    if (old_engine, old_protocol) != (identity['binary_sha256'], identity['protocol_sha256']):
        raise ValueError('Registered engine and recovery identities disagree')
    profiles = {}
    if (set(registry['profiles']) != set(profile_contract.NAMES) or
            set(registry['profiles']) != set(registry['qualifications'])):
        raise ValueError('Registered capacities and their qualifications differ')
    for name, row in registry['qualifications'].items():
        member = f'profile-{name}.json'
        digest = service['files'][member]
        record = profile_record.read(checked(bundle / member, digest))
        if (row['evidence_sha256'] != digest or record['profile'] != name or
                not package.same_json(record['identity'], identity)):
            raise ValueError(f'Qualification belongs to a different capacity or program: {name}')
        profiles[name] = {'format': record['format'], 'sha256': digest}
    new_protocol = protocol_identity(source_root, sources)
    new_engine = package.sha(binary) if binary is not None else None
    if new_protocol != old_protocol or (new_engine is not None and new_engine != old_engine):
        match = 'changed'
    elif new_engine is None:
        match = 'awaiting_binary'
    else:
        match = 'matching'

    _, schemas = compare_schemas(engine, core, docs)
    return {'role': role, 'revision': previous['publication_revision'], 'manifest': previous[role],
            'registered_engine': old_engine, 'candidate_engine': new_engine,
            'registered_protocol': old_protocol, 'candidate_protocol': new_protocol,
            'program_identity': match, 'registered_capacity_records': profiles, 'schemas': schemas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    compare_cmd = commands.add_parser('compare', help='Compare a source tree to an issued package')
    compare_cmd.add_argument('--registration', required=True, type=Path)
    compare_cmd.add_argument('--role', required=True, choices=('primary', 'fallback'))
    compare_cmd.add_argument('--package', required=True, type=Path)
    compare_cmd.add_argument('--source-root', required=True, type=Path)
    compare_cmd.add_argument('--sources', required=True, type=Path,
                             help='CMake-generated q4t/server/chat_protocol_sources.json')
    compare_cmd.add_argument('--docs', type=Path, help='Defaults to <source-root>/docs')
    compare_cmd.add_argument('--binary', type=Path, help='Optional built candidate executable')
    sealed = commands.add_parser('verify-seal', help='Check sealed schema bytes against the frozen source')
    sealed.add_argument('--package', required=True, type=Path)
    sealed.add_argument('--manifest-sha256', required=True, help='Expected outer service manifest digest')
    sealed.add_argument('--docs', required=True, type=Path, help='Frozen public schema directory')
    sealed.add_argument('--profile', default=package.APPLICATION_DECLARATION_PROFILE,
                        help='Expected declaration profile (defaults to the current application profile)')
    argv = sys.argv[1:]
    # Keep the original invocation for callers comparing an issued package.
    if argv and argv[0].startswith('-') and argv[0] not in ('-h', '--help'):
        argv = ['compare', *argv]
    args = parser.parse_args(argv)
    if args.command == 'verify-seal':
        result = verify_seal(args.package, args.manifest_sha256, args.docs, args.profile)
    else:
        docs = args.docs if args.docs is not None else args.source_root / 'docs'
        result = compare(package.read(args.registration), args.role, args.package, args.source_root,
                         args.sources, docs, args.binary)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
