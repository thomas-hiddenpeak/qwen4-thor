"""Thor, disposable state and CPU-only real Guardian tree surrogates."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from outer_contract import (BOOT, Compare, SERVICE, START, initialize, ledger,
                            outer_store, read, store, transact)
from tools.serve_recovery import deployment
from tools.serve_recovery.test_outer_reconcile import read_core, read_outer, until


if not __debug__:
    raise SystemExit('Enable assertions')

LIMITS = dict(term=50_000_000, kill=1_000_000_000)
PROTECTED = ('desired', 'quarantine', 'failures', 'generations',
             'not_before', 'circuit_until')
COUNTS = dict(fixtures=0, starts=0, rejections=0, comparisons=0)


@contextmanager
def fixture(running=True):
    binary, parent = (Path(s).resolve() for s in sys.argv[1:])
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        root = Path(folder)/'fixture'
        binding = initialize(root)
        for name in ('guardian.lock', 'deployment.lock'):
            (root/name).touch(mode=0o600)
        deployment.write_descriptor(root, dict(version=1, service_id=SERVICE,
                                    package=str(root/'package'), manifest_sha256='c'*64))
        outer_store.commit_once(binding, 'configure', dict(enabled=True), clock=lambda: START)
        if running:
            with store.Store(root, SERVICE, clock=lambda: START) as writer:
                transact(writer, 'desired', state='RUNNING')
        with subprocess.Popen([binary], cwd=folder, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, env={'PATH':'/nonexistent'}) as proc:
            c = Compare(proc)
            try:
                yield c, root, binding
            finally:
                proc.stdin.close()
                assert proc.wait(timeout=4) == 0
            COUNTS['fixtures'] += 1
            COUNTS['rejections'] += c.denials
            COUNTS['comparisons'] += c.matches


def pending(root):
    return read(root)['state']['policy']['pending']


def start(c, mode='normal', fail=0):
    row = c.call('start', revision=1, mode=mode, fail=fail)
    assert 'pid' in row and row['recorded'] is (fail != 2), row
    if mode not in ('orphan', 'timeout'):
        assert row['ready'] == {'root':row['pid']}
    c.same(False, 'exit')
    COUNTS['starts'] += 1
    return row


def finish(c, op='done'):
    if op:
        c.same(op != 'stop', op)
    until(lambda: c.call('exit') is True)
    c.reject('retire')


def drain(c):
    until(lambda: c.call('drain', **LIMITS) is True)


def retire(c, count=3, adopted=0, dispatched=True, already=False):
    c.same(dict(already_retired=already, retired=count, adopted=adopted,
                kernel_echild=True, root_exited=dispatched, model_actions=False,
                device_authorized=False), 'retire')


def preserved(root, binding, before):
    state = read_outer(binding)
    assert state['total'] == 1 and state['pending'] is None and len(state['starts']) == 1
    after = read_core(root, SERVICE)
    assert not any(after['active'].values())
    assert all(before[k] == after[k] for k in PROTECTED)
    return state['revision']


def ownership():
    with fixture(False) as (c, root, binding):
        c.same(True, 'existing')
        for name in ('guardian.lock', 'deployment.lock', 'writer.lock',
                     'outer-recovery/writer.lock'):
            with (root/name).open('rb') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                c.reject('start', revision=1)
        c.reject('start', revision=0)
        c.same('operator_intent', 'start', revision=1)
        assert read_outer(binding)['total'] == 0
    with fixture() as (c, root, binding):
        info = start(c)
        assert pending(root)['owner']['pid'] == info['pid']
        before = read_core(root, SERVICE)
        assert all(before['active'].values())
        c.reject('start', revision=3)
        c.reject('contend')
        c.reject('drain', **LIMITS)
        c.reject('retire')
        c.same(True, 'ping')
        finish(c, 'stop')
        drain(c)
        c.same(True, 'copied')
        retire(c)
        retire(c, 0, already=True)
        before['desired'] = 'STOPPED'
        revision = preserved(root, binding, before)
        c.same(True, 'release')
        c.same('operator_intent', 'start', revision=revision)
        assert read_outer(binding)['total'] == 1
    print('PASS dedicated owner, both locks, operator stop, single dispatch, replay, stopped resumption')


def descendants():
    with fixture() as (c, root, binding):
        info = start(c, 'orphan')
        before = read_core(root, SERVICE)
        orphan = Path('/proc')/str(info['ready']['orphan'])
        assert orphan.is_dir() and info['pid'] == pending(root)['owner']['pid']
        fd = os.pidfd_open(info['pid'])
        try:
            assert int((Path('/proc')/str(info['pid'])/'stat').read_text().rsplit(
                ')', 1)[1].split()[1]) == c.process.pid
            signal.pidfd_send_signal(fd, signal.SIGKILL)
        finally:
            os.close(fd)
        finish(c, None)
        assert orphan.is_dir()
        drain(c)
        assert not orphan.exists()
        retire(c, adopted=2)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c, 'timeout')
        before = read_core(root, SERVICE)
        finish(c)
        limits = dict(term=1_000_000, kill=1_000_000)
        c.same(False, 'drain', **limits)
        time.sleep(.015)
        c.reject('drain', **limits)
        c.reject('retire')
        assert pending(root) and before == read_core(root, SERVICE)
        with (root/'writer.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.same('protected', 'poll-drain', **limits)
        assert pending(root) and before == read_core(root, SERVICE)
        c.same('protected', 'poll-drain', **limits)
        assert pending(root) and read_core(root, SERVICE)['desired'] == 'STOPPED'
        c.reject('retire')
        c.reject('contend')
        before['desired'] = 'STOPPED'
        time.sleep(.5)
        c.same('confirmed', 'poll-drain', **limits)
        c.same(True, 'drain', **limits)
        retire(c, adopted=2)
        preserved(root, binding, before)
    print('PASS real root death, two adopted children, setsid, TERM resistance, timeout retention')


def interruptions():
    with fixture() as (c, root, binding):
        before = read_core(root, SERVICE)
        c.reject('start', revision=1, fail=1)
        assert (root/'outer-recovery/policy.pending').exists()
        c.reject('start', revision=1, fail=0)
        retire(c, 0, dispatched=False)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c, fail=2)
        assert not pending(root)['owner'] and (root/'outer-recovery/policy.pending').exists()
        before = read_core(root, SERVICE)
        c.reject('start', revision=2, fail=0)
        c.same(True, 'ping')
        finish(c)
        drain(c)
        retire(c)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c, fail=2)
        # Model failure before writing a single byte of the spawn receipt.
        (root/'outer-recovery/policy.pending').unlink()
        before = read_core(root, SERVICE)
        c.same(True, 'ping')
        finish(c)
        drain(c)
        retire(c)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c, fail=3)
        before = read_core(root, SERVICE)
        finish(c)
        drain(c)
        c.reject('retire')
        assert pending(root) and (root/'outer-recovery/policy.pending').exists()
        retire(c, 0, already=True)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c, 'protected')
        before = read_core(root, SERVICE)
        assert before['desired'] == 'STOPPED' and before['quarantine'] and before['failures']
        finish(c)
        drain(c)
        c.reject('retire', fail=2)
        assert (root/store.PENDING).exists() and pending(root)
        slots = json.loads((root/store.STATE).read_bytes())['state']['active']
        assert not slots['model'] and slots['controller'] and slots['gateway']
        retire(c, 1)
        preserved(root, binding, before)
    print('PASS interrupted charge, lost spawn receipt, model-first retirement, quarantine and intent')


def replacements():
    for name in ('service.json', 'writer.lock', 'outer-initialization.json',
                 'outer-recovery.json', 'outer-recovery/writer.lock',
                 'guardian.lock', 'deployment.lock'):
        with fixture() as (c, root, binding):
            start(c)
            before = read_core(root, SERVICE)
            path = root/name
            alt = path.with_name('replacement')
            alt.touch(mode=0o600)
            alt.write_bytes(path.read_bytes())
            alt.replace(path)
            c.same(True, 'ping')
            finish(c)
            drain(c)
            c.reject('retire')
            assert pending(root) and before == read_core(root, SERVICE)
    print('PASS replacement of either lock, service descriptor, markers and both writer files')


def history():
    with fixture() as (c, root, binding):
        start(c)
        finish(c)
        drain(c)
        path = root/store.STATE
        original = path.read_bytes()
        envelope = json.loads(original)
        state = envelope['state']
        state['active']['model']['owner']['boot_id'] = BOOT
        envelope['sha256'] = ledger.digest(state)
        path.write_bytes(ledger.canonical(envelope))
        assert read_core(root, SERVICE) == state
        c.reject('retire')
        assert pending(root) and read_core(root, SERVICE) == state
        path.write_bytes(original)
        before = read_core(root, SERVICE)
        retire(c)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        start(c)
        finish(c)
        drain(c)
        before = read_core(root, SERVICE)
        c.same(True, 'release')
        revision = read_outer(binding)['revision']
        c.same('unreconciled_attempt', 'start', revision=revision)
        c.reject('retire')
        assert pending(root) and before == read_core(root, SERVICE)
    print('PASS foreign boot and reacquired instance refused without clearing pending state')


def process_errors():
    with fixture() as (c, root, binding):
        start(c, 'orphan')
        before = read_core(root, SERVICE)
        finish(c)
        c.same(0, 'hide', parent=True)
        first = c.call("drain", **LIMITS)
        assert first is False, first
        drain(c)
        assert c.call("hide", parent=False) >= 2
        retire(c, adopted=2)
        preserved(root, binding, before)
    with fixture() as (c, root, binding):
        before = read_core(root, SERVICE)
        c.reject('start', 'outer dispatch unconfirmed', revision=1, fail_pin=True)
        c.same(1, 'hide', parent=False)
        assert not pending(root)['owner']
        c.reject('start', revision=2)
        c.reject('retire')
        observed = c.call('exit')
        assert type(observed) is bool, observed
        finish(c, None)
        drain(c)
        retire(c, 0)
        preserved(root, binding, before)
    print('PASS unreadable unrelated PID and direct child lost before pidfd acquisition')


def failed_dispatch():
    for pin in (False, True):
        for writer in ('outer-recovery/writer.lock', 'writer.lock'):
            with fixture() as (c, root, binding):
                before = read_core(root, SERVICE)
                c.same('unpinned' if pin else 'no-child', 'start', revision=1,
                       capture=True, fail_fork=not pin, fail_pin=pin)
                if pin:
                    c.same(1, 'hide', parent=False)
                    until(lambda: c.call('exit') is True)
                attempt = pending(root)
                assert attempt and attempt['owner'] is None
                with (root/writer).open('rb') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    c.same('protected', 'poll-retire')
                    c.reject('contend')
                    c.reject('start', revision=2)
                    assert pending(root) == attempt
                c.same('confirmed', 'poll-retire')
                revision = preserved(root, binding, before)
                c.same(True, 'rearm', revision=revision)
                c.same('cooldown', 'start', revision=revision)
                assert read_outer(binding)['total'] == 1
    with fixture() as (c, root, binding):
        c.same('no-child', 'start', revision=1, capture=True, fail_fork=True)
        with (root/'writer.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.same('protected', 'poll-retire', stop=True)
        c.same('confirmed', 'poll-retire', stop=True)
        state = read_outer(binding)
        assert state['total'] == 1 and not state['pending']
        assert read_core(root, SERVICE)['desired'] == 'STOPPED'
        c.reject('rearm', revision=state['revision'])
    with fixture() as (c, root, binding):
        c.same('no-child', 'start', revision=1, capture=True, fail_fork=True)
        # Even retired work cannot be attributed to a never-forked child.
        with store.Store(root, SERVICE) as w:
            result = transact(w, 'authorize', role='controller',
                              proof={k: True for k in ledger.PROOFS})
            transact(w, 'retired', role='controller',
                     ticket=result['grant']['ticket'], verified=True)
        c.reject('poll-retire')
        assert pending(root) and read_outer(binding)['total'] == 1
    print('PASS charged fork, pin, both writers, stop, cooldown and unexplained work')


def withheld_bootstrap():
    for fail in (0, 2):
        for movement in ('none', 'active', 'retired'):
            with fixture() as (c, root, binding):
                before = read_core(root, SERVICE)
                c.same('unrecorded' if fail else 'pinned', 'start', revision=1,
                       fail=fail, withhold=True)
                until(lambda: c.call('exit') is True)
                if movement == 'none':
                    c.same('confirmed', 'poll-retire')
                    preserved(root, binding, before)
                    continue
                with store.Store(root, SERVICE) as w:
                    result = transact(w, 'authorize', role='controller',
                                      proof={k: True for k in ledger.PROOFS})
                    if movement == 'retired':
                        transact(w, 'retired', role='controller',
                                 ticket=result['grant']['ticket'], verified=True)
                state = read_core(root, SERVICE)
                ticket = pending(root)['ticket']
                c.reject('poll-retire')
                assert pending(root)['ticket'] == ticket and read_core(root, SERVICE) == state
                c.reject('rearm', revision=read_outer(binding)['revision'])
    with fixture() as (c, root, binding):
        c.same('no-child', 'start', revision=1, capture=True, fail_fork=True)
        attempt = pending(root)
        c.same('protected', 'poll-retire', stop=True, fail=1)
        assert pending(root) == attempt and (root/store.PENDING).exists()
        c.reject('contend')
        # A second stop request must not be necessary to finish the first.
        c.same('confirmed', 'poll-retire')
        after = read_core(root, SERVICE)
        assert after['desired'] == 'STOPPED' and not (root/store.PENDING).exists()
        assert not pending(root) and read_outer(binding)['total'] == 1
        c.reject('rearm', revision=read_outer(binding)['revision'])
    print('PASS withheld bootstrap, unknown generation and retained stop after rename error')


if __name__ == '__main__':
    ownership()
    descendants()
    interruptions()
    replacements()
    history()
    process_errors()
    failed_dispatch()
    withheld_bootstrap()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))
