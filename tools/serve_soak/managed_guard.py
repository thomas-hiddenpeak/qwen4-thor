"""Linux test-only execution budget confined to two private file mounts."""
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import time

from tools.serve_soak.native_contract import require

# Only this fixed bootstrap runs with administrative rights, in fresh private
# mount and network namespaces. No repository import or user hook before the
# permanent credential drop. The listener is never attached to the host mount.
BOOTSTRAP = r"""
import ctypes, os, pwd, stat, subprocess, sys
uid, gid = map(int, sys.argv[1:3])
if not uid or not gid or os.geteuid():
    raise RuntimeError('expected a non-root operator and a setup namespace')
for name, parent in zip(('mnt', 'net'), sys.argv[3:5]):
    if os.stat('/proc/self/ns/'+name).st_ino == int(parent):
        raise RuntimeError('private namespaces required')
os.chdir('/')
os.umask(0o077)
subprocess.run(['/usr/sbin/ip', 'link', 'set', 'lo', 'up'], check=True)
libc = ctypes.CDLL(None, use_errno=True)
# FAN_CLASS_CONTENT | FAN_NONBLOCK | FAN_CLOEXEC
fd = libc.fanotify_init(7, os.O_RDONLY | os.O_CLOEXEC)
if fd < 3:
    raise OSError(ctypes.get_errno(), 'execution permission listener')
for name in sys.argv[5:7]:
    before = os.lstat(name)
    if (not stat.S_ISREG(before.st_mode) or before.st_uid != uid or
            os.path.realpath(name) != name):
        raise RuntimeError('expected an operator-owned regular program')
    path = os.fsencode(name)
    # Bind only the individual program to itself in this private namespace.
    if libc.mount(path, path, None, 4096, None):
        raise OSError(ctypes.get_errno(), 'private program mount')
    if not os.path.samestat(before, os.lstat(name)):
        raise RuntimeError('program changed')
    # FAN_MARK_ADD | FAN_MARK_MOUNT, FAN_OPEN_EXEC_PERM
    if libc.fanotify_mark(fd, 0x11, ctypes.c_uint64(0x40000), -100, path):
        raise OSError(ctypes.get_errno(), 'program execution mark')
account = pwd.getpwuid(uid)
os.initgroups(account.pw_name, gid)
os.setgid(gid)
os.setuid(uid)
if os.getresuid() != (uid,)*3 or os.getresgid() != (gid,)*3:
    raise RuntimeError('credential drop failed')
os.set_inheritable(fd, True)
os.chdir(sys.argv[7])
os.execve('/usr/bin/python3', ['/usr/bin/python3', '-IB', *sys.argv[8:]],
          dict(HOME=account.pw_dir, USER=account.pw_name, NO_PROXY='*',
               PATH='/usr/bin:/bin', Q4T_VALIDATION_EXEC_FD=str(fd),
               Q4T_SOAK_HOST_MNT=sys.argv[3], Q4T_SOAK_HOST_NET=sys.argv[4]))
"""


def images(package):
    return Path(package)/'engine/q4t', Path(package)/'bin/q4t-cuda-probe'


def enter(package, root, command):
    require(os.getuid() != 0 and os.getgid() != 0, 'non-root operator required')
    ns = [str(os.stat('/proc/self/ns/'+n).st_ino) for n in ('mnt', 'net')]
    return subprocess.call(['sudo', '-n', '/usr/bin/unshare', '--net', '--mount',
        '--propagation', 'private', '--', '/usr/bin/python3', '-ISB', '-c',
        BOOTSTRAP, str(os.getuid()), str(os.getgid()), *ns, *images(package),
        root, *command])


def process(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return int(fields[1]), int(fields[19])


class ExecutionGate:
    """Permit the registered model once. Deny even a first probe at exec."""
    header = struct.Struct('=IBBHQii')

    def __init__(self, package, output):
        self.fd = int(os.environ.pop('Q4T_VALIDATION_EXEC_FD'))
        os.set_inheritable(self.fd, False)
        self.programs = [path.stat() for path in images(package)]
        self.log = output/'execution/executions.jsonl'
        self.allowed = 0
        self.model = None

    def close(self):
        os.close(self.fd)

    def poll(self, seconds):
        if not select.select([self.fd], [], [], seconds)[0]:
            return
        raw = os.read(self.fd, self.header.size)
        length, version, _, size, mask, fd, pid = self.header.unpack(raw)
        require(length == size == self.header.size and version == 3 and
                mask == 0x40000 and fd >= 0 and pid > 1,
                'invalid or lost execution permission event')
        permit = False
        try:
            image = os.fstat(fd)
            engine, probe = (os.path.samestat(image, s) for s in self.programs)
            parent, ticks = process(pid)
            parent_ticks = process(parent)[1]
            model = engine and self.model is None
            # The pinned engine uses posix_spawn("/proc/self/exe") for
            # isolated CPU jobs. Only direct children of that same running
            # process can be workers. A replacement is controller-owned.
            worker = (engine and self.model == (parent, parent_ticks) and
                      os.path.samestat(os.stat(f'/proc/{parent}/exe'), image))
            ok = (model or worker) and not probe
            with self.log.open('a') as stream:
                stream.write(json.dumps(dict(pid=pid, ticks=ticks, parent=parent,
                    parent_ticks=parent_ticks, model=model, worker=worker, probe=probe,
                    permitted=ok, monotonic=time.monotonic()))+'\n')
            permit = ok
        finally:
            try:
                os.write(self.fd, struct.pack('=iI', fd, 1 if permit else 2))
            finally:
                os.close(fd)
        require(permit, 'model or CUDA probe execution budget exceeded')
        if model:
            self.model = (pid, ticks)
            self.allowed += 1
