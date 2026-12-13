"""Withdraw a damaged optional timer while a native Guardian serves its CPU fixture."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import host_install, host_systemd, journal, resource_install, resource_kernel
from tools.serve_recovery.test_host_ensure import NativeEnsureTests


def snapshot(fixture):
    status = fixture.helper('live-status')
    roles = {r: status[r + '_pid'] for r in ('guardian', 'controller', 'gateway', 'model')}
    roles['outer'] = fixture.tree.root.pid
    return dict(roles={r: [pid, journal.process_start(pid)] for r, pid in roles.items()},
                business_ready=status['business_ready'], model_generation=status['model_generation'])


def run():
    fixture = NativeEnsureTests()
    fixture.setUp()
    try:
        fixture.host = fixture.parent/'host'
        fixture.fixture = fixture.helper('prepare-native')
        fixture.sid = fixture.fixture['service_id']
        fixture.selected = resource_kernel.policy(512, 768, 128)
        fixture.initialize()
        fixture.initialize_host()
        host_install.configure(fixture.host, enabled=True)
        fixture.helper('live-prepare')
        entry = [sys.executable, '-IB', ROOT/'tools/serve_recovery/resource_launch.py', '--directory',
                 fixture.directory, '--', sys.executable, '-IB', ROOT/'tools/serve_recovery/test_outer_runtime.py',
                 '--worker', fixture.path/'runtime-config.json']
        fixture.tree.launch(list(map(str, entry)), env=host_install.environment())
        before = snapshot(fixture)
        budget = Path(fixture.fixture['state'])/'outer-recovery/policy.json'
        policy = json.loads(budget.read_bytes())['state']['policy']
        assert policy['total'] == 1
        host_systemd.install(fixture.host, 'runtime')
        try:
            host_systemd.configure(fixture.host, enabled=True)
            service, timer = host_systemd.names(host_install.load(fixture.host))
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                reply = host_systemd.manager('show', service, '--property=ActiveState,ExecMainStatus,ExecMainExitTimestampMonotonic')
                unit = dict(line.split('=', 1) for line in reply.splitlines())
                if unit['ActiveState'] == 'inactive' and int(unit['ExecMainExitTimestampMonotonic']):
                    break
                time.sleep(.1)
            else:
                raise TimeoutError('temporary ensure did not return')
            assert unit['ExecMainStatus'] == '0'
            root = host_systemd.DIRECTORIES['runtime']
            assert host_systemd.properties(timer)['ActiveState'] == 'active'
            (root/timer).unlink()
            assert os.path.lexists(root/'timers.target.wants'/timer)
            executable = Path(fixture.fixture['package'])/'bin/q4t'
            cmd = [executable, 'service', 'host-systemd', 'remove', '--directory', fixture.host]
            withdrawn = json.loads(subprocess.check_output(cmd, env=host_install.environment(), timeout=15))
            assert withdrawn['removed'] and not withdrawn['model_actions']
            after = snapshot(fixture)
            assert after == before and after['business_ready'] and after['model_generation'] == 1
            assert json.loads(budget.read_bytes())['state']['policy'] == policy
        finally:
            host_systemd.remove(fixture.host)
        stopped = fixture.enter(operation='stop')['cleanup_confirmed']
        assert stopped
        fixture.tree.drain(term_seconds=.2, kill_seconds=2)
        assert host_install.remove(fixture.host)['removed']
        assert resource_install.remove(fixture.directory)['removed']
        guardian = Path(fixture.fixture['package'])/'bin/q4t-guardian'
        return dict(before=before, after=after, guardian_sha256=hashlib.sha256(guardian.read_bytes()).hexdigest(),
                    service=service, timer=timer, timer_invocation=unit, public_removal=withdrawn,
                    outer_attempts=policy['total'], operator_stop_cleanup=stopped)
    finally:
        if not fixture.doCleanups():
            raise RuntimeError('temporary service cleanup failed')


if __name__ == '__main__':
    print(json.dumps(run()))
