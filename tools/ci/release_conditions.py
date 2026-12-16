"""Match prebuilt deployment requirements to both package proofs without changing the queue.

This checks provenance only. The per-release verifiers still own the business
assertions, and installed packages must be checked against the device.
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.check_change import file_digest, safe_path
from tools.ci.release_evidence import GOALS, receipts
from tools.serve_service.package import decode_metadata, read

ROLES = ('primary', 'fallback')
MEMBERS = (
    ('clients', 'client_sources', 'client_files', 'engine/clients/'),
    ('service', 'service_sources', 'service_sources', 'source/'),
)


def digest(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('Expected a SHA-256 identity')
    return value


def publication(record):
    pub = record['publication']
    if (record['status'] != 'PASS' or pub['status'] != 'PASS' or
            type(pub['publication_revision']) is not int or pub['publication_revision'] <= 0):
        raise ValueError('Expected a successful publication')
    manifests = {k: digest(pub[k]) for k in ROLES}
    if manifests['primary'] == manifests['fallback']:
        raise ValueError('Expected two independent package manifests')
    return manifests


def identities(packages, previous):
    if packages.keys() != set(ROLES):
        raise ValueError('Expected exactly two roles')
    pair = {}
    for role, row in packages.items():
        if row['role'] != role or row['parent'] != previous[role]:
            raise ValueError(f'{role} package lineage differs')
        pair[role] = dict(manifest=digest(row['manifest_sha256']), engine=digest(row['binary']),
                          protocol=digest(row['protocol']),
                          inputs=digest(row['shell']['source_manifest_sha256']))
    if pair['primary']['manifest'] == pair['fallback']['manifest']:
        raise ValueError('Expected distinct candidate manifests')
    return pair


def check_distribution_sources(plan, packages):
    """A split release must pin both origins on each independently sealed role."""
    version = plan.get('format')
    if version != 'q4t-incremental-distribution-v3':
        if 'client_commit' in plan or 'require_live_workers' in plan:
            raise ValueError('Separate client pins require a split distribution plan')
        return
    for key, field in (('source_commit', 'manager'), ('client_commit', 'client_source')):
        commit = plan.get(key)
        if (not isinstance(commit, str) or not re.fullmatch('[0-9a-f]{40}', commit)
                or any(row.get(field) != commit for row in packages.values())):
            raise ValueError(f'Package pair differs from distribution {key}')
    if (plan.get('require_live_workers') is not ('live_workers' in plan)
            or ('live_workers' in plan and not isinstance(plan['live_workers'], dict))):
        raise ValueError('Invalid distribution Live worker selection')
    prefix = 'engine/clients/'
    for role in ROLES:
        expected = {name[len(prefix):]: digest(pin)
                    for name, pin in plan['roles'][role]['files'].items() if name.startswith(prefix)}
        if not expected or packages[role].get('client_files') != expected:
            raise ValueError(f'Incomplete client distribution for {role}')


def check_members(registration, packages, sources, proofs, revision):
    """Match the declared files to both packages and the frozen distribution."""
    plan_path = registration / 'distribution-plan.json'
    if not plan_path.exists() and not plan_path.is_symlink():
        # Receipt-only records carry no file claims. Never silently downgrade
        # a partial file qualification to this form.
        if any(scope in sources or any(field in row for row in packages.values())
               or any(claim in proof for proof in proofs)
               for claim, scope, field, _ in MEMBERS):
            raise ValueError('Missing distribution plan for package files')
        return
    plan = read(plan_path)
    if (plan.get('format') not in ('q4t-incremental-distribution-v1',
                                  'q4t-incremental-distribution-v2',
                                  'q4t-incremental-distribution-v3')
            or type(plan['publication_revision']) is not int or plan['publication_revision'] != revision
            or plan['roles'].keys() != set(ROLES)
            or any(plan['roles'][role]['manifest'] != packages[role]['parent'] for role in ROLES)):
        raise ValueError('Distribution plan belongs to another package pair')
    if any(not isinstance(row.get(field), dict)
           for row in plan['roles'].values() for field in ('files', 'changes')):
        raise ValueError('Invalid distribution file records')
    check_distribution_sources(plan, packages)
    for claim, scope, field, prefix in MEMBERS:
        expected = sources.get(scope, {})
        if not isinstance(expected, dict):
            raise ValueError(f'Invalid {scope} record')
        covered = set()
        for proof in proofs:
            paths = proof.get(claim, [])
            if (not isinstance(paths, list)
                    or not all(safe_path(p) != '.' and '\x00' not in p for p in paths)
                    or len(set(paths)) != len(paths)):
                raise ValueError(f'Invalid {claim} list for {proof["key"]}')
            covered.update(paths)
        if covered != expected.keys():
            raise ValueError(f'Package proofs do not cover the exact {scope} set')
        for role, row in packages.items():
            planned = plan['roles'][role]
            actual = row.get(field, {})
            if not isinstance(actual, dict):
                raise ValueError(f'Invalid {role} {field} record')
            for path, value in expected.items():
                if actual.get(path) != digest(value):
                    raise ValueError(f'{role} {field} differs from source: {path}')
                if planned['files'].get(prefix + path) != value:
                    raise ValueError(f'{role} {field} differs from distribution: {path}')
            for member in planned['changes']:
                if member.startswith(prefix) and member[len(prefix):] not in expected:
                    raise ValueError(f'Unrecorded {role} {field} change: {member}')


def match(conditions, previous, registration, *, issued=None, root=ROOT):
    """Use exact source receipt sets, independent of ordering and human-readable names."""
    prior = publication(previous)
    revision = previous['publication']['publication_revision']
    package_file = registration / 'packages.json'
    source_file = registration / 'source-reuse.json'
    packages = read(package_file)
    pair = identities(packages, prior)
    sources = read(source_file)
    pins = sources['source_receipts']
    proofs = read(registration / 'conditions.json')
    if not isinstance(conditions, list) or not conditions or not isinstance(proofs, list):
        raise ValueError('Expected a nonempty deployment group and package proofs')
    by_inputs = {}
    keys = set()
    for proof in proofs:
        key, paths = proof['key'], proof['receipts']
        if not isinstance(key, str) or not key.strip() or key in keys:
            raise ValueError('Missing or repeated package proof key')
        keys.add(key)
        if proof['roles'] != pair:
            raise ValueError(f'Package proof differs from sealed identities for {key}')
        if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths)
                or len(set(paths)) != len(paths) or frozenset(paths) in by_inputs):
            raise ValueError(f'Ambiguous source receipts for {key}')
        by_inputs[frozenset(paths)] = key

    checked, groups = {}, []
    for row in conditions:
        if (type(row['observed_on_revision']) is not int or row['observed_on_revision'] != revision
                or row['observed_packages'] != prior):
            raise ValueError('Deployment requirement belongs to another package pair')
        paths = frozenset(receipts(row))
        key = by_inputs.pop(paths, None)
        if not key:
            raise ValueError(f'No unique package proof for {row["condition"]}')
        for name in sorted(paths - checked.keys()):
            path = root / name
            if (not name.startswith('docs/evidence/') or path.resolve() != path
                    or not path.is_file() or file_digest(path) != pins.get(name)):
                raise ValueError(f'Missing or changed source receipt for {key}: {name}')
            checked[name] = pins[name]
        groups.append(dict(key=key, condition=row['condition'], receipts=sorted(paths)))
    if by_inputs:
        raise ValueError('Unmatched package proofs')
    check_members(registration, packages, sources, proofs, revision)
    result = dict(previous_revision=revision, roles=pair, groups=groups,
                  source_receipts=checked, issued_revision=None)
    if issued is not None:
        current = publication(issued)
        pub = issued['publication']
        if (issued['previous'] != previous['publication'] or pub['publication_revision'] <= revision
                or current != {role: pair[role]['manifest'] for role in ROLES}
                or pub['engine'] != pair['primary']['engine']):
            raise ValueError('Issued pair differs from the reviewed transition')
        if (issued['qualification']['packages_sha256'] != file_digest(package_file)
                or issued['inherited_sdk_and_host_sources'] != file_digest(source_file)):
            raise ValueError('Publication does not bind the supplied package and source records')
        result['issued_revision'] = pub['publication_revision']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, required=True, help='Predecessor issued.json')
    parser.add_argument('--registration', type=Path, required=True, help='Candidate registration folder')
    parser.add_argument('--conditions', type=Path, help='Frozen list instead of the active queue')
    parser.add_argument('--issued', type=Path, help='Also match this publication receipt')
    args = parser.parse_args()
    try:
        previous = read(args.previous)
        if args.conditions:
            conditions = read(args.conditions)
        else:
            queue = decode_metadata((ROOT / GOALS).read_text())['execution_queue']
            origin = safe_path('docs/' + queue['registration'])
            if (not origin.startswith('docs/evidence/') or not origin.endswith('/issued.json')
                    or read(ROOT / origin) != previous
                    or queue['registered_baseline'] != previous['publication']['publication_revision']):
                raise ValueError('Active queue differs from the predecessor')
            conditions = queue['conditional_deployment_blockers']
        report = match(conditions, previous, args.registration,
                       issued=read(args.issued) if args.issued else None)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
