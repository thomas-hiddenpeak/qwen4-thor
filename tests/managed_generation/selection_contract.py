"""Compare the published C++ selection with an existing stopped registration.

Run on the device only. Write to disposable run directories, never the state.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit('Assertions required before starting this fixture')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs_contract import binding, child, controller, fingerprint, private
from tools.serve_recovery import profile_policy


def read(path):
    return json.loads(path.read_bytes())


def snapshot(state):
    files = [state / 'service.json', state / 'ledger.json']
    for name in ('service-deployment', 'service-publication', 'profile-selection'):
        files += [state / (name + '.json'), state / name / 'policy.json',
                  state / name / 'writer.lock']
    return [(f.stat().st_ino, f.stat().st_ctime_ns, hashlib.sha256(f.read_bytes()).digest())
            for f in files]


def check_command(path, state, package, engine, policy, command):
    private(path)
    role = profile_policy.selected_for_launch(policy)
    engine['settings']['profile'] = read(package / 'manifest.json')['recovery_profiles']['profiles'][role]
    args = controller.model_command(package, engine, {'state_directory': str(state)}, path)
    child.validate_command(args)
    token = read(path)['gateway_token']
    gateway = read(path.parents[1] / 'gateway.json')
    assert path.read_bytes() == binding.policy_bytes(gateway['backend_policy'], token)
    assert token not in args and command == fingerprint(args)


def pause(process):
    with selectors.DefaultSelector() as wait:
        wait.register(process.stdout, selectors.EVENT_READ)
        assert wait.select(20) and process.stdout.readline() == b'paused\n'


def locks(process, state):
    # Read the child's kernel records. Never take an exclusive lock to
    # test contention on the installed registration.
    expected = {state / 'deployment.lock', state / 'publication.lock'}
    for name in ('service-deployment', 'service-publication', 'profile-selection'):
        expected.add(state / name / 'writer.lock')
    proc = Path('/proc') / str(process.pid)
    for active in (True, False, True, False):
        pause(process)
        held = set()
        for fd in (proc / 'fd').iterdir():
            path = fd.readlink()
            if path in expected:
                info = (proc / 'fdinfo' / fd.name).read_text()
                assert any(line.startswith('lock:') and 'FLOCK' in line and 'READ' in line
                           for line in info.splitlines())
                held.add(path)
        assert held == (expected if active else set())
        process.stdin.write(b'resume\n')
        process.stdin.flush()


def one(adapter, state, scratch, desc, policy, package, manifest, mode):
    engine = read(package / 'engine/manifest.json')
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        run = Path(tmp) / 'run'
        run.mkdir(mode=0o700)
        args = [adapter, package, manifest, engine['model_dir'], desc['service_id'],
                state, run, mode]
        with subprocess.Popen(args, env={'PATH': '/nonexistent'}, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                if mode == 'accepted':
                    locks(process, state)
                if mode in ('swapped-directory', 'change-before-exec'):
                    pause(process)
                    if mode == 'swapped-directory':
                        old = run.rename(run.with_name('old'))
                        shutil.copytree(old, run)
                    else:
                        with (run / 'gateway.json').open('ab') as stream:
                            stream.write(b' ')
                out, err = process.communicate(b'resume\n' if mode != 'accepted' else None,
                                               timeout=30)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        assert not process.returncode and not err, (mode, process.returncode)
        if mode == 'accepted':
            generation = policy['completed_generation'] + 1
            path = run / f'model-{generation}' / 'client-policy.json'
            check_command(path, state, package, engine, policy, out.decode().strip())
        else:
            assert not out
        if mode == 'unselected':
            assert not list(run.iterdir())


def verify(adapter, state, scratch, others):
    assert len(others) == 2 and len({p.resolve() for p in others}) == 2
    assert state not in (scratch, *scratch.parents)
    before = snapshot(state)
    desc = read(state / 'service.json')
    package = Path(desc['package'])
    ledger = read(state / 'ledger.json')['state']
    assert ledger['desired'] == 'STOPPED' and not any(ledger['active'].values())
    policy = read(state / 'profile-selection/policy.json')['state']['policy']
    assert policy['pending'] is None
    results = []
    for mode in ('accepted', 'swapped-directory', 'change-before-exec', 'ambiguous',
                 'wrong-generation', 'wrong-migration', 'change-preflight', 'retarget'):
        one(adapter, state, scratch, desc, policy, package, desc['manifest_sha256'], mode)
        results.append(mode)
    for other in others:
        assert other.resolve() != package.resolve()
        digest = hashlib.sha256((other / 'manifest.json').read_bytes()).hexdigest()
        one(adapter, state, scratch, desc, policy, other, digest, 'unselected')
        results.append(digest)
    assert before == snapshot(state)
    deployment = read(state / 'service-deployment/policy.json')['state']['policy']
    published = read(state / 'service-publication/policy.json')['state']['policy']
    return dict(publication=published['revision'], deployment=desc['deployment_revision'],
                journal=deployment['revision'], profile=policy['revision'],
                selected=policy['selected'], cases=results, unchanged=True,
                shared_locks=[5, 0, 5, 0])


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('adapter', 'state', 'scratch', 'fallback', 'retained'):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    print(json.dumps(verify(a.adapter.resolve(), a.state.resolve(), a.scratch.resolve(),
                            [a.fallback, a.retained]), indent=2))
