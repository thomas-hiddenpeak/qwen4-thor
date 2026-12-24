"""Thor host differential tests on temporary synthetic v28 usage journals."""
import contextlib
import copy
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import access_io, access_store, ledger
from tools.serve_recovery import usage_policy as policy, usage_store as store

SERVICE = 'abcdef12-4567-4890-abcd-0123456789ab'
OWNER = dict(pid=11, start_ticks=23, boot_id=str(uuid.UUID(int=7)))
REBOOT = dict(OWNER, boot_id=str(uuid.UUID(int=8)))
SECOND = ledger.SECOND
STATS = dict(fixtures=0, matches=0, refusals=0, writes=0)


def snapshot(at=300, clients=2, batch=True):
    windows = []
    for index in range(clients):
        usage = dict(window_started=True, window_ns=str(at - 1),
                     requests='1', tokens='7', rpm_rejected='3', tpm_rejected='4',
                     admitted='19', settled_tokens='170')
        row = dict(usage, id='private_client_' + str(index))
        if batch:
            row['batch'] = dict(usage, requests='2', tokens='9', settled_tokens='211')
        windows.append(row)
    return dict(version=2 if batch else 1, captured_ns=str(at), policy_revision='31',
                policy_sha256='a' * 64, clients=windows)


def request(generation=1, owner=OWNER, value=None):
    result = dict(op='begin', generation=generation, owner=owner, sequence=1)
    if value is not None:
        result.update(op='seal', snapshot=value)
    return result


class Fixture:
    def __init__(self, directory, binary, exe):
        self.root = directory / 'fixture'
        self.root.mkdir(mode=0o700)
        self.binding = access_store.binding(self.root, SERVICE)
        store.initialize_bound(self.binding)
        self.journal = self.root / 'client-usage'
        self.path = self.journal / 'policy.json'
        self.pending = self.journal / 'policy.pending'
        self.exe = exe
        self.process = subprocess.Popen(
            [binary], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=dict(PATH='/nonexistent', LC_ALL='C'))
        STATS['fixtures'] += 1

    def call(self, op, **data):
        self.process.stdin.write(ledger.canonical(dict(data, op=op)) + b'\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def check(self, expected, op, **data):
        result = self.call(op, **data)
        assert result == expected, (op, data.get('request', {}).get('op'), type(result))
        STATS['refusals' if expected is None else 'matches'] += 1
        return result

    def read(self, allowed=True):
        before = self.files()
        result = subprocess.run(
            [self.exe, 'service', 'verify-usage', '--state', self.root,
             '--service-id', SERVICE], env=dict(PATH='/nonexistent'),
            capture_output=True, timeout=4)
        assert result.returncode == int(not allowed) and before == self.files()
        for word in (SERVICE, str(self.root), 'private_client', OWNER['boot_id'],
                     'window_ns', 'snapshot', 'receipts', 'owner', 'start_ticks'):
            assert word.encode() not in result.stderr + result.stdout
        if allowed:
            value = self.policy()
            assert not result.stderr and json.loads(result.stdout) == dict(
                policy.describe(value), format='q4t-managed-usage-v1')
        else:
            assert not result.stdout
        STATS['matches' if allowed else 'refusals'] += 1

    def files(self):
        def entry(p):
            s = p.lstat()
            b = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
            return s.st_ino, s.st_mtime_ns, s.st_ctime_ns, s.st_mode, b
        return {p: entry(p) for p in self.root.rglob('*')}

    def policy(self):
        return json.loads(self.path.read_bytes())['state']['policy']

    def execute(self, req, now, expected, native=True, original_id=None):
        before = self.path.read_bytes()
        if native:
            result = self.check(expected, 'execute', request=req, now=now)
            if expected is not None:
                assert store.execute(self.binding, req, now_ns=now) == expected
        else:
            result = store.execute(self.binding, req, now_ns=now)
            after = self.path.read_bytes()
            assert result == expected
            self.check(expected, 'execute', request=req, now=now)
            assert after == self.path.read_bytes()
        if expected is None:
            assert before == self.path.read_bytes()
            return
        state = json.loads(self.path.read_bytes())
        assert state['state']['policy'] == result
        if before != self.path.read_bytes():
            STATS['writes'] += 1
            row = state['state']['receipts'][-1]
            identifier = str(uuid.uuid5(uuid.UUID(SERVICE),
                                        f"client-usage:{req['generation']}:{req['op']}"))
            assert row == dict(id=original_id or identifier, revision=result['revision'],
                               policy_sha256=policy.digest(result),
                               request_sha256=ledger.digest(dict(
                                   expected_revision=result['revision'] - 1, policy=result)))

    def child(self):
        child = self.call('children')
        assert type(child) is int
        return child or None

    def signal(self, child, signum):
        fd = os.pidfd_open(child)
        try:
            assert self.child() == child
            signal.pidfd_send_signal(fd, signum)
        finally:
            os.close(fd)

    def wait(self, until, now):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            result = self.call('poll', now=now)
            if until(result):
                return result
            time.sleep(.005)
        raise AssertionError('worker deadline')

    def detach(self):
        for _ in range(400):
            if self.call('detach'):
                assert self.child() is None
                return
            time.sleep(.005)
        raise AssertionError('worker not reaped')

    def close(self):
        self.process.stdin.close()
        assert self.process.wait(timeout=5) == 0
        assert not self.process.stderr.read()
        self.process.stdout.close()
        self.process.stderr.close()


@contextlib.contextmanager
def fixture(binary, exe):
    with tempfile.TemporaryDirectory(dir=binary.parent) as tmp:
        c = Fixture(Path(tmp), binary, exe)
        try:
            yield c
        finally:
            c.close()


def differential(c):
    c.read()
    prior = policy.initial()
    for gen in range(1, 71):
        owner = REBOOT if gen >= 35 else OWNER
        now = 1000 * gen
        active = policy.begin(prior, gen, owner, now)
        c.execute(request(gen, owner), now, active, bool(gen % 2))
        c.check(policy.restoration(active, owner['boot_id'], now), 'restore',
                value=active, boot=owner['boot_id'], now=now)
        frozen = snapshot(now + 100, clients=64 if gen == 69 else 2, batch=gen % 4 != 0)
        if gen == 69:
            for row in frozen['clients']:
                for window in [row, row['batch']]:
                    for key in policy.COUNTS:
                        window[key] = str(2**64 - 1)
        prior = policy.seal(active, gen, owner, frozen)
        c.execute(request(gen, owner, frozen), now + 100, prior, not gen % 2)
    assert len(json.loads(c.path.read_bytes())['state']['receipts']) == 128
    c.read()
    c.execute(request(1), 100000, None)
    c.execute(request(70, REBOOT, snapshot(70100)), 100000, prior)
    c.execute(request(70, REBOOT, snapshot(70101)), 100000, None)
    # No exact restoration after a gap or uncertain activation.
    for gen in (72, 73, 2**63 - 1):
        active = policy.begin(prior, gen, REBOOT, 100000)
        c.execute(request(gen, REBOOT), 100000, active)
        c.check(dict(mode='unknown', snapshot=None), 'restore', value=active,
                boot=REBOOT['boot_id'], now=100000)
        prior = active
    print('PASS alternating writers, v1/v2, 128 receipts, 64 clients, gap and crash')


def boundaries(c):
    active = policy.begin(policy.initial(), 1, OWNER, 200)
    frozen = policy.seal(active, 1, OWNER, snapshot())
    exact = policy.begin(frozen, 2, OWNER, 400)
    other = policy.begin(frozen, 2, REBOOT, 100)
    for value in (policy.initial(), active, frozen, exact, other):
        c.check(True, 'validate', value=value)
    for value, owner in [(exact, OWNER), (other, REBOOT)]:
        expected = policy.restoration(value, owner['boot_id'], 1000)
        for now in (1000, 9000):
            c.check(expected, 'restore', value=value, boot=owner['boot_id'], now=now)
    c.check(None, 'restore', value=exact, boot=REBOOT['boot_id'], now=600)
    c.check(None, 'restore', value=exact, boot=OWNER['boot_id'], now=399)
    c.check(None, 'restore', value=frozen, boot=OWNER['boot_id'], now=900)
    c.check(True, 'transition', before=frozen, after=exact)
    c.check(None, 'transition', before=active, after=exact)
    c.check(None, 'transition', before=frozen, after=dict(exact, revision=5))
    for change in [
            lambda x: x.update(version=True), lambda x: x.update(extra=True),
            lambda x: x.update(phase='empty'), lambda x: x.update(source=None),
            lambda x: x.update(snapshot=None), lambda x: x.update(generation=0),
            lambda x: x.update(started_ns='0400'), lambda x: x.update(started_ns='299'),
            lambda x: x.update(revision=2**53), lambda x: x['owner'].update(pid=0),
            lambda x: x['source'].update(generation=0),
            lambda x: x['source'].update(boot_id='not-a-boot'),
            lambda x: x['snapshot'].update(policy_revision='01'),
            lambda x: x['snapshot'].update(version=1),
            lambda x: x['snapshot']['clients'][0].update(tokens='171'),
            lambda x: x['snapshot']['clients'][0]['batch'].update(requests='23'),
            lambda x: x['snapshot']['clients'][0]['batch'].update(window_started=False),
            lambda x: x['snapshot']['clients'][1].update(id='private_client_0'),
            lambda x: x['snapshot']['clients'][0].update(admitted=str(2**64))]:
        value = copy.deepcopy(exact)
        change(value)
        try:
            policy.validate(value)
            raise AssertionError('reference accepted')
        except (ValueError, TypeError):
            pass
        c.check(None, 'validate', value=value)
    c.execute(request(), 200, active)
    for req, now in [(request(2), 199), (request(1, REBOOT), 400),
                     (request(1, OWNER, snapshot()), 299),
                     (request(1, OWNER, snapshot(100)), 500),
                     (request(2, OWNER, snapshot()), 400),
                     (dict(request(2), op='reset'), 400),
                     (dict(request(2), extra=True), 400)]:
        c.execute(req, now, None)
    c.execute(request(1, OWNER, snapshot()), 400, frozen)
    c.read()
    print('PASS exact and cross-boot payloads, counter, timestamp and owner limits')




def interrupted(c):
    c.read()
    old = c.path.read_bytes()
    active = policy.begin(policy.initial(), 1, OWNER, 100)
    c.execute(request(), 100, active, False)
    prepared = c.path.read_bytes()
    c.path.write_bytes(old)
    c.pending.write_bytes(prepared)
    c.pending.chmod(0o600)
    c.read(False)
    c.execute(request(), 150, active)
    assert c.path.read_bytes() == prepared and not c.pending.exists()
    # A native seal recovered by the original manager before rename.
    frozen = policy.seal(active, 1, OWNER, snapshot())
    req = request(value=snapshot())
    c.execute(req, 400, frozen)
    target = c.path.read_bytes()
    c.path.write_bytes(prepared)
    c.pending.write_bytes(target)
    c.pending.chmod(0o600)
    assert store.execute(c.binding, req, now_ns=450) == frozen
    assert c.path.read_bytes() == target
    c.execute(req, 500, frozen)
    c.read()
    # A conflicting prefix, request fingerprint or previous head defeats
    # recovery even when the pending state has a valid enclosing digest.
    c.path.write_bytes(prepared)
    for field in ('prefix', 'predecessor', 'fingerprint', 'id'):
        changed = json.loads(target)
        receipts = changed['state']['receipts']
        if field == 'prefix':
            receipts[0]['request_sha256'] = '0' * 64
        elif field == 'predecessor':
            changed['previous_sha256'] = '1' * 64
        elif field == 'fingerprint':
            receipts[-1]['request_sha256'] = '2' * 64
        else:
            receipts[-1]['id'] = receipts[0]['id']
        changed['sha256'] = ledger.digest(changed['state'])
        c.pending.write_bytes(ledger.canonical(changed))
        c.pending.chmod(0o600)
        original = c.files()
        c.read(False)
        c.execute(req, 500, None)
        assert original == c.files()
        c.pending.unlink()
    c.pending.write_bytes(target[:100])
    c.pending.chmod(0o600)
    c.execute(req, 500, None)
    assert c.pending.read_bytes() == target[:100]
    c.pending.unlink()
    print('PASS two-way pending reconciliation, lost replies and conflicting histories')


def integrity(c):
    c.read()
    marker = c.root / 'client-usage.json'
    writer = c.journal / 'writer.lock'
    with writer.open() as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        c.read(False)
        c.execute(request(), 100, None)
    for path in (marker, writer, c.path):
        raw = path.read_bytes()
        for change in ('missing', 'link', 'symlink', 'truncated', 'readable', 'foreign'):
            temp = c.root.parent / 'original'
            path.rename(temp)
            if change == 'link':
                path.hardlink_to(temp)
            if change == 'symlink':
                path.symlink_to(temp)
            if change in ('truncated', 'readable', 'foreign'):
                path.write_bytes(raw[:20] if change == 'truncated' else
                                 raw.replace(SERVICE.encode(), OWNER['boot_id'].encode())
                                 if change == 'foreign' else raw)
                path.chmod(0o644 if change == 'readable' else 0o600)
            before = c.files()
            c.read(False)
            c.check(None, 'execute', request=request(), now=100)
            assert before == c.files()
            path.unlink(missing_ok=True)
            temp.rename(path)
    c.read()
    # Replace the root with a different valid installation using the same
    # service UUID. The session keeps the original inode pinned.
    c.root.rename(c.root.parent / 'held')
    c.root.mkdir(mode=0o700)
    store.initialize_bound(access_store.binding(c.root, SERVICE))
    before = c.files()
    c.check(None, 'execute', request=request(), now=200)
    assert before == c.files()
    print('PASS writer contention, invalid files, missing state and root substitution')


def begin(c, gen, now, gate, owner=OWNER):
    c.check(True, 'attach', generation=gen, owner=owner, barrier=gate, now=now)
    c.check(None, 'attach', generation=gen, owner=owner, barrier=gate, now=now)


def runtime(c):
    boot = OWNER['boot_id']
    c.check(True, 'open', boot=boot)
    now = time.monotonic_ns()
    begin(c, 1, now, now + 10 * SECOND)
    c.wait(lambda v: c.call('begun'), now + SECOND)
    assert not c.call('poll', now=now + 9 * SECOND)['ready']
    assert c.call('poll', now=now + 10 * SECOND) == dict(
        ready=True, payload='null', exact=False, sealed=False)
    child = c.child()
    assert child
    snap = snapshot(time.monotonic_ns())
    c.check(True, 'freeze', snapshot=snap)
    c.check(None, 'freeze', snapshot=snap)
    # Deliver a seal, lose its success reply, then replace the I/O worker.
    now += 11 * SECOND
    assert not c.call('poll', now=now)['ready']
    assert not c.call('poll', now=now)['ready']
    for _ in range(500):
        if c.policy()['phase'] == 'sealed':
            break
        time.sleep(.005)
    sealed = c.path.read_bytes()
    assert c.policy()['phase'] == 'sealed'
    c.signal(child, signal.SIGKILL)
    time.sleep(.04)
    for _ in range(500):
        assert not c.call('poll', now=now)['ready']
        if c.child() is None:
            break
        time.sleep(.005)
    assert c.child() is None
    now += 2 * SECOND
    c.wait(lambda v: v['sealed'], now)
    assert sealed == c.path.read_bytes() and c.child() != child
    c.detach()
    c.check(None, 'attach', generation=1, owner=OWNER, barrier=now, now=now)
    begin(c, 2, now, now + 60 * SECOND)
    result = c.wait(lambda v: v['ready'], now + SECOND)
    assert result == dict(ready=True, exact=True, sealed=False,
                          payload=ledger.canonical(snap).decode())
    assert c.call('poll', now=now + 2 * SECOND) == result
    c.detach()
    print('PASS bounded child, durable seal replay, generation guard and exact restoration')


def conservative(c):
    active = policy.begin(policy.initial(), 1, OWNER, 100)
    c.execute(request(), 100, active, False)
    frozen = policy.seal(active, 1, OWNER, snapshot())
    c.execute(request(value=snapshot()), 300, frozen, False)
    c.check(True, 'open', boot=OWNER['boot_id'])
    now = time.monotonic_ns()
    begin(c, 2, now, now + 60 * SECOND)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as claim:
        claim.bind(access_io.claim_address(SERVICE, 'usage'))
        for delay in (0, 3, 5, 59):
            assert not c.call('poll', now=now + delay * SECOND)['ready']
        assert c.child() is None
        result = c.call('poll', now=now + 60 * SECOND)
        assert result == dict(ready=True, exact=False, payload='null', sealed=False)
    # An exact old snapshot found after a conservative restore was offered
    # must never silently replace that payload.
    c.wait(lambda row: c.call('begun'), now + 62 * SECOND)
    assert c.call('poll', now=now + 63 * SECOND) == result
    c.detach()
    print('PASS unavailable claim, conservative deadline and immutable late reply')


def reboot(c):
    active = policy.begin(policy.initial(), 1, OWNER, 100)
    c.execute(request(), 100, active, False)
    frozen = policy.seal(active, 1, OWNER, snapshot())
    c.execute(request(value=snapshot()), 300, frozen, False)
    c.check(True, 'open', boot=REBOOT['boot_id'])
    now = time.monotonic_ns()
    c.check(None, 'attach', generation=2, owner=OWNER, barrier=now, now=now)
    begin(c, 2, now, now + 60 * SECOND, REBOOT)
    c.wait(lambda row: c.call('begun'), now + SECOND)
    assert not c.call('poll', now=now + 59 * SECOND)['ready']
    result = c.wait(lambda row: row['ready'], now + 60 * SECOND)
    expected = policy.restoration(c.policy(), REBOOT['boot_id'], now + 60 * SECOND)
    assert not result['exact'] and result['payload'] == ledger.canonical(expected['snapshot']).decode()
    c.detach()
    print('PASS cross-boot lifetime totals and two cleared minute windows after barrier')


def stalled(c):
    c.check(True, 'open', boot=OWNER['boot_id'])
    now = time.monotonic_ns()
    begin(c, 1, now, now + 60 * SECOND)
    with (c.journal / 'writer.lock').open() as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert not c.call('poll', now=now)['ready']
        child = c.child()
        assert child
        c.signal(child, signal.SIGSTOP)
        # Hold the child stopped until the outstanding operation expires.
        for sec in (0, 1, 2, 4, 7):
            assert not c.call('poll', now=now + sec * SECOND, hold=True)['ready']
        for _ in range(500):
            assert not c.call('poll', now=now + 8 * SECOND, hold=True)['ready']
            if c.child() is None:
                break
            time.sleep(.005)
        assert c.child() is None and c.policy() == policy.initial()
    c.wait(lambda v: c.call('begun'), now + 10 * SECOND)
    assert not c.call('poll', now=now + 59 * SECOND)['ready']
    assert c.call('poll', now=now + 60 * SECOND)['payload'] == 'null'
    c.detach()
    print('PASS stopped writer timed out and reaped without an early restore')




def supplied_id(c):
    old = c.path.read_bytes()
    active = policy.begin(policy.initial(), 1, OWNER, 100)
    with store.open_bound(c.binding) as writer:
        writer.transact('f7404707-5947-4646-8418-154c09620fca', 0, active)
    c.read()
    prepared = c.path.read_bytes()
    c.path.write_bytes(old)
    c.pending.write_bytes(prepared)
    c.pending.chmod(0o600)
    c.read(False)
    c.execute(request(), 150, active,
              original_id='f7404707-5947-4646-8418-154c09620fca')
    assert c.path.read_bytes() == prepared and not c.pending.exists()
    c.execute(request(value=snapshot()), 500, policy.seal(active, 1, OWNER, snapshot()))
    print('PASS original caller-supplied UUID retained across pending recovery')


def future(c):
    now = time.monotonic_ns()
    started = now + 100 * SECOND
    active = policy.begin(policy.initial(), 1, OWNER, started)
    c.execute(request(), started, active, False)
    c.check(True, 'open', boot=OWNER['boot_id'])
    begin(c, 1, now, now + 60 * SECOND)
    assert not c.wait(lambda row: c.call('begun'), now + SECOND)['ready']
    assert c.child()
    for i in (5, 59):
        assert not c.call('poll', now=now + i * SECOND)['ready']
    assert c.call('poll', now=now + 60 * SECOND) == dict(
        ready=True, exact=False, sealed=False, payload='null')
    assert c.policy() == active
    c.detach()
    print('PASS future activation falls back after timeout and full guard')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    binary, exe = (Path(x).resolve(strict=True) for x in sys.argv[1:])
    for test in (differential, boundaries, interrupted, integrity, runtime, conservative, reboot, stalled, supplied_id, future):
        with fixture(binary, exe) as c:
            test(c)
    print('PASS counts', json.dumps(STATS, sort_keys=True))
