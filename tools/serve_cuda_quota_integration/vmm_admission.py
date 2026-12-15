"""Bound concurrent, disposable VMM exchanges under one GPU lease.

Only a fixed producer and its paired consumer can exchange handles. The
coordinator never accepts a caller's storage descriptor or claimed size.
The budget covers mappings, not CUDA contexts or physical driver overhead.
"""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import tempfile
import time
import weakref

from tools.serve_cuda_quota_integration import vmm_import as probe
from tools.serve_cuda_quota_integration import vmm_service as service
from tools.serve_service import owned_mps


MAPPING = 16 << 20
CHARGE = 2 * MAPPING


class CapacityError(Exception):
    """A pair cannot fit before either client starts."""


@contextmanager
def _lease_slots(lease, limit):
    """Serialize independent trusted controllers in this guard's output directory."""
    probe.check_lease(lease)
    raw = os.pread(lease, 65537, 0)
    probe.require(0 < len(raw) <= 65536, 'invalid lease record size')
    record = json.loads(raw)
    output = Path(record['output'])
    probe.require(record['state'] == 'held' and output.is_absolute(),
                  'inactive mapping lease')
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDONLY
    # Each open has its own flock. Never change the lock or offset on the
    # inherited GPU lease. The guard creates a fresh directory for each run.
    directory = os.open(output, flags)
    try:
        probe.require(os.fstat(directory).st_uid == os.geteuid(), 'foreign lease output')
        deadline = time.monotonic() + 1
        while True:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise CapacityError('mapping ledger busy') from None
                time.sleep(.005)
        name = 'vmm-reservations'
        policy = f'policy-{hashlib.sha256(raw).hexdigest()}-{limit}'
        created = False
        try:
            os.mkdir(name, 0o700, dir_fd=directory)
            created = True
        except FileExistsError:
            pass
        slots = os.open(name, flags, dir_fd=directory)
        try:
            identity = os.fstat(slots)
            probe.require(identity.st_uid == os.geteuid() and
                          stat.S_IMODE(identity.st_mode) == 0o700,
                          'invalid mapping directory')
            # A crash before the policy marker is complete leaves a closed
            # ledger. Never reset missing or incompatible state in this run.
            if created:
                os.mkdir(policy, 0o700, dir_fd=slots)
            entries = set(os.listdir(slots))
            probe.require(policy in entries, 'different mapping lease or limit')
            entries.remove(policy)
            probe.require(len(entries) <= limit // CHARGE and
                          all(k.startswith('pair-') for k in entries), 'invalid mapping ledger')
            yield slots, entries
        finally:
            os.close(slots)
    finally:
        os.close(directory)


class MappingBudget:
    """A local semaphore with an additional lease-wide limit for real pairs.

    Each kernel semaphore unit covers both endpoints. Exec'd GPU helpers
    never inherit the counter. A dead controller strands its reservations
    until the lease is torn down, even if it dies before launch. An independent
    controller must use the original limit. Only local tests can omit the lease.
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
        # Local snapshot only. Admission never relies on a procfs read.
        info = Path(f'/proc/self/fdinfo/{self._fd}').read_text()
        for line in info.splitlines():
            if line.startswith('eventfd-count:'):
                available = int(line.split()[1], 16)
                slots = self.limit // CHARGE
                probe.require(0 <= available <= slots, 'invalid mapping count')
                return (slots - available) * CHARGE
        raise ValueError('missing mapping count')

    @contextmanager
    def pair(self, *, lease=None):
        owner = os.getpid()
        children = {}
        token = None
        try:
            os.eventfd_read(self._fd)
        except BlockingIOError as error:
            raise CapacityError('insufficient mapping budget') from error
        try:
            if lease is not None:
                with _lease_slots(lease, self.limit) as (slots, entries):
                    if len(entries) >= self.limit // CHARGE:
                        raise CapacityError('insufficient mapping budget')
                    name = 'pair-' + os.urandom(16).hex()
                    os.mkdir(name, 0o700, dir_fd=slots)
                    token = name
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
                if token is not None:
                    with _lease_slots(lease, self.limit) as (slots, entries):
                        probe.require(token in entries, 'lost mapping reservation')
                        os.rmdir(token, dir_fd=slots)
                os.eventfd_write(self._fd, 1)

    def lease_used(self, lease):
        """Aggregate snapshot, including reservations stranded by controller exit."""
        with _lease_slots(lease, self.limit) as (_, entries):
            return len(entries) * CHARGE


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
        with budget.pair(lease=lease) as children:
            receipt['reserved'] = budget.lease_used(lease)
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
        receipt['after_reap'] = budget.lease_used(lease)
        probe.check_lease(lease)
