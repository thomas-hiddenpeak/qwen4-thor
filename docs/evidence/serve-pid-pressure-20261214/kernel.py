"""Sample one disposable CPU-only service domain across a local limit event."""
import json
import os
from pathlib import Path
import platform
import errno
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import resource_kernel as kernel, resource_launch as launch
from tools.serve_recovery import resource_memory
from tools.serve_recovery.test_resource_install import InstallationTests

SCRIPT = str(Path(__file__).resolve())
MIB = 1024 ** 2


def entry(mode, directory, action):
    cmd = [sys.executable, '-I', '-B', SCRIPT]
    if mode == 'entry':
        launch.enter(directory, cmd + ['outer', directory, action])
    selected = launch.install.read_public(directory)
    if mode == 'outer':
        cap = launch.inherited(selected['service_id'])
        argv = cap.dispatch(cmd + ['child', directory, action], sys.executable,
                            ROOT / 'tools/serve_recovery/resource_launch.py')
        os.set_inheritable(cap.fd, True)
        os.execve(argv[0], argv, dict(os.environ))
    assert mode == 'child' and os.geteuid() == selected['runtime_uid'] != 0
    leaf = Path(selected['record']['root']) / 'service'
    sample = resource_memory.sample(dict(directory=directory, publication=selected))
    assert sample['max_bytes'] == sample['high_bytes'] == 64 * MIB
    assert not selected['device_authorized'] and not selected['model_actions']
    assert (leaf / 'cgroup.procs').read_text().split() == [str(os.getpid())]
    assert int((leaf / 'memory.max').read_text()) == 64 * MIB
    assert int((leaf / 'memory.swap.max').read_text()) == 0
    assert action == 'observe' and int((leaf / 'pids.max').read_text()) == 16
    assert sample['memcg']['pids.current'] == 1
    binding = dict(directory=directory, publication=selected)
    samples = [sample]
    denied = False
    # Hold 15 child slots only inside this dedicated 16-task leaf. A closed
    # pipe releases all of them even if the observation process exits early.
    wait, release = os.pipe()
    children = []
    try:
        for _ in range(15):
            pid = os.fork()
            if pid == 0:
                os.close(release)
                os.read(wait, 1)
                os._exit(0)
            children.append(pid)
        assert int((leaf / 'pids.current').read_text()) == 16
        assert set(map(int, (leaf / 'cgroup.procs').read_text().split())) == {os.getpid(), *children}
        samples.append(resource_memory.sample(binding))
        try:
            extra = os.fork()
        except OSError as error:
            assert error.errno == errno.EAGAIN
            denied = True
        else:
            if extra == 0:
                os._exit(0)
            children.append(extra)
            raise AssertionError('service pids.max did not reject an extra child')
        samples.append(resource_memory.sample(binding))
    finally:
        os.close(release)
        os.close(wait)
        for pid in children:
            assert os.waitpid(pid, 0) == (pid, 0)
    assert denied
    deadline = time.monotonic() + 2
    while int((leaf / 'pids.current').read_text()) != 1:
        assert time.monotonic() < deadline
        time.sleep(.01)
    samples.append(resource_memory.sample(binding))
    assert [s['pids_events']['max'] for s in samples] == [0, 0, 1, 1]
    assert [s['memcg']['pids.current'] for s in samples] == [1, 16, 16, 1]
    assert all(not any(s['memory_events'].values()) for s in samples)
    print(json.dumps(dict(pid=os.getpid(), uid=os.getuid(), samples=samples,
                          reaped=len(children), refused=errno.EAGAIN)), flush=True)


def run():
    fixture = InstallationTests()
    fixture.setUp()
    try:
        fixture.selected = kernel.policy(64, 64, 16)
        fixture.initialize()
        pub = launch.install.read_public(fixture.directory)
        root = Path(pub['record']['root'])
        assert root in fixture.roots and len(fixture.roots) == 1
        leaf = root / 'service'
        assert not (leaf / 'cgroup.procs').read_text().strip()
        child = subprocess.Popen([sys.executable, '-I', '-B', SCRIPT, 'entry', str(fixture.directory), 'observe'],
                                 env={}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        fixture.processes.append(child)
        output, error = child.communicate(timeout=12)
        assert not child.returncode and not error, (child.returncode, error[:1000])
        assert not (leaf / 'cgroup.procs').read_text().strip()
        report = json.loads(output)
        assert report['uid'] == fixture.uid
        report.update(arch=platform.machine(), model=Path('/proc/device-tree/model').read_text().strip(chr(0)),
                      model_starts=0, gpu_actions=0, limit=pub['record']['policy']['service']['pids_max'])
    finally:
        assert fixture.doCleanups()
    assert not root.exists() and not fixture.parent.exists()
    report['removed'] = True
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    if len(sys.argv) == 1:
        run()
    else:
        entry(*sys.argv[1:])
