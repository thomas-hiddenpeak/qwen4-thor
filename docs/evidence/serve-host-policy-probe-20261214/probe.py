"""Run the installed host check and probe across real policy transitions."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import select
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT/'tools').exists():
    ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path('tools/serve_recovery/host_entry.py')


def child(directory):
    # Load only the protected host fixture and its private test package.
    entry = runpy.run_path(str(directory/'source'/SOURCE))
    entry['no_new_privileges']()
    checked = entry['check'](directory)
    print(json.dumps(checked), flush=True)
    assert sys.stdin.readline() == 'probe\n'
    try:
        result = entry['probe'](directory, checked)
    except BlockingIOError as error:
        result = dict(error=type(error).__name__, errno=error.errno)
    print(json.dumps(result), flush=True)


def run(fixture, change, lock=None):
    before = fixture.state_files()
    cmd = [sys.executable, '-I', '-B', str(Path(__file__).resolve()), str(fixture.host)]
    with subprocess.Popen(cmd, user=fixture.uid, group=fixture.gid, extra_groups=[],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        def receive():
            assert select.select([process.stdout], [], [], 10)[0]
            value = process.stdout.readline()
            if not value:
                raise RuntimeError(process.stderr.read()[:1500])
            return json.loads(value)
        try:
            checked = receive()
            assert checked['outer_enabled'] and checked['service_id'] == fixture.sid
            if change == 'disable':
                fixture.helper('outer-disabled')
            if lock is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            selected = fixture.state_files()
            process.stdin.write('probe\n')
            process.stdin.flush()
            output = receive()
            assert process.wait(timeout=4) == 0
        finally:
            if process.poll() is None:
                process.kill()
            if lock is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    assert selected == fixture.state_files()
    assert (selected == before) == (change != 'disable')
    return dict(initial=checked, result=output, pid=process.pid)


def main():
    assert os.geteuid() == 0
    sys.path.insert(0, str(ROOT))
    from tools.serve_recovery import test_host_install as tests, host_install
    fixture = tests.HostTests()
    result = dict(host=platform.machine(), source=hashlib.sha256((ROOT/SOURCE).read_bytes()).hexdigest(),
                  model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode())
    try:
        fixture.setUp()
        fixture.initialize_host()
        host_install.configure(fixture.host, enabled=True)
        fixture.helper('running')
        state = Path(fixture.fixture['state'])
        result['installed'] = hashlib.sha256((fixture.host/'source'/SOURCE).read_bytes()).hexdigest()
        with (state/'outer-recovery/writer.lock').open('r') as writer:
            result['writer'] = run(fixture, 'writer', writer)
        result['clear'] = run(fixture, 'clear')
        with (state/'outer-runtime.lock').open('r') as owner:
            result['occupied'] = run(fixture, 'occupied', owner)
        result['disable'] = run(fixture, 'disable')
        core = json.loads((state/'ledger.json').read_bytes())['state']
        outer = json.loads((state/'outer-recovery/policy.json').read_bytes())['state']['policy']
        result.update(core=core['desired'], active=core['active'], total=outer['total'],
                      enabled=outer['enabled'], runtime_created=(state/'outer-runs').exists())
    finally:
        assert fixture.doCleanups()
    result['clean'] = not fixture.parent.exists() and not fixture.path.exists() and \
                      all(not root.exists() for root in fixture.roots)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    if len(sys.argv) == 2:
        child(Path(sys.argv[1]))
    else:
        main()
