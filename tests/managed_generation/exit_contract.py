"""Only the disposable CPU peer can execute the forced-exit contract."""
import contextlib
import json
import os
from pathlib import Path
import signal
import sys

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_contract import ROOT, control, launch, ledger, role, state, until


def exercise(guardian, ingress, peer, work, code):
    directory = work / str(code)
    directory.mkdir(mode=0o700)
    pressure = code == os.EX_TEMPFAIL
    with contextlib.ExitStack() as cleanup:
        c = role.Case(guardian, ingress, directory, cleanup, synthetic_root=False)
        (c.run / 'exit-status').write_text(str(code))
        proc = launch(c, peer, None, None, 'normal', cleanup)
        marker = c.run / ('pressure' if pressure else 'unexpected')
        until(marker.exists, seconds=10)
        current = state(c)
        assert current['generations']['model'] == 1
        if pressure:
            assert not current['failures'] and current['active']['model'] is None
        else:
            failure, = current['failures']
            expected = ledger.digest(dict(binary=c.plan['binary_sha256'], assets={},
                                          configuration={}, cause='UNKNOWN_MODEL_EXIT'))
            assert failure['fingerprint'] == expected and failure['unknown']
            assert current['not_before']['model'] > failure['at']
        assert not control.request(c.id, 'status')['business_ready']
        control.request(c.id, 'stop', timeout=16)
        assert proc.wait(timeout=24) == 0
        final = state(c)
        assert final['desired'] == 'STOPPED' and not any(final['active'].values())
        return dict(exit=code, pressure=pressure, unknown=len(final['failures']),
                    cleanup=True, business_ready=False)


if __name__ == '__main__':
    guardian, ingress, peer, work = (Path(x).resolve() for x in sys.argv[1:])
    assert peer.name == 'peer' and b'fixture allowance' in peer.read_bytes()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    signal.alarm(80)
    os.umask(0o077)
    work.mkdir(mode=0o700)
    results = [exercise(guardian, ingress, peer, work, code) for code in (os.EX_TEMPFAIL, 1, 0)]
    (work/'result.json').write_text(json.dumps(results, indent=2) + '\n')
    print('PASS startup exit classification', len(results))
