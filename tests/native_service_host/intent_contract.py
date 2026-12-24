"""An explicit managed stop must survive a failed or already exited root."""
import fcntl
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from custody_contract import (COUNTS, PROTECTED, SERVICE, drain, finish, fixture,
                              pending, preserved, read_core, read_outer, retire,
                              start, store, transact)
from outer_contract import (SECOND, START, ledger, outer_store, request, uid)


def check_locks(root):
    for path in ('guardian.lock', 'deployment.lock'):
        with (root/path).open('rb') as fd:
            try:
                fcntl.flock(fd, fcntl.LOCK_NB | fcntl.LOCK_EX)
            except BlockingIOError:
                continue
            raise AssertionError(path)


def recovered(c, root, binding):
    info = start(c)
    attempt = pending(root)
    before = read_core(root, SERVICE)
    c.reject('rearm', revision=3)
    c.same(True, 'ping')
    finish(c)
    drain(c)
    c.reject('rearm', revision=3)
    retire(c)
    revision = preserved(root, binding, before)
    assert before['desired'] == 'RUNNING'
    c.reject('rearm', revision=revision-1)
    check_locks(root)
    c.same(True, 'rearm', revision=revision)
    c.reject('rearm', revision=revision)
    c.reject('retire')
    c.reject('start', revision=revision-1)
    c.same('cooldown', 'start', revision=revision)
    assert read_outer(binding)['total'] == 1
    return info['pid'], revision, attempt


def restart():
    with fixture() as (c, root, binding):
        pid, revision, earlier = recovered(c, root, binding)
        old = read_outer(binding)['starts'][0]
        check_locks(root)
        time.sleep(30)
        check_locks(root)
        active = c.call('start', revision=revision, mode='normal')
        assert active.get('recorded') and active['pid'] != pid, active
        COUNTS['starts'] += 1
        current = read_outer(binding)
        attempt = current['pending']
        assert current['total'] == 2 and current['starts'][0] == old
        gap = current['starts'][1]['at'] - old['at']
        assert gap >= 30_000_000_000
        assert attempt['ticket'] != earlier['ticket']
        for key in ('supervisor', 'instance_token'):
            assert attempt['custody'][key] == earlier['custody'][key]
        assert attempt['custody']['tree_scope'] != earlier['custody']['tree_scope']
        before = read_core(root, SERVICE)
        assert set(before['generations'].values()) == {2}
        c.same(True, 'ping')
        finish(c, 'stop')
        drain(c)
        retire(c)
        c.same(True, 'stop')
        after = read_core(root, SERVICE)
        assert after['desired'] == 'STOPPED' and not any(after['active'].values())
        for field in (*PROTECTED[1:], 'attempts'):
            assert after[field] == before[field]
        assert read_outer(binding)['total'] == 2 and not pending(root)
        c.reject('rearm', revision=read_outer(binding)['revision'])
        print('PASS same instance, new tree and ticket, two spent attempts, cooldown_ns', gap)


def verify_stop(root, before, retirements=0):
    after = read_core(root, SERVICE)
    assert after['desired'] == 'STOPPED'
    for key in (*PROTECTED[1:], 'attempts'):
        assert after[key] == before[key]
    assert after['revision'] == (before['revision'] + retirements +
                                 int(before['desired'] != 'STOPPED'))
    return after


def waiting():
    for running in (True, False):
        with fixture(running) as (c, root, binding):
            before = read_core(root, SERVICE)
            c.same(True, 'acquire')
            with (root/store.LOCK).open('rb') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                c.reject('stop')
                c.same('operator_intent', 'start', revision=1)
                check_locks(root)
            c.same(True, 'stop')
            c.same(True, 'stop')
            verify_stop(root, before)
            assert read_outer(binding)['total'] == 0
            c.same(True, 'release')
            c.same('operator_intent', 'start', revision=1)
    with fixture() as (c, root, binding):
        before = read_core(root, SERVICE)
        c.reject('start', revision=1, fail=1)
        c.same(True, 'stop')
        c.same('operator_intent', 'start', revision=1)
        retire(c, 0, dispatched=False)
        verify_stop(root, before)
        assert read_outer(binding)['total'] == 1 and not pending(root)
    with fixture() as (c, root, binding):
        _, revision, _ = recovered(c, root, binding)
        before = read_core(root, SERVICE)
        c.same(True, 'stop')
        c.same('operator_intent', 'start', revision=revision)
        verify_stop(root, before)
        assert read_outer(binding)['total'] == 1
    print('PASS stop before dispatch, busy core, lost charge and stop during cooldown')


def raced():
    with fixture() as (c, root, binding):
        start(c)
        before = read_core(root, SERVICE)
        finish(c, 'stop')
        drain(c)
        with (root/store.LOCK).open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.reject('retire')
            c.reject('stop')
            c.reject('rearm', revision=3)
            c.same('operator_intent', 'start', revision=3)
            check_locks(root)
            assert pending(root)
        c.reject('retire', fail=1)
        assert (root/store.PENDING).exists() and pending(root)
        assert json.loads((root/store.STATE).read_bytes())['state'] == before
        c.same(True, 'stop')
        middle = verify_stop(root, before)
        assert middle['active'] == before['active'] and pending(root)
        retire(c)
        c.same(True, 'stop')
        verify_stop(root, before, 3)
        assert read_outer(binding)['total'] == 1 and not pending(root)
    with fixture() as (c, root, binding):
        start(c, 'protected')
        before = read_core(root, SERVICE)
        assert before['desired'] == 'STOPPED' and before['quarantine']
        finish(c)
        c.same(True, 'stop')
        drain(c)
        retire(c)
        verify_stop(root, before, 3)
        c.reject('rearm', revision=read_outer(binding)['revision'])
    with fixture() as (c, root, binding):
        start(c, fail=2)
        before = read_core(root, SERVICE)
        c.same(True, 'ping')
        finish(c)
        drain(c)
        with (root/'outer-recovery/writer.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.same(True, 'stop')
            c.reject('retire')
            assert verify_stop(root, before)['active'] == before['active']
        retire(c)
        verify_stop(root, before, 3)
    print('PASS unconfirmed stop, interrupted core rename, quarantine, busy outer journal')


def disabled(retry, busy=False):
    with fixture() as (c, root, binding):
        revision = 1
        op = 'start'
        if retry:
            start(c)
            finish(c)
            drain(c)
            retire(c)
            revision = read_outer(binding)['revision']
            op = 'rearm'
        policy = root/'outer-recovery/policy.json'
        previous = policy.read_bytes()
        outer_store.commit_once(binding, 'configure', dict(enabled=False))
        with (root/store.LOCK).open('rb') as lock:
            if busy:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.reject(op, revision=revision)
        policy.write_bytes(previous)
        c.reject(op, 'outer attempt or core history changed', revision=revision,
                 mode='normal')
        assert policy.read_bytes() == previous


def contention():
    with fixture() as (c, root, binding):
        with (root/store.LOCK).open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            c.reject('start', revision=1)
        assert read_outer(binding)['total'] == 0
        start(c)
        finish(c, 'stop')
        drain(c)
        retire(c)


def exhausted():
    with fixture() as (c, root, binding):
        core = read_core(root, SERVICE)
        for i in range(3):
            stamp = ledger.Stamp(START.boot_id, START.monotonic_ns+i*30*SECOND)
            ticket = uid(i+1)
            row = outer_store.commit_once(binding, 'request',
                                          dict(request(ticket), core=core),
                                          clock=lambda: stamp)
            assert row['state']['pending']
            outer_store.commit_once(binding, 'retired', dict(ticket=ticket, verified=True),
                                    clock=lambda: stamp)
        policy = root/'outer-recovery/policy.json'
        previous = policy.read_bytes()
        revision = read_outer(binding)['revision']
        c.same('start_limit', 'start', revision=revision)
        assert read_outer(binding)['protected']
        policy.write_bytes(previous)
        c.reject('start', 'outer attempt or core history changed', revision=revision)
        assert policy.read_bytes() == previous


def unreadable():
    with fixture() as (c, root, binding):
        c.same(True, 'acquire')
        before = read_core(root, SERVICE)
        c.same(0, 'hide', self_stat=True)
        c.reject('stop')
        assert c.call('hide') > 0
        assert read_core(root, SERVICE) == before
        c.same('operator_intent', 'start', revision=1, mode='normal')
        c.same(True, 'stop')
        verify_stop(root, before)
        assert read_outer(binding)['total'] == 0


def mixed_history(op):
    with fixture() as (c, root, binding):
        core = root/store.STATE
        policy = root/'outer-recovery/policy.json'
        initial_core, initial_policy = core.read_bytes(), policy.read_bytes()
        start(c)
        finish(c)
        drain(c)
        retire(c)
        revision = read_outer(binding)['revision']
        running, enabled = core.read_bytes(), policy.read_bytes()
        if op == 'rearm':
            with store.Store(root, SERVICE) as writer:
                transact(writer, 'desired', state='STOPPED')
            policy.write_bytes(initial_policy)
        else:
            outer_store.commit_once(binding, 'configure', dict(enabled=False))
            core.write_bytes(initial_core)
        c.reject(op, revision=revision)
        core.write_bytes(running)
        policy.write_bytes(enabled)
        c.reject(op, 'outer attempt or core history changed', revision=revision)
        assert (core.read_bytes(), policy.read_bytes()) == (running, enabled)


def rewind():
    with fixture() as (c, root, binding):
        core = root/store.STATE
        outer = root/'outer-recovery/policy.json'
        early_core, early_outer = core.read_bytes(), outer.read_bytes()
        _, revision, _ = recovered(c, root, binding)
        after_core, after_outer = core.read_bytes(), outer.read_bytes()
        core.write_bytes(early_core)
        c.reject('start', revision=revision)
        outer.write_bytes(early_outer)
        c.reject('start', revision=1)
        core.write_bytes(after_core)
        c.reject('start', revision=1)
        outer.write_bytes(after_outer)
        c.same('cooldown', 'start', revision=revision)
        assert read_outer(binding)['total'] == 1
        c.same(True, 'stop')
    print('PASS rewinding either or both valid journals cannot refund cooldown')


if __name__ == '__main__':
    if len(sys.argv) == 3:
        restart()
    elif sys.argv.pop() != '--stop-only':
        raise SystemExit('expected binary, temporary directory and optional --stop-only')
    disabled(False)
    disabled(True)
    disabled(False, busy=True)
    disabled(True, busy=True)
    contention()
    print('PASS disable retained during core contention, unchanged policy can retry')
    exhausted()
    unreadable()
    print('PASS disabled and protected rollback refused, stop retained on unreadable self')
    mixed_history('rearm')
    mixed_history('retire')
    print('PASS newer stop or disable retained across mixed journal revisions')
    rewind()
    waiting()
    raced()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))
