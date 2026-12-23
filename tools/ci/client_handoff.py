"""Build or check the standalone Chat/Responses readers from one committed tree.

The trust anchor is the operator's reviewed Git commit. No historical code,
model, deployment registry or client SDK is loaded.
"""
import argparse
from contextlib import ExitStack
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import NamedTuple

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


# The opt-in package is versioned separately. Never mix today's stream
# reader with a previously qualified write or follow-up helper.
FOLLOWUP_PACKAGE = 'q4t-responses-tool-followup.tar.gz'
FOLLOWUP_FILES = ('LICENSE',) + tuple(
    f'tools/serve_responses/{module}.{suffix}'
    for module in ('stream_client', 'tool_input_recovery', 'write_client')
    for suffix in ('d.mts', 'mjs', 'py')
)
PROJECT_TITLE_PACKAGE = 'q4t-responses-project-title.tar.gz'
PROJECT_TITLE_FILES = tuple(dict.fromkeys(FILES + FOLLOWUP_FILES + (
    'tools/examples/response_project_title.py',
    'tools/examples/js/response_project_title.mjs',
)))


class PinnedClient(NamedTuple):
    key: str
    package: str
    files: tuple[str, ...]
    name: str


FOLLOWUP = PinnedClient('tool_followup_client_handoff', FOLLOWUP_PACKAGE, FOLLOWUP_FILES, 'tool follow-up')
PROJECT_TITLE = PinnedClient('project_title_client_handoff', PROJECT_TITLE_PACKAGE, PROJECT_TITLE_FILES, 'project title')


def _delivery(repo, commit, handoff, *, files=FILES, package=PACKAGE):
    """Verify the archived file list against its own receipt, even for a prior version."""
    guide = handoff['reader_delivery']
    digest = handoff['sha256']
    if (handoff['state'] != 'source_and_standalone_verified' or handoff['package'] != package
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
    sources = proof['files']
    if (not isinstance(sources, dict) or set(sources) != set(files)
            or any(not re.fullmatch('[a-f0-9]{64}', v) for v in sources.values())
            or sources != {p: receipt['inputs'][p] for p in files}
            or digest != proof['final_archive_sha256']):
        raise ValueError('Client sources or archive identity differ from the verified delivery')
    return proof, receipt


def _current(repo, commit, handoff):
    proof, receipt = _delivery(repo, commit, handoff)
    if repo.hashes(commit, FILES) != proof['files']:
        raise ValueError('Client sources differ from the verified delivery')
    return proof, receipt


def identities(repo, commit):
    require_commit(repo, commit)
    handoff = repo.read(commit, GOALS)['execution_queue']['chat_responses_client_handoff']
    proof, _ = _current(repo, commit, handoff)
    return handoff['sha256'], proof['files']


def delivery_pair(repo, commit, queue):
    """Report recorded deliveries only. Neither archive nor installation is read."""
    # Older snapshots predate the reproducible eight-file client handoff.
    if not repo.files(commit, ['tools/ci/client_handoff.py']):
        return None
    current = queue['chat_responses_client_handoff']
    previous = queue['chat_responses_client_handoff_previous']
    proof, receipt = _current(repo, commit, current)
    _delivery(repo, commit, previous)
    path = 'docs/' + previous['reader_delivery'].removesuffix('README.md') + 'readback.json'
    if (current['prior_reader_delivery'] != previous['reader_delivery']
            or current['prior_sha256'] != previous['sha256']
            or proof['previous_archive_sha256'] != previous['sha256']
            or receipt['inputs'].get(path) != repo.hashes(commit, [path])[path]):
        raise ValueError('Standalone client rollback differs from the current delivery receipt')

    def entry(row):
        return dict(sha256=row['sha256'], guide='docs/' + row['reader_delivery'])

    return dict(current=entry(current), previous=entry(previous), files=len(FILES),
                package=PACKAGE, archives_checked=False)


def _pinned_sources(repo, commit, row, client):
    proof, _ = _delivery(repo, commit, row, files=client.files, package=client.package)
    pinned = row['source_commit']
    if not re.fullmatch('[a-f0-9]{40}', pinned) or pinned != proof['source_commit']:
        raise ValueError(f'{client.name.capitalize()} source commit differs from its receipt')
    # A shallow checkout can verify a received archive from the release
    # records even when the original source commit is outside its history.
    return proof['files']


def _matches(repo, commit, sources):
    # All distributed files are non-executable. Git archive preserves
    # the execute bit even when the content hash has not changed.
    modes = {}
    return (repo.hashes(commit, sources, modes=modes) == sources
            and set(modes.values()) == {'100644'})


def pinned_delivery(repo, commit, queue, client):
    if client.key not in queue:
        return None
    row = queue[client.key]
    sources = _pinned_sources(repo, commit, row, client)
    return dict(package=client.package, sha256=row['sha256'], files=len(sources),
                guide='docs/' + row['reader_delivery'], source_commit=row['source_commit'],
                matches_tree=_matches(repo, commit, sources), archives_checked=False)


def followup_delivery(repo, commit, queue):
    return pinned_delivery(repo, commit, queue, FOLLOWUP)


def archive(repo, commit, files=FILES):
    # The tree form excludes commit metadata. Fix timestamp, modes and gzip header.
    data = repo.git('-c', 'tar.umask=0002', 'archive', '--format=tar',
                    '--mtime=2000-01-01T00:00:00Z', commit + '^{tree}', '--', *files)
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


def publish(root, data, digest, package=PACKAGE):
    directory = root / 'build' / 'clients' / digest
    if directory.resolve() != directory:
        raise ValueError('Refusing a redirected client output directory')
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / package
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


def verify_files(directory, sources):
    """Check only the listed files in a stable extraction or source tree."""
    # The paths come from the fixed client allowlist. Open each component
    # relative to the previous directory, never following an application link.
    if not directory:
        raise ValueError('Expected a client directory')
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as opened:
        root = os.open(Path(directory), flags | os.O_DIRECTORY)
        opened.callback(os.close, root)
        parents = {Path('.'): root}
        for name, expected in sorted(sources.items()):
            path = Path(name)
            for folder in reversed(path.parents):
                if folder not in parents:
                    fd = os.open(folder.name, flags | os.O_DIRECTORY, dir_fd=parents[folder.parent])
                    opened.callback(os.close, fd)
                    parents[folder] = fd
            parent = parents[path.parent]
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o111:
                raise ValueError(f'Expected a non-executable regular client file {name!r}')
            fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or not os.path.samestat(info, before):
                    raise ValueError(f'Client file changed while opening {name!r}')
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                after = os.fstat(fd)
                if (digest != expected or before.st_ctime_ns != after.st_ctime_ns
                        or after.st_mode & 0o111):
                    raise ValueError(f'Client file differs from the selected delivery {name!r}')


def run(root, source_commit=None, check=None, *, tool_followup=False, project_title=False,
        check_files=None):
    if check_files is not None and check is not None:
        raise ValueError('Choose either an archive or a directory')
    if tool_followup and project_title:
        raise ValueError('Choose one standalone client package')
    client = PROJECT_TITLE if project_title else FOLLOWUP if tool_followup else None
    repo = Snapshot(root)
    commit = (repo.git('rev-parse', '--verify', 'HEAD').decode().strip()
              if source_commit is None else source_commit)
    source = commit
    if client:
        require_commit(repo, commit)
        row = repo.read(commit, GOALS)['execution_queue'].get(client.key)
        if row is None:
            raise ValueError(f'No standalone {client.name} package at this commit')
        sources = _pinned_sources(repo, commit, row, client)
        digest, package = row['sha256'], client.package
        if check is None and check_files is None:
            # Prefer the pinned tree, including its Git archive attributes.
            # A depth-limited checkout can also reproduce the exact bytes
            # locally. The final archive digest remains mandatory either way.
            shallow = repo.git('rev-parse', '--is-shallow-repository').strip() == b'true'
            if not shallow or not _matches(repo, commit, sources):
                source = row['source_commit']
                require_commit(repo, source)
                if not _matches(repo, source, sources):
                    raise ValueError(f'Pinned {client.name} sources differ from the receipt')
    else:
        digest, sources = identities(repo, commit)
        package = PACKAGE
    if check_files is not None:
        verify_files(check_files, sources)
        return dict(commit=commit, package=package, directory=str(check_files), files=len(sources),
                    source_commit=row['source_commit'] if client else commit,
                    expected_archive_sha256=digest, archives_checked=False)
    if check is None:
        data = archive(repo, source, tuple(sources))
        verify_archive(io.BytesIO(data), digest, sources)
        path = publish(root, data, digest, package)
    else:
        if not check.is_file() or check.is_symlink():
            raise ValueError('Expected a regular archive file')
        with check.open('rb') as stream:
            verify_archive(stream, digest, sources)
        path = check
    result = dict(commit=commit, archive=str(path), sha256=digest, files=len(sources))
    if client:
        result['source_commit'] = row['source_commit']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', help='Exact Git commit recording the delivery (default: HEAD)')
    package = parser.add_mutually_exclusive_group()
    package.add_argument('--tool-followup', action='store_true',
                         help='Use the separately qualified Responses tool follow-up client')
    package.add_argument('--project-title', action='store_true',
                         help='Include the project title and citation checks with the Responses tool client')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--build', action='store_true', help='Write under build/clients/<sha256>/')
    action.add_argument('--check', type=Path, metavar='ARCHIVE', help='Read only')
    action.add_argument('--check-files', metavar='DIRECTORY',
                        help='Read only the listed client files in a stable source or extraction directory')
    args = parser.parse_args()
    try:
        result = run(ROOT, args.source_commit, args.check, tool_followup=args.tool_followup,
                     project_title=args.project_title, check_files=args.check_files)
    except (KeyError, ValueError, TypeError, OSError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
