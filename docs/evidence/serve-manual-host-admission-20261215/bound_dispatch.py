"""Thor CPU test for the device-bound dispatcher, with a private fixture lease."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_recovery import device_domain as domain, host_install as host
from tools.serve_recovery import test_cold_entry


def test():
    fixture = test_cold_entry.EntryTests(methodName='runTest')
    try:
        fixture.setUp()
        before = fixture.state_files()
        assert fixture.core()['desired'] == 'STOPPED'
        selected = host.load(fixture.host)
        # Capture the exact vector and descriptor passed at exec. Resume the
        # protected helper in a child after the normal host locks are released.
        with mock.patch.object(domain.os, 'execve', side_effect=InterruptedError) as execute:
            try:
                domain.enter(fixture.device, fixture.entry_fd, fixture.entry_path,
                             fixture.fixture['digest'], [], host_directory=fixture.host)
            except InterruptedError:
                pass
        execute.assert_called_once()
        binary, argv, env = execute.call_args.args
        assert binary == argv[0] and '--enter' in argv
        assert env[host.ENTRY_SELECTION] == host.entry_selection(selected)
        assert env['Q4T_MANAGED_LEASE_FD'] == str(fixture.entry_fd)
        host.configure(fixture.host, enabled=False)
        next_value = host.configure(fixture.host, enabled=True)['installation']
        assert next_value['revision'] == selected['revision'] + 2
        proc = subprocess.run(argv, pass_fds=(fixture.entry_fd,), env=env, timeout=8,
                              capture_output=True)
        assert proc.returncode == 1 and not proc.stderr
        reply = json.loads(proc.stdout)
        assert reply == dict(status='NO_ACTION', reason='host_changed', model_actions=False)
        assert before == fixture.state_files()
        assert fixture.core()['desired'] == 'STOPPED'
        marker = Path(fixture.fixture['package']).parent / 'cpu-managed-lease.json'
        assert not marker.exists()
        return dict(operation='enter', revision=[selected['revision'], next_value['revision']],
                    lease='private CPU fixture', returncode=proc.returncode, reply=reply,
                    unchanged={k: sha256(v).hexdigest() for k, v in before.items()})
    finally:
        assert fixture.doCleanups()


if __name__ == '__main__':
    assert os.geteuid() == 0 and not sys.flags.optimize
    print(json.dumps(test(), indent=2))
