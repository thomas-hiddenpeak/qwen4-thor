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
import select
import socket
import stat
import subprocess
import tempfile
import threading
import time
import weakref

from tools.serve_cuda_quota_integration import vmm_import as probe
from tools.serve_cuda_quota_integration import vmm_service as service
from tools.serve_service import owned_mps


MAPPING = 16 << 20
CHARGE = 2 * MAPPING


class CapacityError(Exception):
    """A pair cannot fit before either client starts."""


def _live_token(nonce, pids):
    """Bind one fully mapped reservation to the exact live process family."""
    probe.require(type(nonce) is str and len(nonce) == 32 and
                  all(c in '0123456789abcdef' for c in nonce), 'invalid mapping nonce')
    probe.require(len(pids) == 3 and all(type(p) is int and p > 0 for p in pids)
                  and len(set(pids)) == 3, 'invalid mapping processes')
    namespace = os.stat('/proc/self/ns/pid')
    identity = [namespace.st_dev, namespace.st_ino]
    for pid in pids:
        path = Path('/proc') / str(pid)
        row = (path / 'stat').read_bytes().rsplit(b')', 1)[1].split()
        probe.require(os.path.samestat(namespace, (path / 'ns/pid').stat()) and
                      (pid == pids[0] or int(row[1]) == pids[0]),
                      'mapping process family changed')
        identity.extend((pid, int(row[19])))
    return 'pair-' + nonce + '-' + hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _pidfd_target(fd):
    values = [int(line.split()[1]) for line in Path(f'/proc/self/fdinfo/{fd}').read_text().splitlines()
              if line.startswith('Pid:')]
    probe.require(len(values) == 1, 'missing process handle identity')
    return values[0]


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
    never inherit the counter. Unobserved controller deaths strand credit
    until lease teardown. A live independent observer can recover the lease
    slot after all three processes have been reaped. Only local tests can
    omit the lease.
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
        with self._pair(lease) as (children, _):
            yield children

    @contextmanager
    def _pair(self, lease):
        owner = os.getpid()
        children = {}
        token = None

        def publish():
            nonlocal token
            probe.require(os.getpid() == owner and token is not None,
                          'invalid mapping publication')
            nonce = token.removeprefix('pair-')
            tagged = _live_token(nonce, (owner, children['owner'].pid, children['consumer'].pid))
            with _lease_slots(lease, self.limit) as (slots, entries):
                probe.require(token in entries and tagged not in entries, 'lost mapping reservation')
                os.rename(token, tagged, src_dir_fd=slots, dst_dir_fd=slots)
                token = tagged
            return nonce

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
            yield children, publish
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
    def watch_pair(self, *, lease, controller, receipt):
        """Pin a live pair. The yielded nonblocking operation returns credit at most once."""
        observer = os.getpid()
        clients = receipt['clients']
        pids = (controller, clients['owner']['pid'], clients['consumer']['pid'])
        with ExitStack() as handles:
            with _lease_slots(lease, self.limit) as (slots, entries):
                token = _live_token(receipt['reservation'], pids)
                probe.require(token in entries and observer not in pids,
                              'independent live reservation required')
                slot = os.open(token, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=slots)
                handles.callback(os.close, slot)
                ledger = os.fstat(slots)
                lease_id = os.fstat(lease)
                stamp = os.pread(lease, 65537, 0)
                poller = select.poll()
                pinned = {}
                for pid in pids:
                    fd = os.pidfd_open(pid)
                    handles.callback(os.close, fd)
                    poller.register(fd, select.POLLIN)
                    pinned[fd] = pid
                probe.require(all(_pidfd_target(fd) == pid for fd, pid in pinned.items()) and
                              _live_token(receipt['reservation'], pids) == token and not poller.poll(0),
                              'mapping processes exited before observation')
            active = True
            guard = threading.Lock()

            def release_if_reaped():
                # This Thor kernel reports POLLIN even for an unreaped zombie.
                # The original pidfd must also have lost its process association.
                events = dict(poller.poll(0))
                if not all(events.get(fd, 0) & select.POLLIN and _pidfd_target(fd) == -1
                           for fd in pinned):
                    return False
                with _lease_slots(lease, self.limit) as (slots, entries):
                    probe.require(os.path.samestat(lease_id, os.fstat(lease)) and
                                  os.path.samestat(ledger, os.fstat(slots)) and
                                  os.pread(lease, 65537, 0) == stamp,
                                  'mapping ledger changed')
                    if token not in entries:
                        return False
                    current = os.stat(token, dir_fd=slots, follow_symlinks=False)
                    probe.require(os.path.samestat(current, os.fstat(slot)), 'mapping slot changed')
                    os.rmdir(token, dir_fd=slots)
                    return True

            def reclaim():
                probe.require(os.getpid() == observer, 'foreign mapping observer')
                with guard:
                    probe.require(active, 'inactive mapping observer')
                    return release_if_reaped()

            try:
                yield reclaim
            finally:
                with guard:
                    active = False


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
    with ExitStack() as stack:
        with budget._pair(lease) as (children, publish):
            receipt['reserved'] = budget.lease_used(lease)
            clients = receipt['clients'] = {}
            # Only context setup uses the empty (non-MPS) directory. Retire it
            # before a mapped pair becomes visible to a separate custodian.
            with tempfile.TemporaryDirectory(prefix='q4t-vmm-') as temp:
                direct = owned_mps.private_environment(temp)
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
            receipt['reservation'] = publish()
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
