"""L2 self-entry and cleanup against isolated CPU groups and synthetic ledgers."""
import fcntl
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import uuid

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, install
from previous_boot import access_store, history, ledger, read_core, read_outer

SUDO = ['/usr/bin/sudo', '-n']


def installation(sid):
    assert str(uuid.UUID(sid)) == sid
    return Path('/run')/('q4t-reclaim-test-' + sid)


def occupant(sid):
    sys.path.insert(0, str(ROOT/'tests/native_service_host'))
    from resource_device import member
    from tools.serve_recovery import resource_install, resource_kernel
    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
    directory = installation(sid)
    public = resource_install.read_public(directory)
    assert public['service_id'] == sid and min(uid, gid) > 0
    assert (public['runtime_uid'], public['runtime_gid']) == (uid, gid)
    with resource_kernel.Scope(public['record']) as scope:
        fd = scope.join_descriptor('outer')
    member(directory, fd, uid, gid, ['/bin/cat'])


def exchange(proc):
    proc.stdin.write(b'ok\n')
    proc.stdin.flush()
    assert select.select([proc.stdout], [], [], 5)[0]
    assert proc.stdout.readline() == b'ok\n' and proc.poll() is None


def exercise(exe, package, digest, root, mode):
    sid, _ = install(root, package, digest)
    store = access_store.binding(root, sid)
    directory = installation(sid)
    assert not directory.exists()
    common = ['--directory', directory, '--service-id', sid]
    identity = ['--state', root, '--package', package, '--manifest-sha256', digest]
    env = {'PATH': '/nonexistent'}

    def invoke(command, accept=True):
        result = subprocess.run(command, timeout=12, capture_output=True,
                                env=env, stdin=subprocess.DEVNULL)
        if accept:
            assert result.returncode == 0, (mode, result.returncode, result.stderr[:160])
            assert not result.stderr
            return json.loads(result.stdout)
        assert result.returncode in (1, 2) and not result.stdout, (mode, result.returncode)
        assert sid.encode() not in result.stderr
        assert raw() == original, mode

    def manage(op, *args):
        return invoke([*SUDO, exe.with_name('q4t-resource-control'), op, *common, *args])

    def raw():
        return [(root/name).read_bytes() for name in ('ledger.json', 'outer-recovery/policy.json')]

    def snapshot():
        return read_core(root, sid), read_outer(store)

    public = manage('init', '--runtime-uid', str(os.getuid()), '--runtime-gid', str(os.getgid()),
                    '--memory-high-mib', '128', '--memory-max-mib', '256', '--tasks-max', '64')
    group = Path(public['record']['root'])
    try:
        binding = dict(directory=str(directory), publication=public)
        history(root, sid, digest, mode, domain=binding)
        pin = ledger.digest(binding)
        command = [*SUDO, exe.with_name('q4t-resource-enter'), 'managed-reconcile', *common,
                   '--binding-sha256', pin, *identity]
        before, policy = snapshot()
        original = raw()
        c, p = before['revision'], policy['revision']

        def revisions(core, outer):
            return ['--expected-revision', str(core), '--expected-outer-revision', str(outer)]

        args = revisions(c, p)
        denied = []
        if mode == 'same':
            for name in ('outer-runtime.lock', 'guardian.lock', 'deployment.lock',
                         'writer.lock', 'outer-recovery/writer.lock'):
                with (root/name).open('a+b') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    invoke(command + args, False)
                    denied.append(name)
            invalid = list(command)
            invalid[invalid.index(pin)] = ('f' if pin[0] != 'f' else 'e') + pin[1:]
            for label, attempt in (
                    ('without_domain', [exe, 'service', 'managed-reconcile', *identity,
                                        '--service-id', sid, *args]),
                    ('wrong_pin', invalid + args),
                    ('duplicate', command + args + args[:2]),
                    ('core', command + revisions(c - 1, p)),
                    ('outer', command + revisions(c, p - 1))):
                invoke(attempt, False)
                denied.append(label)
            child = [*SUDO, '/usr/bin/python3', '-IB', __file__, '--occupy', sid]
            with subprocess.Popen(child, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as proc:
                try:
                    exchange(proc)
                    assert 'populated 1' in (group/'service/cgroup.events').read_text().splitlines()
                    invoke(command + args, False)
                    exchange(proc)
                    denied.append('populated_survived')
                finally:
                    proc.communicate(timeout=5)
                    assert proc.returncode == 0
        if mode.startswith('live-') or mode in ('mismatch', 'live', 'stale', 'replaced'):
            invoke(command + args, False)
            return dict(mode=mode, rejected=True, unchanged=True)
        row = invoke(command + args)
        after, final = snapshot()
        expected = sum(bool(v) for v in before['active'].values())
        assert row == dict(previous_boot=not mode.startswith('same'), retired=expected,
                           desired=before['desired'], revision=c + expected,
                           outer_revision=final['revision'], device_authorized=False,
                           model_actions=False), row
        assert not any(after['active'].values()) and final['pending'] is None
        for key in ('desired', 'generations', 'failures', 'not_before', 'circuit_until',
                    'quarantine', 'attempts'):
            assert before[key] == after[key], (mode, key)
        for key in ('starts', 'total', 'enabled', 'protected'):
            assert policy[key] == final[key], (mode, key)
        repeat = invoke(command + revisions(after['revision'], final['revision']))
        assert not repeat['retired'] and not repeat['previous_boot']
        assert (after, final) == snapshot()
        return dict(mode=mode, **row, denied=denied, repeated_without_writes=True)
    finally:
        removed = manage('remove')
        assert removed['history_retained'] and removed['removed'] and not group.exists()


def main(exe, package, digest, work):
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    results = []
    for mode in ('same', 'same-stop', 'same-empty', 'running', 'quarantine',
                 'partial', 'mismatch', 'live', 'stale', 'replaced', 'live-guardian',
                 'live-model', 'live-controller', 'live-gateway'):
        with tempfile.TemporaryDirectory(dir=work) as directory:
            results.append(exercise(exe, package, digest, Path(directory)/'state', mode))
        print('PASS', mode, flush=True)
    (work/'result.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    if sys.argv[1] == '--occupy':
        occupant(sys.argv[2])
    else:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(),
             sys.argv[3], Path(sys.argv[4]).resolve())
