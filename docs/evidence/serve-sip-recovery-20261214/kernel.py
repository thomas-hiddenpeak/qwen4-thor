"""Constrain one disposable CPU owner, then restore its thread capacity."""
import json
import os
from pathlib import Path
import pwd
import select
import subprocess
import sys
import time
import uuid

stage = Path(__file__).resolve().parent
sys.path.insert(0, str(stage.parents[1]))
from tools.serve_recovery import resource_kernel as kernel

uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
version, fixture = sys.argv[1:]
assert version in ('before', 'after') and os.geteuid() == 0 and uid > 0 and gid > 0
record = kernel.create(str(uuid.uuid4()), str(uuid.uuid4()), uid, kernel.policy(256, 256, 16))
root = Path(record['root'])
snapshots = []


def enter():
    for role in ('outer', 'service'):
        if role == 'service':
            os.initgroups(pwd.getpwuid(uid).pw_name, gid)
            os.setresgid(gid, gid, gid)
            os.setresuid(uid, uid, uid)
        join = scope.join_descriptor(role)
        scope.join_self(role, join)
        os.close(join)


def sample(label):
    owner.stdin.write(b'health\n')
    owner.stdin.flush()
    assert select.select([owner.stdout], [], [], 2)[0]
    state = json.loads(owner.stdout.readline())
    events = kernel.counters(kernel.read(fd, 'pids.events'))
    tasks = int(kernel.read(fd, 'pids.current'))
    tasks_by_process = [(int(p), len(list(Path('/proc', p, 'task').iterdir())))
                        for p in kernel.read(fd, 'cgroup.procs').splitlines()]
    row = dict(phase=label, health=state, owner_pid=owner.pid, tasks=tasks,
               processes=tasks_by_process, refused=events['max'])
    if not snapshots or snapshots[-1] != row:
        snapshots.append(row)
    return row


try:
    with kernel.Scope(record) as scope:
        fd = scope.fds['service']
        try:
            owner = subprocess.Popen(['/bin/sh', '-c', 'read ok && exec "$@"', 'start',
                                      stage/version/'owner', '--sip-owner-fixture',
                                      fixture, 'customer-a'], preexec_fn=enter,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=dict(PATH=os.defpath, LC_ALL='C'), cwd=stage)
            try:
                kernel.write(fd, 'pids.max', 3)
                owner.stdin.write(b'go\n')
                owner.stdin.flush()
                time.sleep(.36)
                low = sample('three_tasks')
                kernel.write(fd, 'pids.max', 16)
                time.sleep(1.8)
                high = sample('restored')
            finally:
                if owner.poll() is None:
                    owner.stdin.write(b'stop\n')
                    owner.stdin.flush()
                    try:
                        owner.wait(6)
                    except subprocess.TimeoutExpired:
                        owner.kill()
                        owner.wait()
                assert owner.returncode == 0
        finally:
            kernel.write(fd, 'pids.max', 16)
        oom = kernel.counters(kernel.read(fd, 'memory.events'))
        assert not any(oom.values())
finally:
    with kernel.Scope(record) as scope:
        assert all(scope.empty(role) for role in kernel.NAMES)
        for role in kernel.NAMES:
            (root/role).rmdir()
    root.rmdir()
print(json.dumps(dict(version=version, samples=snapshots, owner_exit=owner.returncode,
                      domain=record['domain_id'], removed=not root.exists(), memory=oom), indent=2))
assert low['refused'] > 0 and low['health']['configured'] == 2
if version == 'before':
    assert low['health']['ready'] == high['health']['ready'] == 1
    assert low['health']['activation_failures'] == 1
    assert low['tasks'] == 3 and len(low['processes']) == 2
else:
    assert low['health']['ready'] == 0 and low['health']['activation_failures'] == 2
    assert low['tasks'] == 2 and high['health']['ready'] == 2 and high['tasks'] == 6
