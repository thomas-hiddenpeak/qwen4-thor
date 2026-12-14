"""Sample one disposable CPU-only service domain with zero task denials."""
import json
import os
from pathlib import Path
import platform
import threading
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import resource_kernel as kernel, resource_launch as launch
from tools.serve_recovery import resource_memory
from tools.serve_recovery.test_resource_install import InstallationFixture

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
    leave = threading.Event()
    last = threading.Event()
    threads = []

    def wait_for(count):
        deadline = time.monotonic() + 2
        while int((leaf / 'pids.current').read_text()) != count:
            assert time.monotonic() < deadline
            time.sleep(.01)
        samples.append(resource_memory.sample(binding))
        assert samples[-1]['memcg']['pids.current'] == count

    try:
        for i in range(15):
            if i == 14:
                wait_for(15)
            thread = threading.Thread(target=(last if i == 14 else leave).wait)
            thread.start()
            threads.append(thread)
        wait_for(16)
        last.set()
        threads[-1].join(timeout=2)
        assert not threads[-1].is_alive()
        wait_for(15)
    finally:
        last.set()
        leave.set()
        for thread in threads:
            thread.join(timeout=2)
            assert not thread.is_alive()
    wait_for(1)
    assert all(s['pids_events']['max'] == 0 for s in samples)
    assert all(not any(s['memory_events'].values()) for s in samples)
    print(json.dumps(dict(pid=os.getpid(), uid=os.getuid(), samples=samples,
                          joined=len(threads), binding=binding)), flush=True)


def run():
    fixture = InstallationFixture()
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
        assert report['binding'] == dict(directory=str(fixture.directory), publication=pub)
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
