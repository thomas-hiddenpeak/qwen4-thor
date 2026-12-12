"""Compare the source manager with retained native qualification outputs on stopped states."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess

HERE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root):
    state = {str(p.relative_to(root)): sha(p) for p in root.rglob('*.json')}
    return {'files': len(state), 'sha256': hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()}


def capture(root, entry, work):
    release = json.loads((HERE.parent / 'serve-chat-uploads-release-20261212/issued.json').read_bytes())['publication']
    result = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                  manager_sha256=sha(entry.parent / 'service-tools/current/manifest.json'), roles={})
    for role in ('primary', 'fallback'):
        package = (root / 'paired' / role / 'bundle').resolve(strict=True)
        base = root / 'qualified-states' / role
        state = base / 'service-state'
        digest = sha(package / 'manifest.json')
        assert digest == release[role] and json.loads((state / 'service.json').read_bytes())['manifest_sha256'] == digest
        before = snapshot(state)
        run = subprocess.run([entry, 'service', 'check', '--package', package, '--manifest-sha256', digest,
                              '--state', state], capture_output=True, timeout=180)
        (work / (role+'.stdout')).write_bytes(run.stdout)
        (work / (role+'.stderr')).write_bytes(run.stderr)
        assert run.returncode == 0 and not run.stderr, run.stderr[-300:]
        outcome = json.loads(run.stdout)
        assert run.stdout == (base / 'check.stdout').read_bytes()
        after = snapshot(state)
        assert before == after
        flags = {k: outcome[k] for k in ('status', 'desired', 'package_verified', 'state_checked', 'model_actions',
                                          'gpu_queries', 'automatic_start', 'active_grants')}
        result['roles'][role] = dict(package=digest, before=before, after=after, flags=flags,
            reference_stdout_sha256=sha(base / 'check.stdout'), stdout_sha256=sha(work / (role+'.stdout')))
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'entry', 'work'):
        p.add_argument('--'+name, type=Path, required=True)
    args = p.parse_args()
    result = capture(args.root, args.entry.resolve(strict=True), args.work)
    (args.work / 'thor.json').write_text(json.dumps(result, indent=2)+'\n')
