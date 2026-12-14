"""Plan and check inheritance of directly linked objects in a Thor L2 build."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess


SERVER = 'CMakeFiles/q4t_server.dir/'
RUNTIME = 'libq4t_runtime.a'
MEMORY = 'src/runtime/system_memory.cpp'
MEMORY_OBJ = 'CMakeFiles/q4t_runtime.dir/' + MEMORY + '.o'
OUTPUTS = {'q4t': 'candidate_engine', 'q4t-ingress': 'ingress',
           'libq4t_server.a': 'lib',
           'identity/generated/q4t/server/chat_protocol_sources.json': 'candidate_sources_sha256'}


def digest(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) is not None


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def runtime_change(record):
    """Only a system_memory member replacement has a reviewed build recipe."""
    rebuilt = record['recompiled']
    members = [p for p in rebuilt if p.startswith('CMakeFiles/q4t_runtime.dir/')]
    changes = record.get('changed', {})
    if not isinstance(changes, dict):
        raise ValueError('Invalid source changes for native build')
    delta = changes.get(MEMORY)
    if not members and 'runtime_rebuild' not in record and delta is None:
        return None
    data = record.get('runtime_rebuild')
    if (members != [MEMORY_OBJ] or RUNTIME in record['retained']
            or not isinstance(delta, list) or len(delta) != 2
            or not all(map(digest, delta)) or delta[0] == delta[1]
            or not isinstance(data, dict)
            or set(data) != {'parent', 'candidate', 'prior_member',
                             'built_member', 'unchanged_member'}
            or not all(map(digest, data.values()))
            or data['parent'] == data['candidate']
            or data['prior_member'] == data['built_member']):
        raise ValueError('Invalid incremental runtime archive replacement')
    return data


def link_inputs(record):
    """The parent archive carries q4t_server members, never main or ingress."""
    rebuilt, kept = record['recompiled'], record['retained']
    if (not isinstance(rebuilt, list) or not isinstance(kept, dict)
            or not all(isinstance(p, str) and p.endswith('.o') for p in rebuilt)
            or len(rebuilt) != len(set(rebuilt)) or set(rebuilt).intersection(kept)
            or not all(digest(v) for v in kept.values())
            or not all(digest(record.get(key)) for key in (*OUTPUTS.values(), 'candidate_protocol'))):
        raise ValueError('Invalid or overlapping native link inputs')
    for name in [*rebuilt, *kept]:
        path = PurePosixPath(name)
        if not path.parts or path.is_absolute() or '..' in path.parts or str(path) != name:
            raise ValueError(f'Invalid native input path {name}')
    runtime_change(record)
    return {obj for obj in rebuilt if not obj.startswith(SERVER) and obj != MEMORY_OBJ}


def reusable(parent, pins, directory):
    """Find byte-identical direct objects. Newly affected inputs still need compilation."""
    if directory is None:
        return {}
    hits = {}
    for obj in sorted(link_inputs(parent)):
        path = directory / obj
        if (digest(pins.get(obj)) and path.is_file() and path.resolve().is_relative_to(directory.resolve())
                and file_digest(path) == pins[obj]):
            hits[obj] = pins[obj]
    return hits


def check_parent(parent, candidate):
    for left, right in [('candidate_engine', 'prior'), ('candidate_protocol', 'prior_protocol'),
                        ('lib', 'previous_archive')]:
        if not digest(parent.get(left)) or parent[left] != candidate.get(right):
            raise ValueError(f'Wrong incremental parent for {right}')


def check(parent, candidate, pins=None):
    check_parent(parent, candidate)
    required = link_inputs(parent)
    direct = link_inputs(candidate)
    pins = pins or {}
    reused = {obj: pins[obj] for obj in required - direct if digest(pins.get(obj))
              and pins[obj] == candidate['retained'].get(obj)}
    if missing := required - direct - reused.keys():
        raise ValueError('Rebuild separately linked objects: ' + ', '.join(sorted(missing)))
    # A previously retained object may have become affected by this change.
    # The rebuild must account for it exactly once. Do not accept a different
    # seed's objects or libraries under the same path.
    previous = dict(parent['retained'])
    old, new = runtime_change(parent), runtime_change(candidate)
    if old:
        previous[RUNTIME] = old['candidate']
    if new:
        if (new['parent'] != previous.pop(RUNTIME, None) or
                (old and (old['built_member'] != new['prior_member'] or
                          old['unchanged_member'] != new['unchanged_member']))):
            raise ValueError('Wrong incremental runtime archive parent')
    if direct - required - previous.keys():
        raise ValueError('Direct link inputs changed outside the incremental build')
    retained = {k: v for k, v in previous.items() if k not in direct}
    if candidate['retained'] != (retained | reused):
        raise ValueError('Retained link inputs differ from the parent')
    return sorted(required - reused.keys())


def check_runtime_members(archive, proof, *, parent):
    key = 'parent' if parent else 'candidate'
    if file_digest(archive) != proof[key]:
        raise ValueError(f'Changed runtime archive: {key}')
    members = {'memory_budget.cpp.o': proof['unchanged_member'],
               'system_memory.cpp.o': proof['prior_member' if parent else 'built_member']}
    names = subprocess.check_output(['ar', 't', archive], timeout=5, text=True)
    if names.splitlines() != list(members):
        raise ValueError('Unexpected runtime archive layout')
    for name, pin in members.items():
        data = subprocess.check_output(['ar', 'p', archive, name], timeout=5)
        if hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f'Changed runtime archive member: {name}')


def check_files(root, record):
    """Bind the checked manifest to the executable, ingress, archive and source list."""
    path = PurePosixPath(record['candidate_path'])
    if (path.name != 'q4t' or path.is_absolute() or '..' in path.parts
            or path.parts[0] not in ('build', '.q4t-work')):
        raise ValueError('Expected a local candidate build')
    expected = {name: record[field] for name, field in OUTPUTS.items()}
    runtime = runtime_change(record)
    if runtime:
        expected.update({RUNTIME: runtime['candidate'], MEMORY_OBJ: runtime['built_member']})
    for name, pin in expected.items():
        file = root / path.parent / name
        if not file.resolve(strict=True).is_relative_to(root.resolve()):
            raise ValueError(f'Build output outside the checkout: {name}')
        if file_digest(file) != pin:
            raise ValueError(f'Changed build output: {name}')
    if runtime:
        archive = root / path.parent / RUNTIME
        check_runtime_members(archive, runtime, parent=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, required=True)
    parser.add_argument('--parent-runtime', type=Path,
                        help='Previous runtime archive when replacing system_memory.cpp.o')
    parser.add_argument('--reuse-from', type=Path, help='Object directory to check against parent intermediates.json')
    parser.add_argument('--candidate', type=Path, help='Also check both builds before obtaining a lease')
    args = parser.parse_args()
    parent = json.loads(args.parent.read_bytes())
    candidate = json.loads(args.candidate.read_bytes()) if args.candidate else None
    manifest = args.parent.with_name('intermediates.json')
    pins = json.loads(manifest.read_bytes()) if args.reuse_from and manifest.is_file() else {}
    hits = reusable(parent, pins, args.reuse_from)
    required = sorted(link_inputs(parent) - hits.keys())
    if args.candidate:
        required = check(parent, candidate, hits)
        hits = {name: sha for name, sha in hits.items() if name not in required}
        root = Path(__file__).resolve().parents[2]
        for row in (parent, candidate):
            check_files(root, row)
        if runtime := runtime_change(candidate):
            archive = args.parent_runtime or root / Path(parent['candidate_path']).parent / RUNTIME
            check_runtime_members(archive, runtime, parent=True)
            sources = next(name for name, key in OUTPUTS.items() if key == 'candidate_sources_sha256')
            delta = [json.loads((root / Path(row['candidate_path']).parent / sources).read_bytes())[MEMORY]
                     for row in (parent, candidate)]
            if candidate['changed'][MEMORY] != delta:
                raise ValueError('Runtime source identities differ from both manifests')
    print(json.dumps(dict(rebuild_direct=required, reuse_direct=hits,
                          files_verified=bool(args.candidate)), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error
