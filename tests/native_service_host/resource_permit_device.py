"""Start an unprivileged CPU peer inside a fresh independent resource group."""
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
from resource_device import install, kernel, ledger


def exercise(binary, revoke):
    assert os.geteuid() == 0
    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
    assert min(uid, gid) > 0
    os.umask(0o077)
    parent = Path(tempfile.mkdtemp(prefix='q4t-permit-', dir='/run'))
    parent.chmod(0o711)
    directory = parent/'installation'
    sid = str(uuid.uuid4())
    public = install.initialize(directory, sid, uid, gid, kernel.policy(128, 256, 32))
    try:
        digest = ledger.digest(dict(directory=str(directory), publication=public))
        with kernel.Scope(public['record']) as scope:
            fd = scope.join_descriptor('outer')
        try:
            cmd = [sys.executable, '-IB', Path(__file__).with_name('resource_device.py'),
                   '--member', directory, str(fd), str(uid), str(gid), binary,
                   directory, sid, digest]
            proc = subprocess.Popen(cmd, pass_fds=(fd,), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, text=True)
        finally:
            os.close(fd)
        try:
            assert select.select([proc.stdout], [], [], 6)[0]
            assert proc.stdout.readline().strip() == 'observed'
            if revoke:
                try:
                    install.remove(directory)
                except ledger.LedgerError as error:
                    assert 'waits for explicit stop' in str(error)
                else:
                    raise AssertionError('removed a populated group')
                assert install.status(directory)['phase'] == 'revoking'
            else:
                path = directory/'resource.json'
                original = path.stat().st_ino
                install.publish(directory, install.load(directory))
                assert original != path.stat().st_ino and install.read_public(directory) == public
            out, _ = proc.communicate('changed\n', timeout=5)
            assert proc.returncode == 0 and 0 < int(out) < 2_000_000_000
            print('PASS', 'revoked' if revoke else 'republished', int(out))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    finally:
        assert install.remove(directory)['removed']
        assert not Path(public['record']['root']).exists()


if __name__ == '__main__':
    for revoke in (False, True):
        exercise(Path(sys.argv[1]).resolve(strict=True), revoke)
