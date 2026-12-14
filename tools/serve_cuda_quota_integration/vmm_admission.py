"""Bound concurrent, disposable VMM exchanges under one GPU lease.

Only a fixed producer and its paired consumer can exchange handles. The
coordinator never accepts a caller's storage descriptor or claimed size.
The budget covers mappings, not CUDA contexts or physical driver overhead.
"""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import weakref

from tools.serve_cuda_quota_integration import vmm_import as probe
from tools.serve_cuda_quota_integration import vmm_service as service
from tools.serve_service import owned_mps


MAPPING = 16 << 20
CHARGE = 2 * MAPPING


class CapacityError(Exception):
    """A pair cannot fit before either client starts."""


class MappingBudget:
    """Create once before forking trusted supervisors in one lease.

    Each kernel semaphore unit covers both endpoints. Exec'd GPU helpers
    never inherit the counter. A dead controller strands its reservations
    until the entire group is torn down, even if it dies before launch.
    """

    def __init__(self, limit):
        probe.require(type(limit) is int and 0 < limit < CHARGE << 32,
                      'invalid mapping limit')
        self._limit = limit
        self._fd = os.eventfd(limit // CHARGE, os.EFD_NONBLOCK |
                              os.EFD_CLOEXEC | os.EFD_SEMAPHORE)
        weakref.finalize(self, os.close, self._fd)

    @property
    def limit(self):
        return self._limit

    @property
    def used(self):
        # Diagnostic snapshot only. Admission never relies on a procfs read.
        info = Path(f'/proc/self/fdinfo/{self._fd}').read_text()
        for line in info.splitlines():
            if line.startswith('eventfd-count:'):
                available = int(line.split()[1], 16)
                slots = self.limit // CHARGE
                probe.require(0 <= available <= slots, 'invalid mapping count')
                return (slots - available) * CHARGE
        raise ValueError('missing mapping count')

    @contextmanager
    def pair(self):
        owner = os.getpid()
        children = {}
        try:
            os.eventfd_read(self._fd)
        except BlockingIOError as error:
            raise CapacityError('insufficient mapping budget') from error
        try:
            yield children
        finally:
            # An inherited context cannot kill its parent's children or
            # refund its slot. Never recycle credit after a failed reap.
            if os.getpid() == owner:
                with ExitStack() as cleanup:
                    for child in children.values():
                        cleanup.callback(child.wait, timeout=5)
                    for child in children.values():
                        if child.poll() is None:
                            cleanup.callback(child.kill)
                os.eventfd_write(self._fd, 1)


@contextmanager
def pinned_probe(binary, expected):
    """Execute the same immutable image for both endpoints of every pair."""
    with Path(binary).open('rb') as source:
        raw = source.read((1 << 20) + 1)
    probe.require(0 < len(raw) <= 1 << 20 and raw.startswith(b'\x7fELF') and
                  hashlib.sha256(raw).hexdigest() == expected, 'unknown import helper')
    fd = os.memfd_create('q4t-vmm', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        probe.require(os.write(fd, raw) == len(raw), 'short helper write')
        os.fchmod(fd, 0o500)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW |
                    fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
        yield fd
    finally:
        os.close(fd)


def check_ready(role, pid, ready):
    fields = ready.split()
    probe.require(role in ('consumer', 'owner') and len(fields) == 4 and
                  fields[:3] == ['ready', str(pid), str(int(role == 'consumer'))],
                  'wrong CUDA client identity')
    quota = int(fields[3])
    probe.require(quota >= MAPPING and (role == 'owner' or quota < 128 << 20),
                  'unexpected endpoint capacity')
    return quota


def check_mapping(role, pid, ready, mapped):
    quota = check_ready(role, pid, ready)
    state = mapped.split()
    probe.require(len(state) == 4 and state[:2] == ['mapped', str(MAPPING)],
                  'wrong mapping size')
    if role == 'consumer':
        probe.require(state[2:] == [str(quota), str(quota - MAPPING)],
                      'import was not charged to the consumer')


def start_transfer(scope, image, children, clients):
    # Popen returns when the bootstrap starts. It still has to join the
    # service cgroup and exec the helper. Neither endpoint has storage yet.
    probe.require(set(children) == set(clients) == {'owner', 'consumer'},
                  'incomplete pair')
    for role, proc in children.items():
        ready = clients[role]['ready'] = probe.line_from(proc)
        check_ready(role, proc.pid, ready)
        probe.require(os.path.samefile(f'/proc/{proc.pid}/exe', f'/proc/self/fd/{image}'),
                      'import helper identity changed')
    service.require_members(scope, [p.pid for p in children.values()])
    for proc in children.values():
        probe.require(proc.stdin.write(b'G') == 1, 'admission write failed')


@contextmanager
def hold_pair(*, budget, image, lease, scope, enter, join, private, receipt, out):
    """No descriptor handoff until the entire pair has a reservation."""
    probe.check_lease(lease)
    base = dict(PATH=os.defpath, LC_ALL='C', CUDA_VISIBLE_DEVICES='0')
    with tempfile.TemporaryDirectory(prefix='q4t-vmm-') as temp, ExitStack() as stack:
        direct = owned_mps.private_environment(temp)
        with budget.pair() as children:
            receipt['reserved'] = budget.used
            clients = receipt['clients'] = {}
            a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with a, b:
                for role, endpoint, env in [('owner', a, direct), ('consumer', b, private)]:
                    fd = endpoint.fileno()
                    log = stack.enter_context((out / f"{receipt['id']}-{role}.stderr").open('xb'))
                    proc = subprocess.Popen(
                        [*enter, f'/proc/self/fd/{image}', role, str(fd), 'hold'],
                        pass_fds=(join, image, fd), env=dict(base, **env), bufsize=0,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
                    children[role] = proc
                    stack.callback(proc.stdin.close)
                    stack.callback(proc.stdout.close)
                    clients[role] = dict(pid=proc.pid)
            start_transfer(scope, image, children, clients)
            for role, proc in children.items():
                row = clients[role]
                row['mapped'] = probe.line_from(proc)
                check_mapping(role, proc.pid, row['ready'], row['mapped'])
            yield clients
            for proc in children.values():
                proc.stdin.write(b'R')
            for role, proc in children.items():
                clients[role]['reply'] = probe.line_from(proc)
            reader = clients['consumer']
            service.validate('small', reader['ready'], clients['owner']['reply'], reader['reply'])
            for role in ('consumer', 'owner'):
                probe.finish(children[role], clients[role])
        receipt['after_reap'] = budget.used
        probe.check_lease(lease)
