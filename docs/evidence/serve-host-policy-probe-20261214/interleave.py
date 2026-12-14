"""Pause a CPU-only installed ensure after bootstrap, before resource entry."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import uuid

ROOT = next(root for root in Path(__file__).resolve().parents if (root/'tools/serve_recovery').is_dir())
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import host_install as host, test_host_install as tests

SOURCE = Path('tools/serve_recovery/host_entry.py')


def change(state, sid, action):
    if action == 'rearm':
        from tools.serve_recovery import outer_store, access_store
        for enabled in (False, True):
            outer_store.commit_once(access_store.binding(state, sid), 'configure', dict(enabled=enabled))
        return
    assert action == 'stop'
    from tools.serve_recovery import store
    with store.Store(state, sid) as core:
        core.transact(dict(id=str(uuid.uuid4()), expected_revision=core.state['revision'],
                           operation='desired', args=dict(state='STOPPED')))


def run(fixture, listener, action):
    state = Path(fixture.fixture['state'])
    command = [sys.executable, '-I', '-B', fixture.host/'source'/SOURCE, '--ensure',
               '--directory', fixture.host]
    start = fixture.state_files()
    process = subprocess.Popen(command, env=host.environment(),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    fixture.processes.append(process)
    lock = None
    try:
        peer, _ = listener.accept()
        with peer:
            peer.settimeout(6)
            checkpoint = json.loads(peer.recv(4096))
            assert checkpoint['bootstrap'] == dict(selected=False, model_actions=False)
            assert checkpoint['pid'] == process.pid and checkpoint['invocation'] is None
            if action == 'occupied':
                lock = (state/'outer-runtime.lock').open('r')
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif action in ('stop', 'rearm'):
                subprocess.run([sys.executable, '-IB', __file__, state, fixture.sid, action], check=True,
                               env=host.environment(), user=fixture.uid, group=fixture.gid,
                               extra_groups=[], timeout=6)
            elif action == 'disable':
                fixture.helper('outer-disabled')
            selected = fixture.state_files()
            peer.sendall(b'continue')
            out, err = process.communicate(timeout=12)
            assert process.returncode == 0, err.decode()
            result = json.loads(out)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=4)
        if lock is not None:
            lock.close()
    assert start == selected or action in ('stop', 'disable', 'rearm')
    assert selected == fixture.state_files()
    core = json.loads(selected['ledger.json'])['state']
    policy = json.loads(selected['outer-recovery/policy.json'])['state']['policy']
    return dict(checkpoint=checkpoint, result=result, desired=core['desired'], active=core['active'],
                outer=policy['enabled'], total=policy['total'], preserved=True, revision=policy['revision'])


def main(rearm_only):
    assert os.geteuid() == 0
    fixture = tests.HostTests()
    fixture.prepare_mode = 'prepare-trigger-admission'
    result = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                  source=hashlib.sha256((ROOT/SOURCE).read_bytes()).hexdigest())
    try:
        fixture.setUp()
        fixture.initialize_host()
        host.configure(fixture.host, enabled=True)
        fixture.helper('running')
        path = fixture.host/'admin'/'admission-test.sock'
        fixture.addCleanup(path.unlink, missing_ok=True)
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
            listener.settimeout(12)
            listener.bind(str(path))
            listener.listen()
            for action in (('rearm',) if rearm_only else ('clear', 'occupied', 'rearm', 'stop', 'disable')):
                if action == 'disable':
                    fixture.helper('running')
                result[action] = run(fixture, listener, action)
        result['runtime_created'] = (Path(fixture.fixture['state'])/'outer-runs').exists()
    finally:
        assert fixture.doCleanups()
    result['clean'] = not fixture.parent.exists() and not fixture.path.exists() and \
                      all(not root.exists() for root in fixture.roots)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    if len(sys.argv) == 4:
        change(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
    else:
        main(sys.argv[1:] == ['--rearm-only'])
