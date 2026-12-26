"""CPU surrogate with an independent publisher, real Guardian and live Chat."""
import contextlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_contract import (ROOT, active, control, exchange, launch, ledger, role,
                              state, status, until)


def exercise(guardian, ingress, peer, work):
    with contextlib.ExitStack() as cleanup:
        c = role.Case(guardian, ingress, work, cleanup, synthetic_root=False)
        mode = c.run/'progress-mode'
        mode.write_text('available')
        proc = launch(c, peer, None, None, 'normal', cleanup)
        model, roles, evidence = active(c, proc, peer, 1, False)

        def observed(ready):
            current = status(c, proc)
            if not current:
                return False
            health = current.get('controller_health') or {}
            return (current['business_ready'] and current['model_pid'] == model['pid']
                    and current['state'] == ('READY' if ready else 'READY_DEGRADED')
                    and health.get('observation') == ('AVAILABLE' if ready else 'UNKNOWN')
                    and health.get('reason') == ('none' if ready else 'progress_observation_unavailable'))

        until(lambda: observed(True), seconds=6)
        mode.write_text('paused')
        until(lambda: observed(False), seconds=6)
        evidence['degraded_chat'] = exchange(SimpleNamespace(c=c), role.ALPHA, 200, chat=True)
        assert not state(c)['failures']
        mode.write_text('waiting')
        until(lambda: observed(True), seconds=6)
        time.sleep(2.4)
        assert observed(True) and not state(c)['failures']
        current, same, _ = active(c, proc, peer, 1, False)
        assert current == model and same == roles
        evidence['recovered_chat'] = exchange(SimpleNamespace(c=c), role.BETA, 200, chat=True)
        start = time.monotonic()
        mode.write_text('stalled')
        until((c.run/'probe-required').exists, seconds=12)
        assert time.monotonic() - start >= 2
        assert (c.run/'sealed-1').exists() and (c.run/'retired-1').exists()
        now = state(c)
        incident, = now['failures']
        expected = ledger.digest(dict(binary=c.plan['binary_sha256'], assets={},
                                      configuration={}, cause='EXECUTION_DEADLINE'))
        assert incident['fingerprint'] == expected and not incident['unknown']
        assert incident['generation'] == now['generations']['model'] == 1
        assert now['active']['model'] is None and not now['quarantine']
        assert not status(c, proc)['business_ready']
        control.request(c.id, 'stop', timeout=16)
        assert proc.wait(timeout=24) == 0
        end = state(c)
        assert end['desired'] == 'STOPPED' and not any(end['active'].values())
        assert end['failures'] == now['failures']
        return dict(**evidence, stale_degraded=True, file_wait_healthy=True,
                    same_roles=True, fault='EXECUTION_DEADLINE', confirmed_seconds=2,
                    probe_required=True, usage_sealed=True, stopped=True)


if __name__ == '__main__':
    guardian, ingress, peer, work = (Path(x).resolve() for x in sys.argv[1:])
    assert peer.name == 'peer' and b'fixture allowance' in peer.read_bytes()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    signal.alarm(70)
    os.umask(0o077)
    work.mkdir(mode=0o700)
    result = exercise(guardian, ingress, peer, work)
    (work/'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('PASS same model during observation loss, confirmed execution and probe gate')
