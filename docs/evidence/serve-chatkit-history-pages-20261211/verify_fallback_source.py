"""Verify an independent rollback source using the repository's published base commit."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(directory, *args, input_data=None, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['LC_ALL'] = 'C'
    return subprocess.run(['git', '-C', directory, *args], env=env,
                          input=input_data, capture_output=True, check=check,
                          timeout=480)


def verify(repo, assets, packages, scratch, increment=None):
    sealed = json.loads(packages.read_bytes())['programs']['fallback']
    bundle = assets / 'fallback-source.bundle'
    manifest = assets / 'fallback-source-files.json.gz'
    blob = bundle.read_bytes()
    header = blob.split(b'\n\n', 1)[0].decode('utf-8').splitlines()
    require(len(header) == 3 and header[0] == '# v2 git bundle', 'Unexpected bundle structure')
    base = header[1].split()[0].removeprefix('-')
    head = sealed['native_source']
    ref = 'refs/heads/history-pages'
    require(header[1].startswith('-') and len(base) == 40
            and header[2] == head+' '+ref, 'Unexpected prerequisite or restored program')
    git(repo, 'merge-base', '--is-ancestor', base, 'HEAD')
    content = gzip.decompress(manifest.read_bytes())
    digest = hashlib.sha256(content).hexdigest()
    require(digest == sealed['source_inventory'], 'Source inventory changed')
    expected = json.loads(content)
    require(len(expected) == 1124, 'Source inventory is incomplete')
    common = Path(git(repo, 'rev-parse', '--path-format=absolute',
                      '--git-common-dir').stdout.decode().strip())
    scratch.mkdir(exist_ok=True, parents=True)
    old_increment = None
    with tempfile.TemporaryDirectory(dir=scratch) as temporary:
        database = Path(temporary)
        git(database, 'init', '--bare', '--quiet')
        git(database, 'fetch', '--quiet', '--no-tags', '--depth=1', common.as_uri(),
            base+':refs/heads/public-base')
        require(not (database/'objects/info/alternates').exists(), 'Borrowed object store')
        require(git(database, 'rev-list', '--all').stdout.decode().splitlines() == [base],
                'A commit other than the published base was imported')
        require(git(database, 'cat-file', '-e', head+'^{commit}', check=False).returncode != 0,
                'Rollback commit already existed before recovery')
        if increment is not None:
            old_header = increment.read_bytes().split(b'\n\n',1)[0].decode().splitlines()
            previous = old_header[1].split()[0].removeprefix('-')
            rejected = git(database, 'bundle', 'verify', increment.resolve(), check=False)
            require(previous != base and rejected.returncode != 0 and previous.encode() in rejected.stderr,
                    'The old local prerequisite was unexpectedly present')
            raw_increment = increment.read_bytes()
            old_increment = dict(prerequisite=previous, bytes=len(raw_increment),
                                 sha256=hashlib.sha256(raw_increment).hexdigest(),
                                 rejected_in_base_only_checkout=True)
        git(database, 'bundle', 'verify', bundle)
        git(database, 'fetch', '--quiet', '--no-tags', bundle, ref+':refs/heads/restored')
        restored = git(database, 'rev-parse', 'refs/heads/restored').stdout.decode().strip()
        require(restored == head, 'Recovered a different program')
        git(database, 'merge-base', '--is-ancestor', base, restored)
        tree = git(database, 'rev-parse', head+'^{tree}').stdout.decode().strip()
        commits = git(database, 'rev-list', '--reverse', base+'..'+head).stdout.decode().splitlines()
        listing = git(database, 'ls-tree', '-rz', '--full-tree', head,
                      '--', *expected).stdout.split(b'\0')
        objects = {}
        for line in filter(None, listing):
            info, path = line.split(b'\t', 1)
            _, kind, object_id = info.split()
            require(kind == b'blob', 'Non-file input in recovered tree')
            objects[path.decode()] = object_id
        require(set(objects) == set(expected), 'Recovered paths differ from the certified inputs')
        stream = io.BytesIO(git(database, 'cat-file', '--batch',
                                input_data=b''.join(objects[n]+b'\n' for n in expected)).stdout)
        for name, checksum in expected.items():
            object_id, kind, size = stream.readline().split()
            require(kind == b'blob' and object_id == objects[name], 'Unexpected Git blob')
            raw = stream.read(int(size))
            require(stream.read(1) == b'\n' and hashlib.sha256(raw).hexdigest() == checksum,
                    'Recovered source content differs at '+name)
        require(stream.read() == b'', 'Unexpected trailing source bytes')
    result = dict(public_prerequisite=base, restored=head, tree=tree, new_commits=commits,
                source_files=len(objects), source_inventory_sha256=digest,
                bundle_sha256=hashlib.sha256(blob).hexdigest(), bundle_bytes=len(blob),
                compressed_inventory_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
                fallback_binary=sealed['binary'], fallback_package=sealed['manifest'],
                isolated_repository=True, local_alternates=False, model_starts=0)
    if old_increment is not None:
        result['original_increment'] = old_increment
    return result


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, default=Path.cwd())
    parser.add_argument('--packages', type=Path, default=here/'packages.json')
    parser.add_argument('--scratch', type=Path)
    parser.add_argument('--check-increment', type=Path)
    args = parser.parse_args()
    repo = Path(git(args.repository.resolve(), 'rev-parse',
                    '--show-toplevel').stdout.decode().strip())
    work = args.scratch or repo/'build'
    record = verify(repo, here, args.packages.resolve(), work.resolve(), args.check_increment)
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
