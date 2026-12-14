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
from tools.ci.check_change import safe_path

GOALS = 'docs/serve-master-goals-v2.json'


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


class Snapshot:
    """Bind each path to a regular Git blob, caching digests across commits."""

    def __init__(self, repository):
        self.repository = repository
        self.digests = {}

    def git(self, *args):
        return subprocess.check_output(['git', '--literal-pathspecs', *args], cwd=self.repository)

    def files(self, commit, names):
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
        return result

    def hashes(self, commit, names):
        members = self.files(commit, names)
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
        return json.loads(self.git('cat-file', 'blob', oid.decode()))


def review(repository, commit, supplements=()):
    repo = Snapshot(repository)
    if (not re.fullmatch('[0-9a-f]{40}', commit) or
            repo.git('rev-parse', '--verify', commit+'^{commit}').decode().strip() != commit):
        raise ValueError('Expected an exact source commit')
    # A shallow boundary looks like the introduction of every unchanged
    # receipt. Its tree may even have matching pins but the issuer is wrong.
    if repo.git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('Receipt attribution requires full Git history')
    queue = repo.read(commit, GOALS)['execution_queue']
    groups = []
    for condition in queue['conditional_deployment_blockers']:
        paths = sorted(set(receipts(condition)))
        if not paths:
            raise ValueError('No source qualification for ' + condition['condition'])
        groups.append(dict(condition=condition['condition'], receipts=paths))
    extra = sorted(set(supplements))
    for path in extra:
        if not path.startswith('docs/evidence/') or not path.endswith('/change-validation.json'):
            raise ValueError('Expected a project evidence receipt')
        safe_path(path)
    paths = {p for group in groups for p in group['receipts']} | set(extra)
    observed, matches = {}, {}
    for path in sorted(paths):
        row = repo.read(commit, path)
        issued = repo.git('log', '-1', '--no-renames', '--format=%H', commit, '--', path).decode().strip()
        expected = row['inputs'] | row['artifacts']
        if (not row['inputs'] or len(row['artifacts']) < 2 or
                row['verify'] not in row['artifacts'] or not row['verify'].endswith('.py') or
                row['inputs'].keys() & row['artifacts'].keys() or
                type(row['level']) is not int or row['level'] not in (1, 2)):
            raise ValueError('Malformed evidence mapping: ' + path)
        pins = repo.hashes(issued, {*expected, path})
        receipt = repo.hashes(commit, [path])[path]
        if pins.get(path) != receipt:
            raise ValueError('Evidence revision differs: ' + path)
        for name, digest in expected.items():
            if digest == 'deleted' and name in row['inputs'] and name not in pins:
                continue
            if name not in pins or pins[name] != digest:
                raise ValueError(f'Original input or result differs at {issued}: {name}')
        current = repo.hashes(commit, expected)

        def differences(field):
            return sorted(name for name, pin in row[field].items() if current.get(name, 'deleted') != pin)

        observed[path] = dict(commit=issued, sha256=receipt, level=row['level'],
                              inputs=len(row['inputs']), artifacts=len(row['artifacts']),
                              changed_inputs=differences('inputs'),
                              changed_artifacts=differences('artifacts'))
        # A matching file is a pointer for review. Do not treat it as a
        # replacement for the original test or its other dependencies.
        if not observed[path]['changed_artifacts']:
            for name, pin in row['inputs'].items():
                if current.get(name) == pin:
                    matches.setdefault(name, []).append(path)
    changed = {name for record in observed.values() for name in record['changed_inputs']}
    return dict(source_commit=commit, groups=groups, supplements=extra, receipts=observed,
                current_input_references={name: matches.get(name, []) for name in sorted(changed)})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', required=True, help='Full Git commit with the deployment queue')
    parser.add_argument('--supplement', action='append', default=[],
                        help='Repository-relative receipt from a shared dependency')
    args = parser.parse_args()
    print(json.dumps(review(ROOT, args.source_commit, args.supplement), indent=2, ensure_ascii=False))
