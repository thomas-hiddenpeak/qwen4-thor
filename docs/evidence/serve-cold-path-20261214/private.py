"""Exercise interrupted teardown on a private Thor cgroup and /dev/zero only."""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from unittest.mock import patch
import uuid

root = Path(__file__).resolve().parents[2]
if not (root/'tools').exists():
    root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root))
from tools.serve_recovery import device_control, device_domain as domain, store


def check_open(group):
    probe = """
import os, sys
from pathlib import Path
(Path(sys.argv[1])/'cgroup.procs').write_text('0\\n')
assert Path('/proc/self/cgroup').read_text().strip() == '0::' + sys.argv[1][len('/sys/fs/cgroup'):]
try:
    with open('/dev/zero', 'rb') as dev:
        assert dev.read(1) == bytes(1)
    print('allowed')
except PermissionError:
    print('denied')
"""
    return subprocess.check_output([sys.executable, '-IB', '-c', probe, str(group)],
                                   text=True, timeout=5).strip()


def link_group(fd):
    lines = Path('/proc/self/fdinfo', str(fd)).read_text().splitlines()
    return int(dict(r.split(':', 1) for r in lines if ':' in r)['cgroup_id'])


def run(executable):
    assert os.geteuid() == 0
    os.umask(0o077)
    domain.host_scope()
    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    record = dict(arch=platform.machine(), kernel=platform.release(), helper_sha256=digest,
                  model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode())
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='q4t-disarm-', dir='/run')))
        state, lock = tmp/'state', tmp/'lease'
        held = stack.enter_context(lock.open('x+'))
        fd = held.fileno()
        os.fchown(fd, uid, gid)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        config = domain.initialize(state, str(uuid.uuid4()), uid, gid, executable, digest)['configuration']
        leaf, pins = domain.names(config)
        parent = domain.CGROUP / ('q4t-test-cpu-' + uuid.uuid4().hex)
        group = parent / leaf.name
        for path in (parent, group, pins):
            path.mkdir(mode=0o700)
            stack.callback(lambda p=path: p.exists() and p.rmdir())
        pin = pins/'policy'
        target, allowed = [os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                           for p in (parent, group)]
        for handle in (target, allowed):
            stack.callback(os.close, handle)
        assert parent.parent == domain.CGROUP and parent.stat().st_ino != 1
        assert os.fstat(target).st_ino == parent.stat().st_ino
        devices = [dict(major=1, minor=5, all_minors=False)]
        record.update(devices=devices, directory=parent.name, group_id=group.stat().st_ino)
        record['before'] = check_open(parent)
        args = dict(target_fd=target, allowed_fd=allowed, devices=devices, pin=str(pin))
        control = device_control.Control(executable, fd, lock)
        reply = stack.enter_context(control.call('attach', args, inherited=(target, allowed)))
        # Only this fixture's exclusive pin is in the cleanup set.
        stack.callback(lambda: pin.unlink(missing_ok=True))
        record['identity'] = reply.result
        assert link_group(reply.fds[0]) == parent.stat().st_ino
        intent = dict(version=1, boot_id=store.stamp().boot_id, devices=devices,
                      target_cgroup_id=parent.stat().st_ino, allowed_cgroup_id=group.stat().st_ino)
        domain.write_record(state/'fence.json', intent)
        record.update(parent=check_open(parent), allowed=check_open(group))
        assert record['before'] == record['allowed'] == 'allowed' and record['parent'] == 'denied'
        with patch.object(domain, 'names', return_value=(parent/'missing', pins)):
            try:
                domain.disarm(state, fd, lock)
            except ValueError as error:
                record['refusal'] = str(error)
        assert pin.exists() and 'pin remains' in record['refusal']
        assert link_group(reply.fds[0]) == parent.stat().st_ino
        normal_scope, rmdir = domain.scope, Path.rmdir

        @contextmanager
        def private_scope(*argv, **kwargs):
            # Keep the production ownership checks but substitute only the
            # test parent descriptor for the host as the detach target.
            with normal_scope(*argv, **kwargs) as (path, chosen, _, child):
                assert path == group and chosen == pin
                yield path, chosen, target, child

        def interrupted(path):
            assert path == group
            rmdir(path)
            os._exit(73)

        def actor(interrupt):
            pid = os.fork()
            if pid == 0:
                try:
                    with patch.object(domain, 'scope', private_scope), \
                            patch.object(Path, 'rmdir', interrupted if interrupt else rmdir):
                        result = domain.disarm(state, fd, lock)
                        assert result == dict(armed=False, model_actions=False)
                except BaseException:
                    import traceback
                    traceback.print_exc()
                    os._exit(1)
                os._exit(0)
            return dict(pid=pid, exit=os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))

        with patch.object(domain, 'names', return_value=(group, pins)):
            record['interrupted'] = actor(True)
            assert record['interrupted']['exit'] == 73
            record['partial'] = [group.exists(), pins.exists(), pin.exists()]
            record['detached_group'] = link_group(reply.fds[0])
            record['after'] = check_open(parent)
            removal = domain.read_record(state/'removal.json')
            assert removal['intent'] == intent and removal['identity'] == reply.result
            assert record['partial'] == [False, True, False] and record['detached_group'] == 0
            assert record['after'] == 'allowed'
            record['recovery'] = actor(False)
            assert record['recovery']['exit'] == 0 and not group.exists() and not pins.exists()
            assert removal == domain.read_record(state/'removal.json')
            record['status'] = domain.status(state)
            record['retry'] = actor(False)
            assert record['retry']['exit'] == 0
    record['remaining'] = [path.exists() for path in (parent, group, pins, tmp)]
    assert not any(record['remaining'])
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(strict=True))
