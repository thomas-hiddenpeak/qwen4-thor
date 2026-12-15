"""Build or check the standalone Chat/Responses readers from one committed tree.

The trust anchor is the operator's reviewed Git commit. No historical code,
model, deployment registry or client SDK is loaded.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci.check_change import file_digest
from tools.ci.release_evidence import GOALS, Snapshot, require_commit

PACKAGE = 'q4t-chat-responses-handoff.tar.gz'
FILES = (
    'LICENSE',
    'tools/examples/chat_client.py',
    'tools/examples/deadline_http.py',
    'tools/examples/js/chat_client.mjs',
    'tools/examples/js/node_transport.mjs',
    'tools/serve_responses/stream_client.d.mts',
    'tools/serve_responses/stream_client.mjs',
    'tools/serve_responses/stream_client.py',
)


def identities(repo, commit):
    require_commit(repo, commit)
    handoff = repo.read(commit, GOALS)['execution_queue']['chat_responses_client_handoff']
    guide = handoff['reader_delivery']
    digest = handoff['sha256']
    if (handoff['state'] != 'source_and_standalone_verified' or handoff['package'] != PACKAGE
            or not re.fullmatch(r'evidence/[a-z0-9-]+/README\.md', guide)
            or not re.fullmatch('[a-f0-9]{64}', digest)):
        raise ValueError('Expected a verified standalone Chat and Responses delivery')
    stage = 'docs/' + guide.removesuffix('README.md')
    readback = stage + 'readback.json'
    receipt = repo.read(commit, stage + 'change-validation.json')
    records = [readback, 'docs/' + guide]
    if repo.hashes(commit, records) != {p: receipt['artifacts'][p] for p in records}:
        raise ValueError('Client proof or guide differs from the recorded evidence')
    proof = repo.read(commit, readback)
    sources = repo.hashes(commit, FILES)
    if (set(sources) != set(FILES) or sources != proof['files']
            or sources != {p: receipt['inputs'][p] for p in FILES}
            or digest != proof['final_archive_sha256']):
        raise ValueError('Client sources or archive identity differ from the verified delivery')
    return digest, sources


def archive(repo, commit):
    # The tree form excludes commit metadata. Fix timestamp, modes and gzip header.
    data = repo.git('-c', 'tar.umask=0002', 'archive', '--format=tar',
                    '--mtime=2000-01-01T00:00:00Z', commit + '^{tree}', '--', *FILES)
    return subprocess.check_output(['gzip', '-n', '-6'], input=data,
                                   env={k: v for k, v in os.environ.items() if k != 'GZIP'})


def verify_archive(stream, digest, sources):
    if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
        raise ValueError('Archive SHA-256 does not match the verified delivery')
    # Check the compressed bytes before opening. Never extract to the filesystem.
    seen = set()
    directories = {str(p) for name in sources for p in Path(name).parents if p != Path('.')}
    stream.seek(0)
    with tarfile.open(fileobj=stream, mode='r:gz') as members:
        for item in members:
            if item.isdir() and item.name in directories:
                continue
            if not item.isfile() or item.name not in sources or item.name in seen:
                raise ValueError(f'Unexpected archive member {item.name!r}')
            if hashlib.file_digest(members.extractfile(item), 'sha256').hexdigest() != sources[item.name]:
                raise ValueError(f'Client file differs from source {item.name!r}')
            seen.add(item.name)
    if seen != sources.keys():
        raise ValueError('Incomplete standalone client archive')


def publish(root, data, digest):
    directory = root / 'build' / 'clients' / digest
    if directory.resolve() != directory:
        raise ValueError('Refusing a redirected client output directory')
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / PACKAGE
    # A concurrent or interrupted invocation must not overwrite an existing copy.
    with tempfile.NamedTemporaryFile(dir=directory) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or file_digest(target) != digest:
                raise ValueError(f'Refusing to replace {target}') from None
    return target


def run(root, source_commit=None, check=None):
    repo = Snapshot(root)
    commit = (repo.git('rev-parse', '--verify', 'HEAD').decode().strip()
              if source_commit is None else source_commit)
    digest, sources = identities(repo, commit)
    if check is None:
        data = archive(repo, commit)
        verify_archive(io.BytesIO(data), digest, sources)
        path = publish(root, data, digest)
    else:
        if not check.is_file() or check.is_symlink():
            raise ValueError('Expected a regular archive file')
        with check.open('rb') as stream:
            verify_archive(stream, digest, sources)
        path = check
    return dict(commit=commit, archive=str(path), sha256=digest, files=len(sources))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', help='Exact Git commit ID (default: HEAD)')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--build', action='store_true', help='Write under build/clients/<sha256>/')
    action.add_argument('--check', type=Path, metavar='ARCHIVE', help='Read only')
    args = parser.parse_args()
    try:
        result = run(ROOT, args.source_commit, args.check)
    except (KeyError, ValueError, TypeError, OSError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
