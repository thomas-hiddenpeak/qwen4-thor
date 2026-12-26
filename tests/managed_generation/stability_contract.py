"""Bounded wall-clock stability integration with three isolated CPU peers."""
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_contract import (ROOT, active, control, exchange, launch, role,
                              state, until)


def children(proc):
    found = []
    for entry in Path('/proc').glob('[0-9]*/stat'):
        try:
            parent = int(entry.read_text().rsplit(')', 1)[1].split()[1])
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if parent == proc.pid:
            found.append(int(entry.parent.name))
    return found


def writer(c, proc):
    # Pin the one journal child of this fixture before sending any signal.
    selected = []
    for pid in children(proc):
        path = Path(f'/proc/{pid}')
        args = (path/'cmdline').read_bytes().split(b'\0')
        if args[1] == b'--managed-journal' and args[-2] == c.id.encode():
            selected.append(pid)
    pid, = selected
    fd = os.pidfd_open(pid)
    try:
        assert pid in children(proc) and Path(f'/proc/{pid}/exe').resolve() == c.binary
        return fd
    except BaseException:
        os.close(fd)
        raise


def cleanup_root(proc):
    # A failed journal deliberately keeps the instance lock until reconciled.
    # Dispose of only this private CPU fixture after all children are gone.
    if proc.poll() is None:
        proc.terminate()
        until(lambda: proc.poll() is not None or not children(proc), seconds=24)
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def row(t):
    assert t.proc.poll() is None
    r = control.request(t.c.id, 'status', timeout=2)
    assert r['guardian_pid'] == t.proc.pid
    assert r['model_pid'] == t.owner['pid']
    assert (r['controller_pid'], r['gateway_pid'], role.ingress_pid(t.c)) == t.roles
    assert r['business_ready'] and r['model_admission_open']
    return r


def start(guardian, ingress, peer, directory, mode, stack):
    work = directory/mode
    work.mkdir(mode=0o700)
    c = role.Case(guardian, ingress, work, stack, synthetic_root=False)
    (c.run/'stable-window').touch()
    (c.run/'progress-mode').write_text('available')
    proc = launch(c, peer, None, None, 'normal', stack)
    stack.callback(cleanup_root, proc)
    owner, roles, _ = active(c, proc, peer, 1, False)
    fd = writer(c, proc)
    stack.callback(os.close, fd)
    before = state(c)
    clock = before['clock']
    ready = (clock['monotonic_ns'] - clock['logical_ns'] +
             before['active']['model']['ready_at'])/1e9
    assert 0 <= time.monotonic() - ready < 15
    t = SimpleNamespace(c=c, proc=proc, owner=owner, roles=roles, fd=fd,
                        ready=ready, before=before, mode=mode,
                        marker=c.run/'stability-replied')
    until(lambda: row(t)['state'] == 'READY')
    time.sleep(.5)
    t.first = exchange(t, role.ALPHA, 200, chat=True)
    (c.run/'progress-mode').write_text('successful')
    print('ready', mode, proc.pid, flush=True)
    return t


def exercise(guardian, ingress, peer, work):
    with contextlib.ExitStack() as stack:
        peers = [start(guardian, ingress, peer, work, mode, stack)
                 for mode in ('success', 'unavailable', 'timeout')]
        until(lambda: time.monotonic() >= peers[0].ready + 590,
              seconds=605, interval=.5)
        for t in peers:
            assert not t.marker.exists() and row(t)['state'] == 'READY'
            assert state(t.c) == t.before
        _, unavailable, timeout = peers
        signal.pidfd_send_signal(unavailable.fd, signal.SIGKILL)
        signal.pidfd_send_signal(timeout.fd, signal.SIGSTOP)
        until(lambda: row(unavailable)['recovery_frozen'], seconds=3)
        assert not row(timeout)['recovery_frozen']
        assert time.monotonic() < unavailable.ready + 600
        print('injected journal exit and writer stall', flush=True)
        result = {}
        for t in peers:
            until(t.marker.exists, seconds=27, interval=.04)
            elapsed = int(time.monotonic() - t.ready)
            frozen = t.mode != 'success'
            assert elapsed >= (605 if t.mode == 'timeout' else 600)
            if t is timeout:
                signal.pidfd_send_signal(t.fd, signal.SIGKILL)
            r = row(t)
            assert r['recovery_frozen'] is frozen
            assert r['state'] == ('READY_DEGRADED' if frozen else 'READY')
            chat = exchange(t, role.BETA, 200, chat=True)
            assert chat == t.first
            after = state(t.c)
            (t.c.path/'after.json').write_text(json.dumps(after))
            if frozen:
                assert after == t.before
            else:
                assert after['revision'] == t.before['revision'] + 1
                assert after['last']['reply']['result'] == dict(incident_closed=True,
                                                       budgets_preserved=True)
            assert after['attempts'] == t.before['attempts']
            print(t.mode, elapsed, r['state'], flush=True)
            result[t.mode] = dict(elapsed_s=elapsed, state=r['state'], frozen=frozen,
                                  same_roles=True, budgets_preserved=True,
                                  writes=after['revision'] - t.before['revision'],
                                  chats=[t.first, chat])
        time.sleep(1)
        for t in peers:
            assert row(t)['recovery_frozen'] is result[t.mode]['frozen']
            assert state(t.c) == json.loads((t.c.path/'after.json').read_bytes())
            if t.mode == 'success':
                control.request(t.c.id, 'stop', timeout=16)
                assert t.proc.wait(timeout=24) == 0 and state(t.c)['desired'] == 'STOPPED'
            else:
                cleanup_root(t.proc)
                assert state(t.c)['desired'] == 'RUNNING'
            assert (t.c.run/'sealed-1').exists()
            result[t.mode]['usage_sealed'] = True
        return result


if __name__ == '__main__':
    guardian, ingress, peer, work = (Path(x).resolve() for x in sys.argv[1:])
    assert peer.name == 'peer' and b'fixture allowance' in peer.read_bytes()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    result = exercise(guardian, ingress, peer, work)
    (work/'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS stable receipt, unavailable writer and pending timeout')
