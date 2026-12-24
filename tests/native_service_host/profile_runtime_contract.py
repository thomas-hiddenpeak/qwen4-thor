"""Drive only the owned CPU controller fixture and disposable profile stores."""
import contextlib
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selection_contract import BASE, BINDINGS, BOOT, SECOND, TOTAL, policy
from tools.serve_recovery import access_io, access_store, ledger, profile_store

if not __debug__:
    raise SystemExit('Enable assertions')
PRIMARY = BINDINGS['primary']['qualification']['startup_required_bytes']
LIGHT = BINDINGS['light']['qualification']['startup_required_bytes']


class Controller:
    def __init__(self, binary, directory, initial=BASE, profiles=BINDINGS, history=None,
                 service_id=None):
        self.root = Path(directory) / 'fixture'
        self.root.mkdir(mode=0o700)
        self.id = service_id or str(uuid.uuid4())
        self.binding = access_store.binding(self.root, self.id)
        self.policy = self.root / 'profile-selection/policy.json'
        profile_store.initialize_bound(self.binding, dict(initial, revision=0))
        if history:
            self.policy.write_bytes(ledger.canonical(dict(
                history, service_id=self.id, state_identity=self.binding['state_identity'])))
        self.address = access_io.claim_address(self.id, 'profiles')
        self.ns = SECOND
        self.process = subprocess.Popen(
            [binary], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={'PATH': '/nonexistent'}, close_fds=True)
        assert self.call(id=self.id, boot=BOOT, bindings=profiles) is True

    def call(self, **request):
        self.process.stdin.write(ledger.canonical(request)+b'\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def tick(self, op='step', **kwargs):
        return self.call(op=op, ns=self.ns, **kwargs)

    def until(self, condition, op='step', **kwargs):
        end = time.monotonic()+3
        while time.monotonic() < end:
            result = self.tick(op, **kwargs)
            if condition(result):
                return result
            time.sleep(.004)
        raise AssertionError((op, result['reason']))

    def ready(self):
        result = self.until(lambda r: r['state'] is not None)
        assert result['reason'] == ''
        return result['state']

    def children(self):
        child = self.tick('children')
        return [child] if child else []

    def signal(self, child, signum):
        fd = os.pidfd_open(child)
        try:
            assert self.children() == [child]
            signal.pidfd_send_signal(fd, signum)
        finally:
            os.close(fd)

    def old(self):
        return profile_store.execute(self.binding, dict(op='load', sequence=1))

    def switch(self, generation=1):
        result = self.tick('switch', target='light',
                           reason='confirmed_memory_fault', generation=generation)
        assert result['result'] and not result['state']

    def plan(self, free=PRIMARY, fault=False, generation=1, primary=0, sample=None):
        return self.tick('preflight', available=free, total=TOTAL, primary=primary,
                         light=0, floor_total=TOTAL, fault=fault, generation=generation,
                         sample=self.ns if sample is None else sample)['preflight']

    def drain(self):
        end = time.monotonic()+3
        while time.monotonic() < end:
            v = self.plan()
            assert not v['ready']
            if not self.children():
                assert v['reason'] == 'profile_worker_reap'
                self.ns += 100
                assert self.plan(sample=self.ns - 1)['reason'] == 'memory_unknown'
                assert self.plan()['reason'] == 'memory_unknown'
                return
            time.sleep(.004)
        raise AssertionError('profile worker not reaped')

    def close(self):
        if self.process.poll() is None:
            self.until(lambda r: r['result'], 'close')
            assert not self.children()
            self.process.stdin.close()
            assert self.process.wait(timeout=3) == 0
        self.process.stdout.close()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as claim:
            claim.bind(self.address)


@contextlib.contextmanager
def fixture(binary, **options):
    with tempfile.TemporaryDirectory(dir=binary.parent) as directory:
        c = Controller(binary, directory, **options)
        try:
            yield c
        finally:
            c.close()


def interruption(binary):
    with fixture(binary) as c:
        assert c.ready()['revision'] == 1
        c.ns += SECOND
        c.switch()
        assert c.tick()['state'] is None
        # Freeze polling after the request. Observe the actual rename, then
        # lose the reply by terminating only this fixture's direct helper.
        end = time.monotonic()+3
        while json.loads(c.policy.read_bytes())['state']['policy']['revision'] < 2:
            assert time.monotonic() < end
            time.sleep(.005)
        child, = c.children()
        c.signal(child, signal.SIGKILL)
        time.sleep(.03)
        stopped = c.until(lambda _: not c.children(), freeze=True)
        assert not stopped['state']
        written = c.old()
        assert written['revision'] == 2 and written['pending']['source_generation'] == 1
        c.ns += 2 * ledger.DAY
        assert not c.tick(freeze=True)['state'] and not c.children()
        recovered = c.ready()
        assert recovered == c.old() == policy.resume(written, ledger.Stamp(BOOT, c.ns))
        assert recovered['history'] == written['history'] and len(recovered['history']) == 1
        assert recovered['clock']['logical_ns'] == SECOND
        receipts = json.loads(c.policy.read_bytes())['state']['receipts']
        assert len(receipts) == 3 and receipts[1]['id'] == written['pending']['request_id']
        for generation, name in [(1, 'light'), (2, 'primary')]:
            result = c.tick('confirm', generation=generation, capacity=written['profiles'][name])
            assert not result['result'] and result['state'] == recovered
        assert c.tick('confirm', generation=2, capacity=written['profiles']['light'])['result']
        done = c.ready()
        assert done == c.old() and done['selected'] == 'light' and not done['pending']
        assert not c.tick('switch', target='primary', reason='sustained_memory_recovery',
                          generation=2)['result']
    print('PASS lost reply, exact replay, resume, cooldown and only a new matching generation')


def stalls(binary):
    with fixture(binary) as c:
        assert c.ready()['revision'] == 1
        child, = c.children()
        c.signal(child, signal.SIGSTOP)
        end = time.monotonic()+2
        while Path(f'/proc/{child}/stat').read_text().split(') ')[1][0] != 'T':
            assert time.monotonic() < end
            time.sleep(.005)
        c.switch()
        assert not c.tick()['state']
        c.ns += 2*SECOND-1
        for _ in range(100):
            assert c.tick()['reason'] == 'profile_commit_wait'
        assert c.children() == [child]
        c.ns += 1
        assert c.tick()['reason'] == 'reader_timeout'
        c.until(lambda _: not c.children(), freeze=True)
        assert c.old()['revision'] == 1
        c.ns += SECOND
        assert c.ready()['revision'] == 3
        for _ in range(2):
            child, = c.children()
            c.signal(child, signal.SIGKILL)
            c.until(lambda _: not c.children(), freeze=True)
            c.ns += SECOND
            if not _:
                assert c.ready()['revision'] == 4
        assert c.tick()['reason'] == 'reader_budget' and not c.children()
        c.ns = 61*SECOND
        assert c.ready()['revision'] == 5
    print('PASS stopped helper, 100 responsive polls, two-second deadline and rolling start budget')


def locks(binary):
    with fixture(binary) as c:
        before = c.policy.read_bytes()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as occupied:
            occupied.bind(c.address)
            assert c.tick()['reason'] == 'profile_reader_busy' and not c.children()
        c.ns += SECOND
        with (c.policy.parent / 'writer.lock').open('rb') as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)
            c.until(lambda r: r['reason'] == 'profile_state_unavailable')
            assert c.policy.read_bytes() == before
            child, = c.children()
        c.ns += SECOND
        current = c.ready()
        assert c.children() == [child] and current == c.old()
        saved = c.policy.read_bytes()
        c.policy.write_bytes(b'{')
        c.switch()
        c.until(lambda r: r['reason'] == 'profile_state_unavailable')
        assert c.policy.read_bytes() == b'{'
        c.policy.write_bytes(saved)
        c.ns += SECOND
        assert c.ready()['revision'] == 3
        c.until(lambda r: r['result'], 'park')
        assert not c.children()
        c.policy.unlink()
        c.tick('unpark')
        c.until(lambda r: r['reason'] == 'profile_state_unavailable')
        assert not c.policy.exists()
    with fixture(binary) as c:
        original = c.root.rename(c.root.with_name('prior'))
        c.root.mkdir(mode=0o700)
        replacement = access_store.binding(c.root,c.id)
        profile_store.initialize_bound(replacement, BASE)
        before = c.policy.read_bytes()
        c.until(lambda r: r['reason'] == 'profile_state_unavailable')
        assert c.policy.read_bytes() == before
        assert (original/'profile-selection/policy.json').exists()
    print('PASS legacy claim, busy store, invalid or missing head and valid directory substitution')


def preflight(binary):
    with fixture(binary) as c:
        assert c.ready()['selected'] == 'primary'
        assert c.plan(sample=c.ns+1)['reason'] == 'memory_unknown'
        c.drain()
        c.ns += 1
        assert c.plan(LIGHT)['reason'] == 'memory_headroom'
        assert c.ready()['revision'] == 2
        assert c.plan(LIGHT)['reason'] == 'cold_memory_capacity'
        prepared = c.ready()
        assert prepared['pending']['target'] == 'light'
        c.drain()
        assert not c.plan()['ready']
        c.ns += SECOND
        assert c.plan()['target'] == 'light' and c.plan()['ready']
        assert c.old() == prepared and not c.children()
        assert not c.plan(generation=2)['ready']
    with fixture(binary) as c:
        c.ready()
        assert c.plan(fault=True, generation=7)['reason']=='profile_memory_fault_switch_wait'
        pending = c.ready()['pending']
        assert pending['reason']=='confirmed_memory_fault' and pending['source_generation']==7
    print('PASS changed memory, durable downgrade, post-reap sample and changed generation')


def promotion(binary):
    with fixture(binary, initial=policy.historical(BASE)) as c:
        c.ready()
        c.switch()
        low = c.ready()
        assert c.tick('confirm', generation=2, capacity=low['profiles']['light'])['result']
        c.ready()
        c.ns += 300 * SECOND
        assert c.tick('switch', target='primary',
                      reason='sustained_memory_recovery', generation=2)['result']
        high = c.ready()
        assert high['pending']['target'] == 'primary'
        c.drain()
        c.ns += 1
        assert not c.plan(primary=PRIMARY+1)['ready']
        resumed = c.ready()
        assert high['pending'] == resumed['pending'] and resumed['selected'] == 'light'
        assert len(resumed['history']) == 2
        end = time.monotonic()+2
        while time.monotonic() < end:
            v = c.plan(primary=PRIMARY+1, generation=3)
            if v['ready']:
                break
            time.sleep(.004)
            c.ns += SECOND
        assert v == {'target':'light', 'reason':'resume_light', 'ready':True}
        assert not c.children()
        assert c.old() == resumed
        assert not c.plan(primary=PRIMARY+1, generation=3, fault=True)['ready']
        assert c.old() == resumed
    print('PASS measured floor interrupts promotion, retains charged intent and resumes light')


def lost_resume(binary):
    with fixture(binary) as c:
        # Do not consume the first resume receipt. A replacement has to
        # resubmit its own resume before it can report eligibility.
        c.until(lambda r: r['reason'] == 'profile_resume_wait')
        end = time.monotonic()+3
        while json.loads(c.policy.read_bytes())['state']['policy']['revision'] < 1:
            assert time.monotonic() < end
            time.sleep(.004)
        child, = c.children()
        c.signal(child, signal.SIGKILL)
        time.sleep(.03)
        c.until(lambda _: not c.children(), freeze=True)
        first = c.old()
        assert first['revision'] == 1
        c.ns += 10*SECOND
        assert c.ready() == policy.resume(first, ledger.Stamp(BOOT,c.ns))
        assert c.old()['revision'] == 2
    print('PASS lost resume receipt requires a second durable resume by the replacement')


def blocked_confirmation(binary):
    with fixture(binary) as c:
        c.ready()
        c.switch()
        pending = c.ready()
        child, = c.children()
        with (c.policy.parent / 'writer.lock').open('rb') as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)
            assert c.tick('confirm', generation=2,
                          capacity=pending['profiles']['light'])['result']
            c.until(lambda r: r['reason'] == 'profile_state_unavailable')
            c.ns += 300 * SECOND
        confirmed = c.ready()
        assert c.children() == [child] and c.old() == confirmed
        assert not c.tick('switch', target='primary',
                          reason='sustained_memory_recovery', generation=2)['result']
        assert confirmed['clock']['logical_ns'] == pending['clock']['logical_ns']
        assert confirmed['revision'] == 4 and confirmed['selected'] == 'light'
        c.ns += 300 * SECOND
        assert c.tick('switch', target='primary',
                      reason='sustained_memory_recovery', generation=2)['result']
        assert c.ready()['pending']['target'] == 'primary'
    print('PASS same worker retries a blocked confirmation without granting downtime credit')


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    for test in (interruption, stalls, locks, preflight, promotion, lost_resume,
                 blocked_confirmation):
        test(binary)


if __name__ == '__main__':
    main()
