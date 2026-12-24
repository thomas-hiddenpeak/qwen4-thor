"""Exercise v28 durable limits and the native managed admission sequence."""
import copy
import fcntl
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usage_handoff_contract import COUNTS, SECOND, SERVICE, Session, ledger, policy
from tools.serve_recovery import access_io, quota_policy, quota_store

STATS = dict(inspections=0, rejected=0, updates=0)


class Limits(Session):
    def __init__(self, binary, directory, exe):
        super().__init__(binary, directory)
        self.exe = exe
        self.head = self.root / 'client-limits/policy.json'
        self.pending = self.head.with_name('policy.pending')
        self.initial = quota_policy.from_base(policy())
        quota_store.initialize_bound(self.binding, self.initial)
        self.instances = {}

    def inspect(self, valid=True):
        root = self.head.parent
        def snapshot():
            return {p: (p.stat().st_ino, p.stat().st_ctime_ns, p.read_bytes())
                    for p in root.iterdir()}
        before = snapshot()
        row = subprocess.run([self.exe, 'service', 'verify-limits', '--state', self.root,
                              '--service-id', SERVICE], capture_output=True, timeout=5,
                             env={'PATH': '/nonexistent'})
        assert before == snapshot()
        if valid:
            expected = quota_policy.describe(self.data())
            expected.update(format='q4t-managed-limits-v1')
            assert row.returncode == 0 and not row.stderr
            assert json.loads(row.stdout) == expected
            STATS['inspections'] += 1
        else:
            assert row.returncode == 1 and not row.stdout
            assert all(k not in row.stderr for k in (b'client_0', b'gateway_token',
                                                       SERVICE.encode()))
            STATS['rejected'] += 1

    def data(self):
        return json.loads(self.head.read_bytes())['state']['policy']

    def update(self, rpm=1, size=None, inflight=2, version=None):
        with quota_store.open_bound(self.binding) as writer:
            source = writer.head['state']['policy']
            clients = copy.deepcopy(source['clients'])
            if size is not None:
                clients.extend(policy(size)['clients'][len(clients):])
            clients[0].update(requests_per_minute=rpm, max_inflight=inflight)
            if version == 3:
                for client in clients:
                    client['max_body_bytes'] = client.pop('max_file_body_bytes')
            value = quota_policy.desired(source, clients, version)
            receipt = writer.transact(str(uuid.uuid4()), source['revision'], value)
        assert receipt['policy_sha256'] == quota_policy.digest(value)
        STATS['updates'] += 1
        return value

    def launch(self, generation, *, token=None, service=SERVICE):
        index = self.start(generation, service=service)
        boot = dict(policy(), gateway_token=token or f'{generation + 100:064x}')
        self.instances[index] = (generation, boot)
        return index

    def bind(self, i, *, delay=0, valid=True, alignment=None, legacy=None):
        generation, boot = self.instances[i]
        accepted = self.call('attach', bootstrap=boot, index=i, generation=generation,
                             delay=delay, alignment=alignment, legacy=legacy)
        assert accepted is (True if valid else None)

    def wait(self, i, revision):
        def arrived(row):
            if not row['current'] or not row['ready']:
                return False
            return self.model(i)['revision'] == revision
        return self.until(arrived)

    def hold(self, i, *, live=False, parked=False, rounds=20):
        for _ in range(rounds):
            row = self.call('step', advance=100_000_000, parked=parked)
            assert row['ready'] == live
            assert self.model(i)['jobs'] == live
            time.sleep(.005)
        return row

    def seal(self, i):
        assert self.call('freeze')
        self.until(lambda row: row['sealed'])
        assert self.model(i)['frozen']
        frozen = self.state()['snapshot']
        assert frozen['policy_sha256'] == quota_policy.digest(self.data())
        self.detach()
        return frozen


def restart(c):
    c.inspect()
    old = c.launch(1)
    c.bind(old)
    assert not c.wait(old, 0)['exact']
    assert not c.model(old)['publications']
    c.consume(old, True)
    assert c.model(old, 'reserve')['ok']
    c.update(rpm=2, size=64)
    c.wait(old, 1)
    assert c.model(old, 'settle')['ok']
    for batch in (False, True):
        c.consume(old, batch)
        assert not c.model(old, 'reserve', batch)['ok']
    c.consume(old, client='client_63')
    c.update(rpm=1)
    c.wait(old, 2)
    assert c.model(old)['requests'] == 2
    assert c.model(old)['publications'] == 2
    frozen = c.seal(old)
    new = c.launch(2)
    c.bind(new, delay=60 * SECOND)
    assert c.wait(new, 2)['exact']
    assert c.model(new)['receipt'] == ledger.digest(frozen)
    assert c.model(new)['publications'] == 1
    for batch in (False, True):
        row = c.model(new, batch=batch)
        assert (row['requests'], row['tokens']) == (2, 10)
        assert not c.model(new, 'reserve', batch)['ok']
    assert not c.model(new, 'reserve', client='client_63')['ok']
    c.consume(new, client='client_62')
    c.seal(new)
    c.inspect()
    print('PASS 64 clients, updates with active leases, exact two-domain recovery and added slots')


def uncertain(c, fault):
    original = c.path.read_bytes()
    c.update(rpm=3)
    i = c.launch(1)
    c.bind(i)
    assert c.call('fault', mode=fault)
    state = c.until(lambda row: row['intercepted'] == 1)
    assert not state['current'] and not state['ready']
    assert c.path.read_bytes() == original and not c.model(i)['jobs']
    assert c.model(i)['revision'] == 1 and c.model(i)['publications'] == 1
    if fault == 'policy-lost':
        c.update(rpm=2)
    wanted = c.data()['revision']
    c.wait(i, wanted)
    assert c.model(i)['publications'] == wanted
    c.consume(i)
    c.seal(i)
    COUNTS['faults'] += 1
    print('PASS no premature usage or duplicate publication after', fault)


def outages(c):
    original = c.head.read_bytes()
    c.update()
    i = c.launch(1)
    c.bind(i)
    c.wait(i, 1)
    c.consume(i)
    current = c.head.read_bytes()
    c.head.unlink()
    assert not c.hold(i, live=True)['current']
    assert not c.head.exists() and not c.model(i, 'reserve')['ok']
    c.head.write_bytes(original)
    c.head.chmod(0o600)
    assert not c.hold(i, live=True)['current']
    assert c.model(i)['revision'] == 1
    c.head.write_bytes(current)
    c.wait(i, 1)
    frozen = c.seal(i)
    before = c.path.read_bytes()
    c.head.unlink()
    next_owner = c.launch(2)
    c.bind(next_owner, delay=60 * SECOND)
    c.hold(next_owner)
    assert c.path.read_bytes() == before and not c.head.exists()
    c.head.write_bytes(current)
    c.head.chmod(0o600)
    assert c.wait(next_owner, 1)['exact']
    assert c.model(next_owner)['receipt'] == ledger.digest(frozen)
    assert not c.model(next_owner, 'reserve')['ok']
    print('PASS active policy survives missing and regressed state, successor requires fresh read')


def exclusive(c):
    c.update()
    i = c.launch(1)
    c.bind(i)
    before = c.path.read_bytes()
    c.hold(i, parked=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as claim:
        claim.bind(access_io.claim_address(SERVICE, 'limits'))
        c.hold(i)
    with c.head.with_name('writer.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        c.inspect(False)
        c.hold(i)
        assert c.path.read_bytes() == before
    c.wait(i, 1)
    assert c.model(i)['publications'] == 1
    print('PASS parked startup, original reader claim and busy writer defer usage without relaunch')


def identity(c):
    c.update()
    foreign = c.launch(1, service=str(uuid.uuid4()))
    c.bind(foreign, valid=False)
    wrong = c.launch(1, token='f' * 64)
    c.bind(wrong)
    original = c.path.read_bytes()
    c.hold(wrong)
    assert not c.model(wrong)['publications'] and c.path.read_bytes() == original
    c.detach()
    owner = c.launch(2)
    c.bind(owner)
    c.wait(owner, 1)
    assert not c.model(wrong)['jobs'] and not c.model(foreign)['jobs']
    assert c.model(owner, 'exit') and not c.step()['ready']
    print('PASS service, credential and dead owner checks deny cross-generation recovery')


def capacity(c):
    i = c.launch(1)
    c.update(inflight=256)
    c.bind(i)
    c.hold(i)
    assert c.state()['phase'] == 'empty' and not c.model(i)['publications']
    c.update()
    c.wait(i, 2)
    assert c.model(i)['publications'] == 1
    print('PASS excessive aggregate fair capacity waits for a corrected durable revision')


def during_guard(c):
    i = c.launch(1)
    c.bind(i, delay=60 * SECOND)
    c.until(lambda row: row['current'] and c.state()['phase'] == 'active')
    c.update(inflight=256)
    c.hold(i)
    assert not c.step(61)['ready']
    c.hold(i)
    assert not c.model(i)['receipt'] and not c.model(i)['publications']
    c.update()
    assert not c.wait(i, 2)['exact']
    assert c.model(i)['publications'] == 1
    print('PASS revised limits during the Guardian window block stale startup and allow correction')


def last_poll(c, in_flight=False):
    # Complete a successful load inside the last second of the gate, then
    # commit an incompatible revision before the ordinary refresh is due.
    i = c.launch(1)
    c.bind(i, delay=60 * SECOND)
    c.until(lambda row: row['current'] and c.state()['phase'] == 'active')
    c.step(59.55)
    if in_flight:
        # The I/O helper may have completed its read. Do not collect
        # the reply until after the deadline.
        time.sleep(.08)
    else:
        for _ in range(20):
            assert not c.step()['ready']
            time.sleep(.004)
        assert c.step()['current']
    c.update(inflight=256)
    c.step(.52)
    for _ in range(20):
        assert not c.step()['ready'] and not c.model(i)['jobs']
        time.sleep(.004)
    assert not c.model(i)['receipt']
    c.update()
    assert not c.wait(i, 2)['exact']
    assert c.model(i)['publications'] == 1
    print('PASS commit after the last pre-deadline poll cannot release stale quotas',
          'in flight' if in_flight else 'cached')


def delayed(c):
    last_poll(c, in_flight=True)


def align(c, mixed=False):
    # Both transitions are valid in the original writer. The bootstrap
    # model did not see the intermediate explicit file capacity change.
    with quota_store.open_bound(c.binding) as writer:
        clients = copy.deepcopy(c.initial['clients'])
        for client in clients:
            client['max_file_body_bytes'] = client['max_body_bytes']
        if mixed:
            clients[0]['requests_per_minute'] = 4
        first = quota_policy.desired(c.initial, clients)
        writer.transact(str(uuid.uuid4()), 0, first)
        STATS['updates'] += 1
    c.update(version=3)
    return first


def aligned(c):
    align(c)
    i = c.launch(1)
    c.bind(i)
    assert c.call('fault', mode='policy-lost')
    assert not c.until(lambda row: row['intercepted'] == 1)['ready']
    assert c.state()['phase'] == 'empty' and not c.model(i)['jobs']
    COUNTS['faults'] += 1
    c.wait(i, 2)
    assert c.model(i)['publications'] == 2
    c.seal(i)
    print('PASS skipped aligned v4 predecessor verified from receipts before v3 downgrade')


def evidence(c):
    first = align(c, mixed=True)
    wrong = copy.deepcopy(first)
    wrong['clients'][0]['requests_per_minute'] = 2
    for generation, supplied in enumerate((None, wrong), 1):
        i = c.launch(generation)
        c.bind(i, alignment=supplied)
        c.hold(i)
        assert not c.model(i)['publications'] and c.state()['phase'] == 'empty'
        c.detach()
    i = c.launch(3)
    c.bind(i, alignment=first)
    expected = c.head.read_bytes()
    for field in ('request_sha256', 'policy_sha256'):
        damaged = json.loads(expected)
        damaged['state']['receipts'][-2][field] = 'b' * 64
        damaged['sha256'] = ledger.digest(damaged['state'])
        c.head.write_bytes(ledger.canonical(damaged))
        c.hold(i)
        assert not c.model(i)['publications'] and c.state()['phase'] == 'empty'
    c.head.write_bytes(expected)
    c.wait(i, 2)
    assert c.model(i)['publications'] == 2
    print('PASS mixed predecessor requires the exact saved policy and both receipt hashes')


def revised(c):
    first = align(c)
    i = c.launch(1)
    c.bind(i)
    c.wait(i, 2)
    c.update(rpm=2)
    c.wait(i, 3)
    for batch in (False, True):
        c.consume(i, batch)
    frozen = c.seal(i)
    for generation, supplied in ((2, None), (3, first)):
        i = c.launch(generation)
        c.bind(i, delay=60 * SECOND, alignment=supplied)
        assert c.wait(i, 3)['exact']
        assert c.model(i)['receipt'] == ledger.digest(frozen)
        assert c.model(i)['publications'] == 3
        for batch in (False, True):
            status = c.model(i, batch=batch)
            assert (status['requests'], status['tokens']) == (1, 5)
        frozen = c.seal(i)
    print('PASS v3 update after downgrade retains the two receipts across exact restarts')


def historical(c):
    # No prior observation by this controller. The latest v3 may also
    # change the body cap after the original checked downgrade.
    first = align(c, mixed=True)
    legacy = c.data()
    with quota_store.open_bound(c.binding) as writer:
        clients = copy.deepcopy(legacy['clients'])
        clients[0]['max_body_bytes'] = 32768
        newer = quota_policy.desired(legacy, clients)
        writer.transact(str(uuid.uuid4()), 2, newer)
        STATS['updates'] += 1
    raw = c.head.read_bytes()
    i = c.launch(1)
    c.bind(i, alignment=first, legacy=legacy)
    for index in (0, 1):
        for field in ('request_sha256', 'policy_sha256'):
            damaged = json.loads(raw)
            damaged['state']['receipts'][index][field] = 'b' * 64
            damaged['sha256'] = ledger.digest(damaged['state'])
            c.head.write_bytes(ledger.canonical(damaged))
            c.hold(i)
            assert not c.model(i)['publications'] and c.state()['phase'] == 'empty'
    c.head.write_bytes(raw)
    c.wait(i, 3)
    assert c.model(i)['publications'] == 3 and c.head.read_bytes() == raw
    c.seal(i)
    print('PASS supplied historical pair bound to both original revisions and four hashes')


def live_gap(c):
    i = c.launch(1)
    c.bind(i)
    c.wait(i, 0)
    c.consume(i)
    align(c)
    c.wait(i, 2)
    assert c.model(i)['publications'] == 2 and not c.model(i, 'reserve')['ok']
    print('PASS two committed revisions between live polls keep the spent quota')


def unaligned(c):
    # A self-consistent envelope cannot authorize an invalid one-step
    # downgrade. Preserve the committed bytes for investigation.
    next_policy = c.update(version=3)
    broken = json.loads(c.head.read_bytes())
    for row in next_policy['clients']:
        row['max_body_bytes'] = 65536
    broken['state']['policy'] = next_policy
    broken['state']['receipts'][0].update(
        request_sha256=ledger.digest(dict(expected_revision=0, policy=next_policy)),
        policy_sha256=quota_policy.digest(next_policy))
    broken['sha256'] = ledger.digest(broken['state'])
    raw = ledger.canonical(broken)
    c.head.write_bytes(raw)
    i = c.launch(1)
    c.bind(i)
    c.hold(i)
    assert c.head.read_bytes() == raw and not c.model(i)['publications']
    assert c.state()['phase'] == 'empty'
    print('PASS unaligned single-step downgrade rejected without a model publication')


def pending(c):
    c.update()
    before = c.head.read_bytes()
    c.update(rpm=3, version=3)
    expected = c.head.read_bytes()
    c.head.write_bytes(before)
    bad = json.loads(expected)
    bad['state']['receipts'][0]['policy_sha256'] = 'e' * 64
    bad['sha256'] = ledger.digest(bad['state'])
    c.pending.write_bytes(ledger.canonical(bad))
    c.pending.chmod(0o600)
    c.inspect(False)
    i = c.launch(1)
    c.bind(i)
    c.hold(i)
    assert c.head.read_bytes() == before and c.pending.read_bytes() == ledger.canonical(bad)
    c.pending.write_bytes(expected)
    c.inspect(False)
    c.wait(i, 2)
    assert c.head.read_bytes() == expected and not c.pending.exists()
    c.inspect()
    c.seal(i)
    print('PASS conflicting prefix refused and authorized pending v4 to v3 promotion matches original')


def integrity(c):
    for n in range(130):
        c.update(rpm=n + 1)
    c.inspect()
    original = c.head.read_bytes()
    assert len(json.loads(original)['state']['receipts']) == 128
    for mode in ('wire', 'policy', 'request', 'gap', 'token', 'wrong-family',
                 'owner', 'duplicate', 'private', 'slots'):
        head = json.loads(original)
        rows = head['state']['receipts']
        value = head['state']['policy']
        if mode == 'wire':
            rows[-1]['policy_sha256'] = ledger.digest(value)
        elif mode == 'policy':
            value['clients'][0]['requests_per_minute'] += 1
        elif mode == 'request':
            rows[-1]['request_sha256'] = 'a' * 64
        elif mode == 'gap':
            rows.pop(5)
        elif mode == 'token':
            value['gateway_token'] = 'b' * 64
            rows[-1]['request_sha256'] = ledger.digest(
                dict(expected_revision=129, policy=value))
        elif mode == 'wrong-family':
            head['format'] = 'q4t-client-usage-store-v1'
        elif mode == 'owner':
            head['service_id'] = str(uuid.uuid4())
        elif mode == 'duplicate':
            rows[-1]['id'] = rows[0]['id']
        elif mode == 'private':
            c.head.chmod(0o644)
        else:
            value['clients'][1]['id'] = value['clients'][0]['id']
        head['sha256'] = ledger.digest(head['state'])
        c.head.write_bytes(ledger.canonical(head))
        c.inspect(False)
        c.head.chmod(0o600)
    c.head.write_bytes(original)
    c.inspect()
    print('PASS original 128-receipt rollover, semantic hashes and ten independent refusals')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    binary, engine = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
    for scenario in (restart, 'policy-lost', 'policy-hash', outages, exclusive,
                     identity, capacity, during_guard, last_poll, delayed, aligned,
                     evidence, revised, historical, live_gap, unaligned, pending, integrity):
        with tempfile.TemporaryDirectory(dir=binary.parent) as directory:
            case = Limits(binary, Path(directory), engine)
            try:
                if isinstance(scenario, str):
                    uncertain(case, scenario)
                else:
                    scenario(case)
            finally:
                case.close()
    print('PASS counts', json.dumps({**STATS, 'fixtures': COUNTS['fixtures'],
          'backends': COUNTS['backends'], 'faults': COUNTS['faults']}, sort_keys=True))
