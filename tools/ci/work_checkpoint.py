"""Save a local handoff or compare it with the current checkout. Never replay commands."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FORMAT = 'q4t-work-checkpoint-v1'


def checkout(root, base):
    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', *args], cwd=root)

    def resolve(ref):
        return git('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()

    head = resolve('HEAD')
    branch = git('rev-parse', '--abbrev-ref', 'HEAD').decode().strip()
    upstream = resolve(base) if base else None
    dirty = bool(git('status', '--porcelain=v1', '-z', '--untracked-files=normal'))
    if resolve('HEAD') != head:
        raise ValueError('HEAD changed while inspecting the worktree')
    return dict(root=str(root.resolve()), branch=branch, head=head, dirty=dirty,
                base=base, base_commit=upstream)


def location(root, name, *, create=False):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}', name):
        raise ValueError('Use a short alphanumeric checkpoint name without directories')
    path = root
    for folder in ('.q4t-work', 'checkpoints'):
        path = path / folder
        if path.is_symlink():
            raise ValueError('Checkpoint directories must be local')
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
    target = path / (name + '.json')
    if target.is_symlink():
        raise ValueError('Checkpoint cannot be a link')
    return target


def validate(data):
    if data['format'] != FORMAT or type(data['paused']) is not bool:
        raise ValueError('Unknown checkpoint or pause state')
    if not isinstance(data['pending'], list):
        raise ValueError('Expected pending operations')
    state = data['checkout']
    if type(state['dirty']) is not bool or (state['base'] is None) != (state['base_commit'] is None):
        raise ValueError('Incomplete worktree state')
    for message in (data['verified'], data['next'], *data['pending']):
        if not isinstance(message, str) or not message.strip():
            raise ValueError('Expected a non-empty handoff note')


def save(root, name, verified, followup, *, pending=(), paused=False, base=None):
    data = dict(format=FORMAT, saved=datetime.now(timezone.utc).isoformat(),
                checkout=checkout(root, base), verified=verified, next=followup,
                pending=list(pending), paused=paused)
    validate(data)
    target = location(root, name, create=True)
    # Publish a complete file once. A concurrent writer cannot replace this record.
    with tempfile.NamedTemporaryFile(mode='w', dir=target.parent, encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, target)
    return target


def review(root, name):
    target = location(root, name)
    if not target.is_file():
        raise ValueError('No local checkpoint: ' + name)
    data = json.loads(target.read_bytes())
    validate(data)
    previous = data['checkout']
    current = checkout(root, previous['base'])
    changes = [field for field in ('root', 'branch', 'head', 'base_commit')
               if current[field] != previous[field]]
    if previous['dirty'] or current['dirty']:
        changes.append('uncommitted')
    if data['pending']:
        changes.append('pending')
    result = 'review' if changes else 'unchanged'
    if data['paused']:
        result = 'paused'
    return dict(result=result, changes=changes, saved=data['saved'], verified=data['verified'],
                pending=data['pending'], next=data['next'], previous=previous, current=current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    write = sub.add_parser('save', help='Use a new name for each handoff')
    write.add_argument('name')
    write.add_argument('--verified', required=True, help='Last confirmed result and its evidence')
    write.add_argument('--next', required=True, help='Next independent action, as a note')
    write.add_argument('--base', help='Local ref to compare on review, e.g. origin/main')
    write.add_argument('--pending', action='append', default=[], help='In-flight effect to reconcile')
    write.add_argument('--paused', action='store_true', help='Record an existing explicit pause')
    sub.add_parser('review', help='Compare local facts without changing state').add_argument('name')
    args = parser.parse_args()
    try:
        if args.action == 'save':
            print(save(ROOT, args.name, args.verified, args.next, pending=args.pending,
                       paused=args.paused, base=args.base))
            return 0
        report = review(ROOT, args.name)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return {'unchanged': 0, 'review': 1, 'paused': 3}[report['result']]
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    raise SystemExit(main())
