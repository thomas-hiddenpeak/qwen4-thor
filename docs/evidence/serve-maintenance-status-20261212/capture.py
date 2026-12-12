"""Capture a read-only native inquiry and seals of the stopped state on either side."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import time


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def snapshot(state, build):
    files = {str(path.relative_to(state)): sha(path)
             for path in state.rglob('*.json') if 'runs' not in path.relative_to(state).parts}
    policy = json.loads((state / 'service-publication/policy.json').read_bytes())['state']['policy']
    ledger = json.loads((state / 'ledger.json').read_bytes())['state']
    runs = sorted(p.name for p in (state / 'runs').iterdir())
    aliases = {name: [str((build / name).resolve(strict=True)), sha(build / name)]
               for name in ('q4t', 'service/manifest.json', 'service.release.json')}
    return dict(state_files=len(files), state_sha256=digest(files), runs=len(runs),
                runs_sha256=digest(runs), aliases_sha256=digest(aliases), desired=ledger['desired'],
                publication_revision=policy['revision'], phase=policy['phase'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('state', 'entry', 'manager-manifest', 'model-history', 'out'):
        p.add_argument('--'+name, required=True, type=Path)
    args = p.parse_args()
    state = args.state.resolve(strict=True)
    desc = json.loads((state / 'service.json').read_bytes())
    before = snapshot(state, state.parent)
    assert before['desired'] == 'STOPPED' and before['phase'] == 'stable'
    command = [str(args.entry), 'service', 'maintenance-status', '--state', str(state),
               '--package', desc['package'], '--manifest-sha256', desc['manifest_sha256'],
               '--model-history', str(args.model_history), '--model-history-sha256', sha(args.model_history)]
    start = time.monotonic()
    result = subprocess.run(command, capture_output=True, timeout=1600)
    seconds = round(time.monotonic() - start, 3)
    args.out.mkdir(mode=0o700)
    (args.out / 'stdout').write_bytes(result.stdout)
    (args.out / 'stderr').write_bytes(result.stderr)
    assert result.returncode == 0, result.stderr[-400:]
    inquiry = json.loads(result.stdout)
    after = snapshot(state, state.parent)
    assert before == after and inquiry['desired'] == 'STOPPED' and inquiry['model_actions'] is False
    assert inquiry['deleted_files'] == 0 and inquiry['manifest_sha256'] == desc['manifest_sha256']
    assert inquiry['publication_revision'] == before['publication_revision']
    summary = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
        entry_sha256=sha(args.entry), manager_sha256=sha(args.manager_manifest),
        model_history_sha256=sha(args.model_history), stdout_sha256=sha(args.out / 'stdout'),
        stderr_sha256=sha(args.out / 'stderr'), exit_code=result.returncode, seconds=seconds,
        before=before, after=after)
    (args.out / 'capture.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
