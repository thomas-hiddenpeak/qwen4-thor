"""Compare the live C++ monitor with the installed policy on synthetic data."""
import contextlib
import fcntl
import json
from pathlib import Path
import signal
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_runtime_contract import (BASE, BINDINGS, SECOND, TOTAL, fixture,
                                      ledger, policy)
from tools.serve_recovery.test_resource_memory import PressureTests, observed

if not __debug__:
    raise SystemExit('Enable assertions')

CONFIG = dict(policy.DEFAULTS, pressure_seconds=2, recovery_seconds=30)
BINDING = dict(BINDINGS, policy_sha256=ledger.digest(CONFIG))
INITIAL = policy.historical(dict(BASE, configuration=CONFIG))
CAPACITY = INITIAL['profiles']
HIGH = 10**9
COUNT = 0


@contextlib.contextmanager
def start(binary, selected='light'):
    with fixture(binary, initial=INITIAL, profiles=BINDING) as c:
        c.ready()
        if selected == 'light':
            c.switch()
            c.ready()
            assert c.tick('confirm', generation=2, capacity=CAPACITY['light'])['result']
            assert c.ready()['selected'] == 'light'
        c.ns += 301*SECOND
        yield c


class Compare:
    def __init__(self, controller, selected='light', host_only=False):
        self.c = controller
        self.base = controller.ns // SECOND
        self.legacy, self.actor, self.runtime = PressureTests().coordinator(selected)
        self.selected = selected
        self.generation = 2 if selected == 'light' else 1
        self.host_only = host_only
        if host_only:
            self.actor.resource_memory = None
        self.previous = None

    def poll(self, t, *, host=True, group=True, ready=True, free=120 << 30,
             current=1, tasks=1, events=None, denied=0, change=None,
             capacity=None, compare=True):
        global COUNT
        now = self.base + t
        self.c.ns = now * SECOND
        row = observed(now, current=current, high=HIGH)
        row['memcg']['pids.current'] = tasks
        row['memory_events'].update(events or {})
        row['pids_events']['max'] = denied
        if change:
            change(row)
        ram = dict(total=TOTAL, available=free, ns=self.c.ns)
        if host is False:
            ram = self.previous[0]
        elif host is None:
            ram = None
        if group is False:
            row = self.previous[1]
        elif group is None or self.host_only:
            row = None
        self.previous = ram, row
        actual = self.c.tick('observe', host_only=self.host_only, group=row,
                             host=ram, generation=self.generation,
                             capacity=capacity or CAPACITY[self.selected],
                             ready=ready)['result']
        if not compare:
            return actual
        actor = self.actor
        actor.grant['generation'] = self.generation
        actor.phase = 'READY' if ready else 'WAIT_DEPENDENCY'
        actor.watchdog.snapshot.return_value = None if not ram else dict(
            state='OPEN', total_bytes=TOTAL, available_bytes=ram['available'],
            sampled_monotonic=ram['ns']//SECOND)
        if not self.host_only:
            actor.resource_memory.snapshot.return_value = row
        self.runtime.nanos.return_value = self.c.ns
        self.runtime.prepare.reset_mock()
        self.runtime.confirm.reset_mock()
        self.legacy.launch = self.selected
        drain = self.legacy.switch_ready(actor)
        expected = ('drain' if drain else 'prepare' if self.runtime.prepare.called else
                    'confirm' if self.runtime.confirm.called else 'hold')
        assert actual == expected, (t, actual, expected)
        COUNT += 1
        return actual

    def receipt(self):
        state = self.c.ready()
        assert state == self.c.old()
        self.runtime.state['pending'] = state['pending']
        return state['pending']

    def prepare(self):
        end = 30 if self.host_only else 31
        for t in range(end):
            assert self.poll(t) == 'hold'
        assert self.poll(end) == 'prepare'
        assert self.receipt()['target'] == 'primary'


def pressure(binary):
    for kind in ('host', 'full', 'reclaim'):
        with start(binary, 'primary') as c:
            check = Compare(c, 'primary')
            end = 3 if kind == 'reclaim' else 2
            for t in range(end+1):
                args = dict(host=None, current=HIGH)
                if kind == 'host':
                    args = dict(group=None, free=1 << 30)
                if kind == 'reclaim':
                    args = dict(events={'high': 7+t})
                assert check.poll(t, **args) == ('prepare' if t == end else 'hold')
            pending = check.receipt()
            assert pending['target'] == 'light' and pending['source_generation'] == 1
            assert check.poll(end+1) == 'drain'
            check.selected = 'light'
            check.generation = 2
            assert check.poll(end+2, ready=False, compare=False) == 'hold'
            assert check.poll(end+3) == 'confirm'
            assert check.receipt() is None
            assert c.old()['selected'] == 'light'
    print('PASS primary pressure from host, usage or reclaim and qualified confirmation')


def promotion(binary):
    for cached in ('host', 'group', 'host_only'):
        with start(binary) as c:
            check = Compare(c, host_only=cached == 'host_only')
            check.prepare()
            assert check.poll(32) == 'hold'
            target = 'host' if check.host_only else cached
            assert check.poll(33, **{target: False}) == 'hold'
            assert check.poll(34) == 'drain'
            check.generation = 3
            check.selected = 'primary'
            assert check.poll(35) == 'confirm'
            assert check.receipt() is None
            assert c.old()['selected'] == 'primary'
    print('PASS promotion requires both post-receipt samples, plus host-only path')


def interrupt(binary):
    conditions = (['high', 'max', 'oom', 'oom_kill', 'oom_group_kill', 'pids']
                  + ['missing', 'tasks', 'unready', 'host', 'margin'])
    for event in conditions:
        with start(binary) as c:
            check = Compare(c)
            check.prepare()
            assert check.poll(32) == 'hold'
            before = c.old()
            special = dict(missing={'group': None}, tasks={'tasks': 16},
                           unready={'ready': False}, host={'host': None},
                           margin={'current': HIGH-1})
            args = special.get(event, dict(denied=1) if event == 'pids'
                               else dict(events={event: 2}))
            assert check.poll(33, **args) == 'hold'
            due = 65 if event in ('missing', 'tasks', 'unready') else 64
            for t in range(34, due+1):
                actual = check.poll(t, **({} if event in special else args))
                assert actual == ('drain' if t == due else 'hold')
            assert c.old() == before and len(before['history']) == 2
    print('PASS eleven resource interruptions reset recovery without a second charge')


def invalid(binary):
    for change in [lambda row: row.update(binding_sha256='b'*64),
                   lambda row: row.update(high_bytes=HIGH+1),
                   lambda row: row.update(max_bytes=2*HIGH+1),
                   lambda row: row.update(physical_ram_limit=True),
                   lambda row: row['physical'].update(total_bytes=0),
                   lambda row: row['pids_events'].clear(),
                   lambda row: row.update(sampled_monotonic_ns=0),
                   lambda row: row.update(sampled_monotonic_ns=10**15),
                   lambda row: row['memory_events'].update(max=False),
                   lambda row: row['memcg'].update({'pids.current': 0})]:
        with start(binary) as c:
            check = Compare(c)
            check.prepare()
            old = c.old()
            assert check.poll(32) == 'hold'
            assert check.poll(33, change=change, compare=False) == 'hold'
            for t in range(34, 66):
                result = check.poll(t, compare=False)
                assert result == ('drain' if t == 65 else 'hold')
            assert old == c.old()
    print('PASS ten wrong-domain, stale and malformed observations fail closed')


def generation(binary):
    with start(binary) as c:
        check = Compare(c)
        check.prepare()
        assert check.poll(32) == 'hold'
        # A replacement light process must earn its own retention period.
        check.generation = 3
        check.legacy.started(3)
        for t in range(33, 334):
            actual = check.poll(t)
            assert actual == ('drain' if t == 333 else 'hold')
        before = c.old()
        for name, generation_id in [('primary', 3), ('primary', 2), ('light', 1)]:
            check.generation = generation_id
            assert check.poll(334, capacity=CAPACITY[name], compare=False) == 'hold'
        assert check.poll(335, capacity='0'*64, compare=False) == 'hold'
        assert before == c.old()
        check.generation = 4
        check.selected = 'primary'
        assert check.poll(336, ready=False, compare=False) == 'hold'
        assert check.poll(337) == 'confirm'
        assert check.receipt() is None
        assert c.old()['completed_generation'] == 4
    print('PASS replacement light generation earns its own residency and cooldown')


def wait_prepare(c, check):
    for t in range(31):
        assert check.poll(t, compare=False) == 'hold'
    assert check.poll(31, compare=False) == 'prepare'


def outage(binary):
    for blocked in (False, True):
        with start(binary) as c:
            check = Compare(c)
            wait_prepare(c, check)
            child, = c.children()
            if blocked:
                with (c.policy.parent / 'writer.lock').open('rb') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    assert check.poll(32, compare=False) == 'hold'
                    c.until(lambda r: r['reason'] == 'profile_state_unavailable')
            else:
                assert check.poll(32, compare=False) == 'hold'
                end = time.monotonic()+2
                while not json.loads(c.policy.read_bytes())['state']['policy']['pending']:
                    assert time.monotonic() < end
                    time.sleep(.005)
                c.signal(child, signal.SIGKILL)
                c.until(lambda _: not c.children(), freeze=True)
            c.ns += SECOND
            pending = check.receipt()
            assert pending['target'] == 'primary' and len(c.old()['history']) == 2
            assert (c.children() == [child]) == blocked
            for t in range(33, 65):
                actual = check.poll(t, compare=False)
                assert actual == ('drain' if t == 64 else 'hold')
            assert c.old()['pending'] == pending
    print('PASS same-process lock failure and a lost receipt erase both clocks')


def in_flight(binary):
    with start(binary) as c:
        check = Compare(c)
        wait_prepare(c, check)
        child, = c.children()
        c.signal(child, signal.SIGSTOP)
        end = time.monotonic()+2
        while Path(f'/proc/{child}/stat').read_text().split(') ')[1][0] != 'T':
            assert time.monotonic() < end
            time.sleep(.005)
        assert check.poll(32, denied=1, compare=False) == 'hold'
        assert check.poll(33, denied=1, compare=False) == 'hold'
        c.signal(child, signal.SIGCONT)
        check.receipt()
        for t in range(34, 64):
            actual = check.poll(t, denied=1, compare=False)
            assert actual == ('drain' if t == 63 else 'hold')
        assert len(c.old()['history']) == 2
    print('PASS new task denial during in-flight preparation restarts recovery')


def no_pressure(binary):
    with start(binary, 'primary') as c:
        check = Compare(c, 'primary')
        before = c.old()
        for t in range(50):
            assert check.poll(t, events={'max': t, 'oom': t, 'oom_kill': t},
                              denied=t) == 'hold'
        assert check.poll(50, current=HIGH) == 'hold'
        for t in range(51, 56):
            assert check.poll(t, group=False, host=None) == 'hold'
        for t in range(56, 90):
            assert check.poll(t, ready=False, current=HIGH, free=1) == 'hold'
        assert c.old() == before
    print('PASS failed allocations alone, stale samples and unknown health keep serving')


def receipt_order(binary):
    with start(binary) as c:
        check = Compare(c)
        wait_prepare(c, check)
        c.ns += SECOND

        def sample(ns):
            row = observed(0, current=1, high=HIGH, sampled_monotonic_ns=ns)
            return dict(generation=2, ready=True, capacity=CAPACITY['light'],
                        group=row, host=dict(total=TOTAL, available=120 << 30, ns=ns))

        # Consume the receipt inside the monitoring tick. Both new readings
        # could have finished between the clock read and the actual recv.
        result = c.until(lambda r: r['state'] is not None, 'observe', **sample(c.ns))
        assert result['result'] == 'hold' and result['state']['pending']
        c.ns += 2
        assert c.tick('observe', **sample(c.ns-1))['result'] == 'hold'
        c.ns += 1
        assert c.tick('observe', **sample(c.ns))['result'] == 'drain'
    print('PASS both samples during receipt acquisition must be replaced')


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    for case in (pressure, promotion, interrupt, invalid, generation,
                 outage, in_flight, no_pressure, receipt_order):
        case(binary)
    print('PASS matched decisions', COUNT)


if __name__ == '__main__':
    main()
