"""L2 retired-generation probes. Only --device uses an actual CUDA helper."""
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions are required for this fixture')

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session_contract as sc

CPU = ('ok', 'malformed', 'oversized', 'empty', 'exit', 'numerical',
       'timeout', 'stop', 'defer', 'identity', 'ecc', 'mutated', 'post', 'replace',
       'late', 'late-ecc', 'invalid-ecc')


def exercise(work, guardian, ingress, engine, helper, case):
    mode = 'device-' + case
    device = case == 'real'
    directory = work / mode
    directory.mkdir(mode=0o700)
    with contextlib.ExitStack() as cleanup:
        c = sc.role.Case(guardian, ingress, directory, cleanup, synthetic_root=False)
        (c.run / 'bin').mkdir(mode=0o700)
        probe = c.run / 'bin/q4t-cuda-probe'
        probe.write_bytes(helper)
        probe.chmod(0o500)
        (c.run / 'device-mode').write_text(mode)
        (c.run / 'device-sha256').write_text(sc.role.sha(helper))
        proc = sc.launch(c, engine, None, None, mode, cleanup, device=device)
        owner, _, first = sc.active(c, proc, engine, 1, False)
        request = SimpleNamespace(c=c)
        first['chat'] = sc.exchange(request, sc.role.ALPHA, 200, chat=True)
        (c.run / 'health-mode').write_text('cuda')
        sc.until((c.run / 'probe-2-cuda').exists, seconds=7)
        current = sc.state(c)
        sc.check_incidents(c, current, 'cuda', 1)
        row = sc.status(c, proc)
        assert not row['business_ready'] and not row['probe_used_for_generation']
        assert not (c.run / 'attempt').exists()
        if case == 'identity':
            probe.unlink()
            probe.write_bytes(helper + b'changed')
            probe.chmod(0o500)
        if case == 'mutated':
            # Even replacing the verified file with an identical copy
            # must invalidate the pinned descriptor before exec.
            (c.run / 'alternate').write_bytes(helper)
            (c.run / 'alternate').chmod(0o500)
        report = dict(generations=[first])
        (c.run / 'replace').touch()
        sc.until((c.run / 'retired-1').exists, seconds=10)
        attempt = c.run / 'attempt'
        success = case in ('ok', 'real')
        reason = {'identity': 'identity_invalid', 'mutated': 'identity_invalid',
                  'ecc': 'device_failure', 'late-ecc': 'device_failure'}.get(case)
        if success:
            sc.until((c.run / 'passed').exists, seconds=9)
            second, _, later = sc.active(c, proc, engine, 2, False)
            assert second != owner
            owner = second
            assert sc.state(c)['clock']['logical_ns'] >= current['not_before']['model']
            later['chat'] = sc.exchange(request, sc.role.BETA, 200, chat=True)
            report['generations'].append(later)
        elif case == 'stop':
            sc.until(lambda: attempt.exists() and attempt.read_text().strip(), seconds=5)
        else:
            sc.until((c.run / 'blocked').exists, seconds=25 if case == 'replace' else 10)
        row = sc.control.request(c.id, 'status', timeout=2)
        assert row['guardian_pid'] == proc.pid
        assert row['probe_used_for_generation'] == (0 if case == 'identity' else 1)
        assert row['business_ready'] is success
        assert row['model_generation'] == (2 if success else 1)
        assert row['controller_generation'] == (2 if case == 'replace' else 1)
        if case == 'replace':
            assert (c.run / 'lost').exists() and row['gateway_ready']
            assert sc.state(c)['clock']['logical_ns'] >= current['not_before']['model']
        assert row['recovery_frozen'] is bool(reason)
        sc.control.request(c.id, 'stop', timeout=16)
        assert proc.wait(timeout=20) == 0
        if case == 'stop':
            assert not (c.run / 'passed').exists()
        final = sc.state(c)
        assert final['desired'] == 'STOPPED' and not any(final['active'].values())
        assert final['generations']['model'] == (2 if success else 1)
        assert final['quarantine'] == reason
        sc.check_incidents(c, final, 'cuda', 1)
        sc.sealed(c, owner, report)
        if device or case in ('identity', 'defer', 'mutated'):
            assert not attempt.exists()
        else:
            pid, = map(int, attempt.read_text().splitlines())
            assert not Path(f'/proc/{pid}').exists()
        sc.lock(c.root / 'guardian.lock').close()
        if not device:
            sc.lock(c.root / 'cpu.lock').close()
        report.update(quarantine=reason, success=success, retired=True,
                      controller=row['controller_generation'],
                      stop=True, permit=row['probe_used_for_generation'])
        print('PASS', case, flush=True)
        return report


def main(guardian, ingress, engine, work, source, manifest=None):
    assert os.geteuid() != 0 and engine.name == 'peer'
    assert b'fixture allowance' in engine.read_bytes()
    os.umask(0o077)
    work.mkdir(mode=0o700)
    if manifest:
        assert os.environ['Q4T_MANAGED_LEASE_FD']
        raw = (source / 'manifest.json').read_bytes()
        assert sc.role.sha(raw) == manifest
        helper = (source / 'bin/q4t-cuda-probe').read_bytes()
        assert sc.role.sha(helper) == json.loads(raw)['files']['bin/q4t-cuda-probe']
        cases = ('real',)
    else:
        assert source.name == 'session_probe'
        helper = source.read_bytes()
        assert b'device-malformed' in helper
        cases = CPU

    def stop(*_):
        raise InterruptedError('probe fixture deadline')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(55 if manifest else 160)
    start = time.monotonic()
    results = {case: exercise(work, guardian, ingress, engine, helper, case) for case in cases}
    signal.alarm(0)
    report = dict(programs={p.name: sc.role.sha(p.read_bytes()) for p in (guardian, ingress, engine)},
                  helper=sc.role.sha(helper), package_manifest=manifest, results=results,
                  elapsed_seconds=round(time.monotonic() - start, 3))
    (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    device = sys.argv[1:2] == ['--device']
    paths = sys.argv[2:-1] if device else sys.argv[1:]
    assert len(paths) == 5
    main(*(Path(value).resolve() for value in paths), manifest=sys.argv[-1] if device else None)
