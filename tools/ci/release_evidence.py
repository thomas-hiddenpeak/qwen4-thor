"""Compare recorded inputs at their evidence commits and one frozen release tip.

Read Git objects only. Never import a historical verifier or start a model.
Identity equality is a prerequisite for reuse, not an acceptance decision.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.check_change import level_for, safe_path
from tools.serve_service.package import decode_metadata

GOALS = 'docs/serve-master-goals-v2.json'
ROLES = ('primary', 'fallback')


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


def receipts(value):
    if isinstance(value, str) and value.endswith('/change-validation.json'):
        if not value.startswith('evidence/'):
            raise ValueError('Expected a project evidence receipt')
        yield safe_path('docs/' + value)
    elif isinstance(value, dict):
        for child in value.values():
            yield from receipts(child)
    elif isinstance(value, list):
        for child in value:
            yield from receipts(child)


def check_l2_channels(queue):
    """An unclassified source delivery must not disappear from both channels."""
    issues = set()
    for key, item in queue.items():
        if not isinstance(item, dict):
            continue
        # A summary may lack an issue field. Older unlevelled notes also used
        # "issue" for prose. Never infer a summary from a mistyped L2 number.
        issue = item.get('issue')
        if 'installed' not in item and 'delivery_channel' not in item:
            if 'issue' not in item or ('level' not in item and isinstance(issue, str)):
                continue
        level = item.get('level')
        if type(level) is int and level == 1 and 'delivery_channel' not in item:
            continue
        if (type(level) is not int or level != 2 or type(issue) is not int or
                issue <= 0 or issue in issues or type(item.get('installed')) is not bool):
            raise ValueError(f'Invalid L2 delivery identity: {key}')
        issues.add(issue)
        state = item.get('state')
        if state == 'source_verified_pending_integrated_release':
            if 'delivery_channel' in item:
                raise ValueError(f'Conflicting L2 delivery channels: {issue}')
            continue  # The source case and its L2 receipt are checked below.
        if item['installed']:
            if not isinstance(state, str) or not state.strip() or 'delivery_channel' in item:
                raise ValueError(f'Conflicting installed L2 delivery: {issue}')
            continue
        if (item.get('delivery_channel') not in ('source_example', 'standalone_readers') or
                not isinstance(state, str) or not state.startswith('accepted_')):
            raise ValueError(f'Missing L2 delivery channel: {issue}')


def deployment_conditions(queue, record, read_receipt):
    """Bind pending source cases to one scenario each, independently of receipt deduplication."""
    groups = queue.get('conditional_deployment_blockers', [])
    if not isinstance(groups, list) or not all(isinstance(g, dict) for g in groups):
        raise ValueError('Expected a list of deployment conditions')
    if queue.get('source_condition_version') != 2 and any(
            isinstance(item, dict) and 'delivery_channel' in item for item in queue.values()):
        raise ValueError('Explicit L2 delivery channels require source condition version 2')
    if 'source_condition_version' not in queue and not any('source_cases' in g for g in groups):
        return groups  # Historical queues did not yet record the case-to-condition mapping.
    version = queue.get('source_condition_version')
    if type(version) is not int or version not in (1, 2):
        raise ValueError('Expected source condition version 1 or 2')
    if version == 2:
        check_l2_channels(queue)
    pair = publication(record)
    revision = record['publication']['publication_revision']
    if type(queue.get('registered_baseline')) is not int or queue['registered_baseline'] != revision:
        raise ValueError('Deployment queue differs from the publication revision')

    expected = {}
    for item in queue.values():
        if not isinstance(item, dict) or item.get('state') != 'source_verified_pending_integrated_release':
            continue
        issue, path = item.get('issue'), item.get('evidence')
        if (type(issue) is not int or issue <= 0 or str(issue) in expected or
                type(item.get('level')) is not int or item['level'] != 2 or
                item.get('installed') is not False or not isinstance(path, str) or
                not list(receipts(path))):
            raise ValueError(f'Invalid pending source case: {issue}')
        expected[str(issue)] = path

    mapped, assigned = set(), set()
    for row in groups:
        status = row.get('package_status')
        if status != 'requires_package_review':
            if (status not in ('source_qualified_not_in_registered_pair', 'observed_on_installed_pair')
                    or type(row.get('observed_on_revision')) is not int
                    or row['observed_on_revision'] != revision or row.get('observed_packages') != pair):
                raise ValueError('Deployment condition differs from the registered pair or revision')
        if 'source_cases' not in row:
            continue
        cases = row['source_cases']
        if status == 'observed_on_installed_pair' or not isinstance(cases, dict) or not cases:
            raise ValueError('Expected pending source cases without installed qualification')
        for issue, path in cases.items():
            if issue in mapped or issue not in expected or expected[issue] != path or path in assigned:
                raise ValueError(f'Duplicate or mismatched deployment case: {issue}')
            mapped.add(issue)
        # One test can cover multiple cases in the same package proof.
        assigned.update(cases.values())
    if mapped != expected.keys():
        raise ValueError(f'Unassigned deployment cases: {sorted(expected.keys() - mapped)}')
    for path in sorted(assigned):
        proof = read_receipt('docs/' + path)
        if not isinstance(proof, dict) or type(proof.get('level')) is not int or proof['level'] != 2:
            raise ValueError(f'Expected an L2 receipt for the pending source case: {path}')
    return groups


class Snapshot:
    """Bind each path to a regular Git blob, caching digests across commits."""

    def __init__(self, repository):
        self.repository = repository
        self.digests = {}

    def git(self, *args):
        return subprocess.check_output(['git', '--literal-pathspecs', *args], cwd=self.repository)

    def files(self, commit, names, *, modes=None):
        if not re.fullmatch('[0-9a-f]{40}', commit):
            raise ValueError('Expected an exact source commit')
        if not names:
            return {}
        paths = {safe_path(name) for name in names}
        entries = self.git('ls-tree', '-rz', '--full-tree', commit, '--', *sorted(paths))
        result = {}
        for entry in entries.split(b'\0'):
            if not entry:
                continue
            header, raw = entry.split(b'\t', 1)
            mode, kind, oid = header.split()
            name = raw.decode()
            if name not in paths or kind != b'blob' or mode not in (b'100644', b'100755'):
                raise ValueError(f'Expected regular file at {commit}: {name}')
            result[name] = oid
            if modes is not None:
                modes[name] = mode.decode('ascii')
        return result

    def hashes(self, commit, names, *, modes=None):
        members = self.files(commit, names, modes=modes)
        remaining = sorted(set(members.values()) - self.digests.keys())
        if remaining:
            with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=self.repository,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as reader:
                # Read each response before writing again, including large proofs.
                for oid in remaining:
                    reader.stdin.write(oid + b'\n')
                    reader.stdin.flush()
                    header = reader.stdout.readline().split()
                    if len(header) != 3 or header[:2] != [oid, b'blob']:
                        raise ValueError('Missing evidence object')
                    digest = sha256()
                    size = int(header[2])
                    while size:
                        chunk = reader.stdout.read(min(size, 1024*1024))
                        if not chunk:
                            raise ValueError('Truncated evidence object')
                        digest.update(chunk)
                        size -= len(chunk)
                    if reader.stdout.read(1) != b'\n':
                        raise ValueError('Unexpected end of evidence object')
                    self.digests[oid] = digest.hexdigest()
                reader.stdin.close()
                if reader.wait():
                    raise ValueError('Could not inspect evidence objects')
        return {path: self.digests[oid] for path, oid in members.items()}

    def read(self, commit, path):
        oid = self.files(commit, [path]).get(path)
        if not oid:
            raise ValueError(f'Missing record at {commit}: {path}')
        return decode_metadata(self.git('cat-file', 'blob', oid.decode()))


def require_commit(repo, commit):
    if (not re.fullmatch('[0-9a-f]{40}', commit) or
            repo.git('rev-parse', '--verify', commit+'^{commit}').decode().strip() != commit):
        raise ValueError('Expected an exact source commit')


def source_delta(repo, base, commit, *, discover_receipts=False):
    """Discover inputs independently of what older receipts happened to name."""
    require_commit(repo, base)
    if repo.git('rev-list', '--max-count=1', base, '--not', commit, '--'):
        raise ValueError('The comparison base must be an ancestor of the source commit')
    raw = repo.git('diff', '--no-ext-diff', '--no-renames', '--name-only', '-z',
                   base, commit, '--')
    # Keep both sides of moves, fixtures and declarations. Historical results
    # are checked by receipt below. Keep prose separate as in check_change.
    changed = raw.split(b'\0')
    names = sorted(safe_path(p.decode()) for p in changed
                   if p and not p.startswith((b'docs/evidence/', b'docs/log/')))
    docs = [p for p in names if p.endswith('.md') or p == 'LICENSE']
    inputs = sorted(set(names).difference(docs))

    def identities(revision):
        modes = {}
        pins = repo.hashes(revision, inputs, modes=modes)
        return {p: dict(sha256=pin, mode=modes[p]) for p, pin in pins.items()}

    old, new = identities(base), identities(commit)
    delta = dict(base_commit=base, documentation=docs,
                 inputs={p: dict(before=old.get(p), after=new.get(p)) for p in inputs})
    if discover_receipts:
        # Use the same immutable endpoints and no rename detection. In
        # particular, report the old name even when a receipt moved.
        paths = {safe_path(p.decode()) for p in changed
                 if p.startswith(b'docs/evidence/') and p.endswith(b'/change-validation.json')}
        before = set(repo.files(base, paths))
        after = set(repo.files(commit, paths))
        if before | after != paths:
            raise ValueError('Expected regular evidence receipts at the comparison endpoints')
        delta['receipts'] = dict(added=sorted(after - before), modified=sorted(before & after),
                                 removed=sorted(before - after))
    return delta


def review(repository, commit, supplements=(), *, since_commit=None, discover_receipts=False):
    repo = Snapshot(repository)
    require_commit(repo, commit)
    # A shallow boundary looks like the introduction of every unchanged
    # receipt. Its tree may even have matching pins but the issuer is wrong.
    if repo.git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('Receipt attribution requires full Git history')
    if discover_receipts and since_commit is None:
        raise ValueError('Receipt discovery requires --since-commit')
    delta = (source_delta(repo, since_commit, commit, discover_receipts=discover_receipts)
             if since_commit is not None else None)
    queue = repo.read(commit, GOALS)['execution_queue']
    if 'conditional_deployment_blockers' not in queue:
        raise ValueError('Missing deployment conditions')
    record = None
    if 'source_condition_version' in queue:
        origin = safe_path('docs/' + queue['registration'])
        if not origin.startswith('docs/evidence/') or not origin.endswith('/issued.json'):
            raise ValueError('Expected a project issuance receipt')
        record = repo.read(commit, origin)
    groups = []
    for condition in deployment_conditions(queue, record, lambda path: repo.read(commit, path)):
        paths = sorted(set(receipts(condition)))
        if not paths:
            raise ValueError('No source qualification for ' + condition['condition'])
        group = dict(condition=condition['condition'], receipts=paths)
        if 'source_cases' in condition:
            group['source_cases'] = condition['source_cases']
        groups.append(group)
    # Read the shared checks from the same frozen revision as the groups.
    # Older queues rely on the explicit --supplement arguments alone.
    planned = queue.get('next_integrated_release', {}).get('evidence_supplements', [])
    if not isinstance(planned, list) or not all(isinstance(p, str) for p in planned):
        raise ValueError('Expected a list of shared evidence receipts')
    extra = sorted(set(supplements).union(planned))
    for path in extra:
        if not path.startswith('docs/evidence/') or not path.endswith('/change-validation.json'):
            raise ValueError('Expected a project evidence receipt')
        safe_path(path)
    paths = {p for group in groups for p in group['receipts']} | set(extra)
    if discover_receipts:
        # Never discard an explicitly required path, even when it was removed.
        # Discovery contributes references only, not deployment qualifications.
        paths.update(delta['receipts']['added'], delta['receipts']['modified'])
    observed, matches = {}, {}
    for path in sorted(paths):
        row = repo.read(commit, path)
        if (not isinstance(row, dict) or not isinstance(row.get('inputs'), dict) or
                not isinstance(row.get('artifacts'), dict) or not isinstance(row.get('verify'), str) or
                not row['inputs'] or len(row['artifacts']) < 2 or
                row['verify'] not in row['artifacts'] or not row['verify'].endswith('.py') or
                row['inputs'].keys() & row['artifacts'].keys() or
                type(row.get('level')) is not int or row['level'] not in (1, 2)):
            raise ValueError('Malformed evidence mapping: ' + path)
        issued = repo.git('log', '-1', '--no-renames', '--format=%H', commit, '--', path).decode().strip()
        expected = row['inputs'] | row['artifacts']
        original_modes, current_modes = {}, {}
        pins = repo.hashes(issued, {*expected, path}, modes=original_modes)
        receipt = repo.hashes(commit, [path])[path]
        if pins.get(path) != receipt:
            raise ValueError('Evidence revision differs: ' + path)
        for name, digest in expected.items():
            if digest == 'deleted' and name in row['inputs'] and name not in pins:
                continue
            if name not in pins or pins[name] != digest:
                raise ValueError(f'Original input or result differs at {issued}: {name}')
        current = repo.hashes(commit, expected, modes=current_modes)

        def matches_pin(name, pin):
            # A chmod can break a launcher without changing its Git blob.
            return (current.get(name, 'deleted') == pin and
                    original_modes.get(name) == current_modes.get(name))

        def differences(field):
            return sorted(name for name, pin in row[field].items() if not matches_pin(name, pin))

        observed[path] = dict(commit=issued, sha256=receipt, level=row['level'],
                              inputs=len(row['inputs']), artifacts=len(row['artifacts']),
                              changed_inputs=differences('inputs'),
                              changed_artifacts=differences('artifacts'))
        # A matching file is a pointer for review. Do not treat it as a
        # replacement for the original test or its other dependencies.
        if not observed[path]['changed_artifacts']:
            for name, pin in row['inputs'].items():
                if matches_pin(name, pin):
                    matches.setdefault(name, []).append(path)
    changed = {name for record in observed.values() for name in record['changed_inputs']}
    result = dict(source_commit=commit, groups=groups, supplements=extra, receipts=observed,
                  current_input_references={name: matches.get(name, []) for name in sorted(changed)})
    if delta is not None:
        for name, row in delta['inputs'].items():
            row.update(input_references(observed, name, matches.get(name, [])))
        result['source_delta'] = delta
    return result


def input_references(records, name, refs):
    level = level_for(name)
    eligible = [p for p in refs if records[p]['level'] >= level]
    intact = [p for p in eligible if not records[p]['changed_inputs']
              and not records[p]['changed_artifacts']]
    return dict(level=level, references_at_level=eligible, unchanged_at_level=sorted(intact))


def impact(report):
    """Separate full input identity from pointers to specific current files.

    Use the reviewer's normal path levels. A pointer can come from an unrelated
    group or have changed dependencies of its own. Never promote a match to
    acceptance, even when its level meets the minimum for that path.
    """
    records = report['receipts']
    intact = {path for path, row in records.items()
              if not row['changed_inputs'] and not row['changed_artifacts']}
    inputs = {name: input_references(records, name, refs)
              for name, refs in report['current_input_references'].items()}
    groups = []
    for group in report['groups']:
        own = set(group['receipts'])
        changed = {name for p in own for name in records[p]['changed_inputs']}
        groups.append(dict(
            condition=group['condition'],
            unchanged_receipts=sorted(own & intact),
            changed_inputs=sorted(changed),
            changed_artifacts=sorted({x for p in own for x in records[p]['changed_artifacts']}),
            without_level_reference=sorted(n for n in changed if not inputs[n]['references_at_level']),
            outside_group_only=sorted(n for n in changed if inputs[n]['references_at_level']
                                      and own.isdisjoint(inputs[n]['references_at_level']))))
    result = dict(unchanged_receipts=sorted(intact),
                  changed_input_receipts=sorted(p for p, r in records.items() if r['changed_inputs']),
                  changed_artifact_receipts=sorted(p for p, r in records.items() if r['changed_artifacts']),
                  inputs=inputs, groups=groups)
    if 'receipts' in report.get('source_delta', {}):
        # Discovery also sees standalone client work and the preceding
        # registration itself. Show these for triage without adding package
        # requirements. A supplement alone does not assign a scenario.
        delta = report['source_delta']['receipts']
        scoped = {p for group in report['groups'] for p in group['receipts']}
        changed = set(delta['added']) | set(delta['modified'])
        result['ungrouped_l2_receipts'] = sorted(
            p for p in changed - scoped if records[p]['level'] == 2)
        files = report['source_delta']['inputs']
        result['source_inputs'] = dict(
            unchanged_receipt=sorted(n for n, row in files.items() if row['unchanged_at_level']),
            reference_only=sorted(n for n, row in files.items()
                                  if row['references_at_level'] and not row['unchanged_at_level']),
            without_level_reference=sorted(n for n, row in files.items() if not row['references_at_level']))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', required=True, help='Full Git commit with the deployment queue')
    parser.add_argument('--since-commit', help='Compare the full source tree with this exact ancestor, '
                        'including inputs missing from older receipts, except evidence and logs')
    parser.add_argument('--supplement', action='append', default=[],
                        help='Repository-relative receipt from a shared dependency')
    parser.add_argument('--discover-receipts', action='store_true',
                        help='Include added or changed receipts since --since-commit and list removals')
    parser.add_argument('--impact', action='store_true',
                        help='List changed inputs by condition and path level, and ungrouped L2 '
                        'receipts when combined with --discover-receipts')
    args = parser.parse_args()
    if args.discover_receipts and not args.since_commit:
        parser.error('--discover-receipts requires --since-commit')
    report = review(ROOT, args.source_commit, args.supplement, since_commit=args.since_commit,
                    discover_receipts=args.discover_receipts)
    if args.impact:
        report['impact'] = impact(report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
