"""Exercise prior-boot cleanup through the production CLI, without a model."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, install
from previous_boot import access_store, history, read_core, read_outer


def exercise(exe, package, digest, root, mode):
    sid, _ = install(root, package, digest)
    binding = access_store.binding(root, sid)
    if mode != 'empty':
        history(root, sid, digest, mode)
    cmd = [exe, 'service', 'managed-reconcile', '--state', root, '--service-id', sid,
           '--package', package, '--manifest-sha256', digest]

    def snapshot():
        return read_core(root, sid), read_outer(binding)

    def attempt(revision, outer, accept=False, extra=()):
        args = ['--expected-revision', str(revision), '--expected-outer-revision', str(outer)]
        result = subprocess.run(cmd + args + list(extra), timeout=10, capture_output=True,
                                env={'PATH': '/nonexistent'}, stdin=subprocess.DEVNULL)
        assert result.returncode == (0 if accept else 1), (mode, result.returncode,
                                                          result.stderr[:160])
        if accept:
            assert not result.stderr and sid.encode() not in result.stdout
            return json.loads(result.stdout)
        assert not result.stdout and sid.encode() not in result.stderr

    before, policy = snapshot()
    c, p = before['revision'], policy['revision']
    if mode == 'running':
        for name in ('outer-runtime.lock', 'guardian.lock', 'deployment.lock',
                     'writer.lock', 'outer-recovery/writer.lock'):
            with (root/name).open('a+b') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                attempt(c, p)
            assert snapshot() == (before, policy)
        for core, outer in ((c - 1, p), (c, p - 1)):
            attempt(core, outer)
            assert snapshot() == (before, policy)
        attempt(c, p, extra=['--lease', root/'irrelevant'])
        assert snapshot() == (before, policy)
    if mode in ('same', 'current', 'foreign', 'uncertain', 'replaced', 'resource'):
        attempt(c, p)
        assert snapshot() == (before, policy)
        return dict(mode=mode, rejected=True, unchanged=True)
    row = attempt(c, p, True)
    after, final = snapshot()
    expected = sum(bool(v) for v in before['active'].values())
    assert row == dict(previous_boot=bool(policy['pending']), retired=expected,
                       desired=before['desired'], revision=c + expected,
                       outer_revision=final['revision'], device_authorized=False,
                       model_actions=False)
    assert not any(after['active'].values()) and final['pending'] is None
    for key in ('desired', 'generations', 'failures', 'not_before', 'circuit_until',
                'quarantine', 'attempts'):
        assert before[key] == after[key], (mode, key)
    for key in ('starts', 'total', 'enabled', 'protected'):
        assert policy[key] == final[key], (mode, key)
    if expected:
        attempt(c, p)
    repeat = attempt(after['revision'], final['revision'], True)
    assert not repeat['retired'] and not repeat['previous_boot']
    assert (after, final) == snapshot()
    return dict(mode=mode, **row, repeated_without_writes=True)


def main(exe, package, digest, work):
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    results = []
    for mode in ('empty', 'running', 'quarantine', 'partial', 'advance', 'same',
                 'current', 'foreign', 'uncertain', 'replaced', 'resource', 'idle'):
        with tempfile.TemporaryDirectory(dir=work) as directory:
            results.append(exercise(exe, package, digest, Path(directory)/'state', mode))
        print('PASS', mode, flush=True)
    (work/'result.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(),
         sys.argv[3], Path(sys.argv[4]).resolve())
