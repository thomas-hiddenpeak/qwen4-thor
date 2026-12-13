"""Repeat both rev776 failures on new /run-only units and clean each test installation."""
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import host_install
from tools.serve_recovery.test_host_systemd_live import RuntimeFixture


def capture(old, case, output):
    os.environ['Q4T_SYSTEMD_CPU_RECEIPT'] = str(output / (case + '.json'))
    fixture = RuntimeFixture()
    fixture.setUp()
    directory = fixture.fixture.host
    try:
        before = fixture.fixture.state_files()
        fixture.registered = True
        old.install(directory, 'runtime')
        service, timer = fixture.names
        if case == 'lost-final-receipt':
            commit = old.commit
            def fail(directory, value, installed):
                if value['phase'] == 'removed':
                    raise OSError('injected final receipt loss')
                commit(directory, value, installed)
            with mock.patch.object(old, 'commit', side_effect=fail):
                with fixture.assertRaisesRegex(OSError, 'injected final receipt loss'):
                    old.remove(directory)
        else:
            old.configure(directory, enabled=True)
            (old.DIRECTORIES['runtime'] / timer).unlink()
            fixture.wait_inactive(service)
        state = old.properties(timer)
        failed = []
        run = subprocess.run

        def observe(command, **kwargs):
            result = run(command, **kwargs)
            if command[0] == str(old.SYSTEMCTL) and result.returncode:
                failed.append(dict(arguments=command[4:], exit=result.returncode,
                                   stderr=result.stderr.decode().strip()))
            return result

        with mock.patch.object(old.subprocess, 'run', side_effect=observe):
            with fixture.assertRaisesRegex(ValueError, 'optional systemd operation failed'):
                old.remove(directory)
        fixture.assertEqual(len(failed), 1)
        pending = old.load(directory, host_install.load(directory))
        fixture.assertEqual(pending['phase'], 'removing')
        # A pending optional registration prevents completion of native withdrawal.
        with fixture.assertRaisesRegex(ValueError, 'optional host trigger'):
            host_install.remove(directory)
        command = [sys.executable, '-IB', ROOT/'tools/serve_recovery/service.py', 'host-systemd',
                   'remove', '--directory', directory]
        repaired = json.loads(subprocess.check_output(command, env=host_install.environment(), timeout=12))
        fixture.assertTrue(repaired['removed'])
        fixture.assertEqual(before, fixture.fixture.state_files())
        fixture.note('rev776_failed_then_repaired', case=case, timer=state, failed=failed[0],
                     pending=pending['phase'], native_removal_blocked=True, source_cli=repaired,
                     unchanged_state_files=len(before))
    finally:
        if not fixture.doCleanups():
            raise RuntimeError('fixture cleanup failed')


if __name__ == '__main__':
    source = Path(sys.argv[1]).resolve(strict=True)
    output = Path(sys.argv[2]).resolve(strict=True)
    registry = json.loads((HERE.parent / 'serve-integrated-recovery-release-20261213/registration/packages.json').read_bytes())
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    for role in registry.values():
        manifest = (Path(role['package']) / 'manifest.json').read_bytes()
        assert hashlib.sha256(manifest).hexdigest() == role['manifest_sha256']
        assert json.loads(manifest)['files']['source/tools/serve_recovery/host_systemd.py'] == digest
    spec = spec_from_file_location('q4t_rev776_systemd', source)
    old = module_from_spec(spec)
    spec.loader.exec_module(old)
    for case in ('lost-final-receipt', 'missing-active-fragment'):
        capture(old, case, output)
    print('Observed two registered removal failures; both temporary installations withdrawn.')
