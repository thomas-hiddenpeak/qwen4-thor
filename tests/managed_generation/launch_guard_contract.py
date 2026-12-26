"""Manual managed launch checks with a non-dispatching final child."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preflight_contract import ROOT, publish
from resource_contract import binding

if not __debug__:
    raise SystemExit('Assertions required')

CPU = ('live-hang', 'live-busy', 'live-close', 'live-fault', 'live-unknown',
       'idle', 'busy', 'unknown', 'error', 'hang', 'cancel', 'late', 'late-fault',
       'fault', 'after', 'restore', 'backend', 'operations', 'withdrawn', 'recovery',
       'resource', 'foreign', 'barrier', 'probe-slow', 'probe-permit', 'probe-revoke',
       'probe-gap', 'probe-change', 'probe-read-before', 'probe-read-after')


def exercise(adapter, package, digest, scratch, mode):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        state = Path(tmp)
        config, model = publish(state, package, digest)
        run = state / 'run'
        run.mkdir(mode=0o700)
        if mode in ('resource', 'foreign'):
            # No domain installation. An unobservable required domain blocks.
            data = binding(directory=str(state / 'missing'))
            public = data['publication']
            public['record']['boot_id'] = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            if mode == 'resource':
                public['record']['service_id'] = public['service_id'] = config['service_id']
            (run / 'binding').write_text(json.dumps(data))
        if mode.startswith('probe-'):
            (run / 'bin').mkdir()
            helper = run / 'bin/q4t-cuda-probe'
            shutil.copyfile(adapter.parent / 'session_probe', helper)
            helper.chmod(0o500)
            (run / 'device-mode').write_text('device-' + mode)
        env = {"PATH": "/nonexistent"}
        fds = ()
        if mode == 'real':
            fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
            assert os.path.samefile(f'/proc/self/fd/{fd}', ROOT / '.q4t-work/gpu-exclusive.lock')
            env['Q4T_MANAGED_LEASE_FD'] = str(fd)
            fds = (fd,)
        command = [adapter, package, digest, model, config['service_id'], state, run,
                   'guard-' + mode]
        result = subprocess.run(command, timeout=27, capture_output=True, env=env, pass_fds=fds)
        assert result.returncode == 0 and not result.stderr, (mode, result.returncode,
                                                               result.stderr[:200])
        grant, checks, quarantine, child = map(int, result.stdout.split())
        assert grant == int(mode in ('idle', 'after', 'restore', 'backend', 'operations', 'withdrawn',
                                     'recovery', 'barrier', 'probe-slow', 'probe-permit',
                                     'probe-gap', 'probe-read-before', 'probe-read-after', 'real'))
        assert checks == (1 if mode == 'after' else grant * 2)
        assert quarantine == int(mode in ('fault', 'live-fault', 'live-close',
                                          'late-fault', 'after', 'probe-change'))
        assert child == int(mode == 'barrier')
        assert len(list(run.glob('model-*/client-policy.json'))) == grant
        trace = run / 'queries'
        if mode.startswith('probe-'):
            assert len((run / 'attempt').read_text().splitlines()) == 1
            expected = {'probe-revoke': 2, 'probe-gap': 4,
                        'probe-read-before': 4, 'probe-read-after': 4}
            assert trace.read_bytes() == b'q' * expected.get(mode, 3)
        elif mode in ('foreign', 'real'):
            assert not trace.exists()
        else:
            assert trace.read_bytes() == b'q' * {'after': 2, 'restore': 3}.get(mode, 1)
        for path in ('publication.lock', 'deployment.lock', 'service-publication/writer.lock',
                     'service-deployment/writer.lock', 'profile-selection/writer.lock'):
            with (state / path).open('r+b') as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        print('PASS', mode, flush=True)
        return dict(mode=mode, grants=grant, memory_checks=checks, quarantines=quarantine,
                    barrier_revoked=bool(child), locks_released=5, model_starts=0)


def main(adapter, package, digest, scratch, device):
    os.umask(0o077)
    assert os.geteuid() != 0 and scratch.is_relative_to(ROOT / '.q4t-work')
    scratch.mkdir(mode=0o700)
    modes = ('real',) if device else CPU
    results = [exercise(adapter, package, digest, scratch, mode) for mode in modes]
    (scratch / 'result.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    assert len(sys.argv) == 5 or (len(sys.argv) == 6 and sys.argv[-1] == '--device')
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(),
         sys.argv[3], Path(sys.argv[4]).resolve(), len(sys.argv) == 6)
