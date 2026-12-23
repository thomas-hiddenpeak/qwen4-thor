"""Match prebuilt deployment requirements to both package proofs without changing the queue.

Check provenance before business runs. For releases requiring the Files
handoff, also verify the pinned three-run trace at issuance. Per-release
checks still own actual process, storage, lease and device verification.
"""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.check_change import file_digest, safe_path
from tools.ci.release_evidence import GOALS, ROLES, deployment_conditions, digest, publication, receipts
from tools.ci.release_preflight import FRESH_DISTRIBUTION, check_client_changes
from tools.serve_service.package import decode_metadata, read

MEMBERS = (
    ('clients', 'client_sources', 'client_files', 'engine/clients/'),
    ('service', 'service_sources', 'service_sources', 'source/'),
)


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
    check_client_changes(plan)
    if version not in ('q4t-incremental-distribution-v3', FRESH_DISTRIBUTION):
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
        if 'distribution_plan_sha256' in sources or any(
                scope in sources or any(field in row for row in packages.values())
                or any(claim in proof for proof in proofs) for claim, scope, field, _ in MEMBERS):
            raise ValueError('Missing distribution plan for package files')
        return
    from tools.serve_ops.identity import bounded_file

    # The source record is itself pinned at issuance. Bind the original
    # inventory too, so a new file cannot later be relabelled as inherited.
    raw = bounded_file(plan_path, 2 * 1024**2)
    plan = decode_metadata(raw.decode('utf-8'))
    if (plan.get('format') not in ('q4t-incremental-distribution-v1',
                                  'q4t-incremental-distribution-v2',
                                  'q4t-incremental-distribution-v3', FRESH_DISTRIBUTION)
            or type(plan['publication_revision']) is not int or plan['publication_revision'] != revision
            or plan['roles'].keys() != set(ROLES)
            or any(plan['roles'][role]['manifest'] != packages[role]['parent'] for role in ROLES)):
        raise ValueError('Distribution plan belongs to another package pair')
    if any(not isinstance(row.get(field), dict)
           for row in plan['roles'].values() for field in ('files', 'changes')):
        raise ValueError('Invalid distribution file records')
    check_distribution_sources(plan, packages)
    if plan['format'] == FRESH_DISTRIBUTION or 'distribution_plan_sha256' in sources:
        if sources.get('distribution_plan_sha256') != sha256(raw).hexdigest():
            raise ValueError('Source record does not bind the distribution plan')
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
        # v4 freezes a separate reader inventory per role. Proofs name their
        # union. Each sealed package still has to match its exact inventory.
        per_role = plan['format'] == FRESH_DISTRIBUTION and claim == 'clients'
        if per_role:
            union = {p[len(prefix):] for role in ROLES for p in plan['roles'][role]['files']
                     if p.startswith(prefix)}
            if not expected.keys() <= union:
                raise ValueError('Client proof names a file not selected by either role')
        for role, row in packages.items():
            planned = plan['roles'][role]
            actual = row.get(field, {})
            if not isinstance(actual, dict):
                raise ValueError(f'Invalid {role} {field} record')
            for path, value in expected.items():
                if per_role and prefix + path not in planned['files']:
                    continue
                if actual.get(path) != digest(value):
                    raise ValueError(f'{role} {field} differs from source: {path}')
                if planned['files'].get(prefix + path) != value:
                    raise ValueError(f'{role} {field} differs from distribution: {path}')
            for member in planned['changes']:
                if member.startswith(prefix) and member[len(prefix):] not in expected:
                    raise ValueError(f'Unrecorded {role} {field} change: {member}')


# This receipt identifies the first queue that requires the v2 business trace.
# It remains a source pin. A separate, per-release digest binds the actual runs.
FILE_REHEARSAL = 'docs/evidence/serve-file-cancel-handoff-20261223/change-validation.json'
FILE_RECORD = 'file-handoff.json'
FILE_FIELDS = ('role', 'status', 'starts', 'model_exit', 'ports_free', 'registered_unchanged',
               'manifest', 'engine', 'protocol', 'ingress', 'capabilities', 'http_calls')
FILE_STAGE_FIELDS = ('format', 'run_id', 'index', 'receipts', 'requests')
FILE_LIMIT = 8 * 1024**2


def encode_file_handoff(packages, executions, capability_wires):
    """Return the checked subset of three runs. The release driver pins these bytes."""
    from tools.serve_audit import file_receipt_handoff as files

    files.review_pair(packages, executions, capability_wires)
    selected = []
    for boot in executions:
        row = {key: boot[key] for key in FILE_FIELDS}
        stage = boot['business']['file_receipts']
        row['business'] = dict(file_receipts={key: stage[key] for key in FILE_STAGE_FIELDS})
        selected.append(row)
    record = dict(format=files.FORMAT, executions=selected,
                  capabilities_base64=[base64.b64encode(wire).decode('ascii') for wire in capability_wires])
    raw = json.dumps(record, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    if len(raw) > FILE_LIMIT:
        raise ValueError('File handoff record exceeds the size limit')
    return raw


def file_handoff(registration, packages, pin):
    """Hash and check the same bytes, including the exact live capability replies."""
    from tools.serve_audit import file_receipt_handoff as files
    from tools.serve_ops.identity import bounded_file

    expected = digest(pin)
    raw = bounded_file(registration / FILE_RECORD, FILE_LIMIT)
    if sha256(raw).hexdigest() != expected:
        raise ValueError('File handoff differs from the qualification digest')
    record = decode_metadata(raw.decode('utf-8'))
    if (not isinstance(record, dict) or set(record) != {'format', 'executions', 'capabilities_base64'}
            or record['format'] != files.FORMAT or not isinstance(record['executions'], list)
            or not isinstance(record['capabilities_base64'], list)):
        raise ValueError('Invalid file handoff record')
    wires = [base64.b64decode(wire, validate=True) for wire in record['capabilities_base64']]
    runs = record['executions']
    for run in runs:
        if (set(run) != {*FILE_FIELDS, 'business'} or set(run['business']) != {'file_receipts'}
                or set(run['business']['file_receipts']) != set(FILE_STAGE_FIELDS)):
            raise ValueError('Unexpected file handoff fields')
    files.review_pair(packages, runs, wires)
    return dict(status='verified', sha256=expected, format=files.FORMAT,
                requests=[len(run['business']['file_receipts']['requests']) for run in runs])


def match_file_handoff(report, conditions, packages, registration, pins, issued, pin):
    fields = [row['pair_handoff_rehearsal'] for row in conditions if 'pair_handoff_rehearsal' in row]
    qualification = issued['qualification'] if issued is not None else {}
    if not fields and FILE_REHEARSAL not in pins:
        if pin is not None or 'file_handoff_sha256' in qualification:
            raise ValueError('Unexpected file handoff without the matching deployment condition')
        return
    if fields != [FILE_REHEARSAL.removeprefix('docs/')] or FILE_REHEARSAL not in report['source_receipts']:
        raise ValueError('Missing or ambiguous file handoff condition')
    if issued is not None:
        saved = qualification.get('file_handoff_sha256')
        if saved is None or pin is not None and pin != saved:
            raise ValueError('Missing or inconsistent issued file handoff digest')
        pin = saved
    # Sealed package comparison can run before any business traffic. Never
    # discover or trust a sidecar merely because the file already exists.
    report['file_handoff'] = (dict(status='pending') if pin is None else
                              file_handoff(registration, packages, pin))


def match(conditions, previous, registration, *, issued=None, root=ROOT, file_handoff_sha256=None):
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
        group = dict(key=key, condition=row['condition'], receipts=sorted(paths))
        if 'source_cases' in row:
            group['source_cases'] = row['source_cases']
        groups.append(group)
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
    match_file_handoff(result, conditions, packages, registration, pins, issued, file_handoff_sha256)
    return result


def active_conditions(root, previous):
    queue = decode_metadata((root / GOALS).read_text())['execution_queue']
    origin = safe_path('docs/' + queue['registration'])
    if (not origin.startswith('docs/evidence/') or not origin.endswith('/issued.json')
            or read(root / origin) != previous
            or queue['registered_baseline'] != previous['publication']['publication_revision']):
        raise ValueError('Active queue differs from the predecessor')
    return deployment_conditions(queue, previous, lambda path: read(root / path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, required=True, help='Predecessor issued.json')
    parser.add_argument('--registration', type=Path, required=True, help='Candidate registration folder')
    parser.add_argument('--conditions', type=Path, help='Frozen list instead of the active queue')
    parser.add_argument('--issued', type=Path, help='Also match this publication receipt')
    parser.add_argument('--file-handoff-sha256', help='Check the pinned file-handoff.json before issuance')
    args = parser.parse_args()
    try:
        previous = read(args.previous)
        if args.conditions:
            conditions = read(args.conditions)
        else:
            conditions = active_conditions(ROOT, previous)
        issued = None
        if args.issued is not None:
            issued = read(args.issued)
            if not isinstance(issued, dict):
                raise ValueError('Expected an issued receipt object')
        report = match(conditions, previous, args.registration, issued=issued,
                       file_handoff_sha256=args.file_handoff_sha256)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
