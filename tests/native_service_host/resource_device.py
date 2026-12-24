"""Opt-in Thor test. Create a new v2 CPU domain and remove it while empty."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import ledger, resource_client, resource_install as install
from tools.serve_recovery import resource_kernel as kernel, resource_memory, runtime_identity

if not __debug__:
    raise SystemExit('Enable assertions')


def member(directory, entry, uid, gid, command):
    # Enter only with the new, disposable child. Close the privileged
    # descriptor before dropping credentials and opening the service leaf.
    public = install.read_public(directory)
    with kernel.Scope(public['record']) as scope:
        scope.join_self('outer', entry)
    os.close(entry)
    assert ctypes.CDLL(None).prctl(38, 1, 0, 0, 0) == 0
    runtime_identity.drop(uid, gid)
    with kernel.Scope(public['record']) as scope:
        fd = scope.join_descriptor('service')
        try:
            scope.join_self('service', fd)
        finally:
            os.close(fd)
    if not command:
        print(json.dumps(resource_memory.sample(dict(
            directory=str(directory), publication=public))))
        return
    if command[0] == '--monitor':
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from profile_runtime_contract import fixture
        binding = dict(directory=str(directory), publication=public)
        with fixture(Path(command[1]), service_id=public['service_id']) as c:
            initial = c.ready()
            until = time.monotonic()+4
            distinct = set()
            while time.monotonic() < until:
                value = c.tick('bound', binding=binding,
                               capacity=initial['profiles']['primary'])['result']
                if value is not None:
                    assert resource_client.fresh(value, time.monotonic_ns())
                    assert value['binding_sha256'] == ledger.digest(binding)
                    distinct.add(value['sampled_monotonic_ns'])
                    if len(distinct) == 2:
                        break
                time.sleep(.01)
            assert len(distinct) == 2 and c.old() == initial
        print(json.dumps(dict(distinct=2, reaped=True)))
        return
    os.execve(command[0], command, {'PATH': '/nonexistent'})


def run(exe, monitor):
    assert os.geteuid() == 0
    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
    assert min(uid, gid) > 0
    os.umask(0o077)
    assert exe.is_absolute() and exe.is_file()
    parent = Path(tempfile.mkdtemp(prefix='q4t-native-resource-', dir='/run'))
    parent.chmod(0o711)
    directory = parent/'installation'
    sid = str(uuid.uuid4())
    public = install.initialize(directory, sid, uid, gid, kernel.policy(128, 256, 32))
    root = Path(public['record']['root'])
    binding = dict(directory=str(directory), publication=public)
    digest = ledger.digest(binding)
    base = [str(exe), 'service', 'verify-resources', '--resource-directory',
            str(directory), '--service-id', sid]
    sample = base + ['--sample-binding-sha256', digest]

    def invoke(command, *, inside=False, refuse=False):
        opts = dict(env={'PATH': '/nonexistent'}, stdin=subprocess.DEVNULL,
                    capture_output=True, timeout=8)
        if inside:
            with kernel.Scope(public['record']) as scope:
                fd = scope.join_descriptor('outer')
            try:
                child = [sys.executable, '-IB', __file__, '--member', str(directory),
                         str(fd), str(uid), str(gid), *command]
                p = subprocess.run(child, pass_fds=(fd,), **opts)
            finally:
                os.close(fd)
        else:
            p = subprocess.run(command, user=uid, group=gid, extra_groups=(), **opts)
        if refuse:
            assert p.returncode == 1 and not p.stdout
            assert b'Native service command failed.' in p.stderr
            return
        assert p.returncode == 0 and not p.stderr, (p.returncode, p.stderr[-200:])
        return json.loads(p.stdout)

    try:
        old = install.status(directory)
        checked = invoke(base)
        for key in ('kernel_verified', 'outer_empty', 'service_empty'):
            assert checked[key] is True and checked[key] == old[key]
        assert checked['binding_sha256'] == digest and checked['revision'] == old['revision']
        assert checked['pids_max'] == 32 and checked['high_bytes'] == 128 << 20
        assert checked['max_bytes'] == 256 << 20
        assert not any(checked[k] for k in ('device_authorized', 'model_actions',
                                            'physical_ram_limit'))
        print('PASS installed v2 binding, two empty leaves and exact limits', flush=True)
        for args in (sample, base[:-1], base[:-1]+[str(uuid.uuid4())],
                     base+['--service-id', sid], base+['--unknown', '1'],
                     base[:4]+[str(directory)+'/../installation']+base[5:]):
            invoke(args, refuse=True)
        invoke(sample[:-1]+['0'*64], inside=True, refuse=True)
        print('PASS outside sample, arguments, service identity and in-group digest rejected',
              flush=True)
        old_sample = invoke([], inside=True)
        assert resource_client.validate(old_sample) == old_sample
        start = time.monotonic_ns()
        actual = invoke(sample, inside=True)
        end = time.monotonic_ns()
        assert resource_client.fresh(actual, end)
        assert start <= actual['sampled_monotonic_ns'] <= end
        for key in ('binding_sha256', 'high_bytes', 'max_bytes', 'physical_ram_limit',
                    'format', 'memory_events', 'pids_events'):
            assert actual[key] == old_sample[key]
        assert actual['physical']['total_bytes'] == old_sample['physical']['total_bytes']
        assert actual['memcg']['pids.current'] >= 1
        assert not invoke(base, inside=True)['service_empty']
        print('PASS service membership, native sample, independent host RAM and legacy reader',
              flush=True)
        try:
            parent.chmod(0o700)
            invoke(base, refuse=True)
            parent.chmod(0o733)
            invoke(base, refuse=True)
        finally:
            parent.chmod(0o711)
        assert invoke(base) == checked
        print('PASS traversal without listing, blocked and writable parents rejected',
              flush=True)
        if monitor:
            assert invoke(['--monitor', str(monitor)], inside=True) == dict(distinct=2, reaped=True)
            print('PASS two bound observations, unchanged profile journal and child reap',
                  flush=True)
        # Restrict all drift cases to this new unoccupied test installation.
        assert install.status(directory)['service_empty']
        with kernel.Scope(public['record']) as scope:
            try:
                kernel.write(scope.fds['service'], 'pids.max', 31)
                invoke(base, refuse=True)
            finally:
                kernel.write(scope.fds['service'], 'pids.max', 32)
            scope.check()
        for path in (root/'service/cgroup.kill', directory/install.PUBLIC):
            prior = path.stat().st_mode & 0o777
            try:
                path.chmod(0o640)
                invoke(base, refuse=True)
            finally:
                path.chmod(prior)
        assert invoke(base) == checked
        print('PASS changed limit, delegated mode and publication mode rejected', flush=True)
    finally:
        for _ in range(80):
            status = install.status(directory)
            if status['service_empty'] and status['outer_empty']:
                break
            time.sleep(.025)
        assert status['service_empty'] and status['outer_empty']
        removed = install.remove(directory)
        assert removed['removed'] and removed['history_retained'] and not root.exists()
        print('PASS both leaves empty, owned hierarchy removed and history retained', flush=True)
    invoke(base, refuse=True)
    print('PASS revoked installation no longer accepted')


if __name__ == '__main__':
    if len(sys.argv) >= 6 and sys.argv[1] == '--member':
        member(Path(sys.argv[2]), *map(int, sys.argv[3:6]), sys.argv[6:])
    elif len(sys.argv) in (2, 3):
        run(Path(sys.argv[1]).resolve(strict=True),
            Path(sys.argv[2]).resolve(strict=True) if len(sys.argv) == 3 else None)
    else:
        raise SystemExit('Pass a native Release executable')
