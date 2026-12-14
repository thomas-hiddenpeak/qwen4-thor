"""Sample one disposable CPU-only service domain across a local limit event."""
import json
import os
from pathlib import Path
import platform
import signal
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
    if action == 'limit':
        print(json.dumps({'pid': os.getpid(), 'uid': os.geteuid(), 'only_test_process': True,
                          'sample': sample}), flush=True)
        # The reaper runs outside this unique, empty-before-entry leaf.
        bytearray(72 * MIB)
        raise AssertionError('Test process unexpectedly survived its local memory.max')
    assert action == 'sample'
    print(json.dumps(sample), flush=True)


def run():
    fixture = InstallationTests()
    fixture.setUp()
    report = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_text().strip('\0'),
                  model_starts=0, gpu_actions=0, samples=[])
    try:
        fixture.selected = kernel.policy(64, 64, 16)
        fixture.initialize()
        pub = launch.install.read_public(fixture.directory)
        root = Path(pub['record']['root'])
        assert root in fixture.roots and len(fixture.roots) == 1
        leaf = root / 'service'

        def invoke(action):
            assert not (leaf / 'cgroup.procs').read_text().strip()
            child = subprocess.Popen([sys.executable, '-I', '-B', SCRIPT, 'entry', str(fixture.directory), action],
                                     env={}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            fixture.processes.append(child)
            output, error = child.communicate(timeout=5)
            assert child.returncode == (-signal.SIGKILL if action == 'limit' else 0), (child.returncode, error[:700])
            assert not (leaf / 'cgroup.procs').read_text().strip()
            return json.loads(output)

        start = time.monotonic()
        for index in range(65):
            time.sleep(max(0, start + index - time.monotonic()))
            if index == 31:
                report['limit'] = invoke('limit')
            row = invoke('sample')
            report['samples'].append(row)
            print(json.dumps([index, row['sampled_monotonic_ns'], row['memory_events']]), file=sys.stderr, flush=True)
        assert report['samples'][31]['memory_events']['oom_kill'] > report['samples'][30]['memory_events']['oom_kill']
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
