"""Thor lease test. Compare a stale request before and after signal isolation."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, install, read, store
from previous_boot import transact


def exercise(exe, package, digest, root, window):
    sid, model = install(root, package, digest)
    (root/'test-only').touch(mode=0o600)
    with store.Store(root, sid) as writer:
        transact(writer, 'desired', state='RUNNING')
    lease = Path(read(package/'manifest.json')['lock_path'])
    gpu = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    assert gpu >= 3 and os.path.samefile(f'/proc/self/fd/{gpu}', lease)
    core, outer = root/'ledger.json', root/'outer-recovery/policy.json'
    assert read(core)['state']['revision'] == 1 and read(core)['state']['desired'] == 'RUNNING'
    original = core.read_bytes(), outer.read_bytes()
    with (root/'event').open('xb') as event:
        request = [exe, '--managed-resume-daemon', root, sid, package, digest, model,
                   lease, str(gpu), '0', '1', '5000', window, str(event.fileno())]
        result = subprocess.run(request, env={'PATH': '/nonexistent'},
                                stdin=subprocess.DEVNULL, capture_output=True,
                                pass_fds=(gpu, event.fileno()), timeout=10)
    assert result.returncode == 1 and json.loads(result.stdout)['startup_receipt'] == 'UNKNOWN'
    pid, code = os.waitpid(-1, 0)
    assert pid > 1 and os.WIFEXITED(code)
    assert (root/'event').read_text() == window
    assert outer.read_bytes() == original[1]
    assert not any(read(core)['state']['generations'].values())
    return dict(window=window, unchanged=original[0] == core.read_bytes(),
                desired=read(core)['state']['desired'], child_exit=os.waitstatus_to_exitcode(code))


if __name__ == '__main__':
    original, revised, package, digest, work = sys.argv[1:]
    path = Path(work).resolve()
    assert path.is_relative_to(ROOT/'.q4t-work') and os.geteuid()
    os.umask(0o077)
    path.mkdir(mode=0o700)
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0
    rows = {}
    for label, exe, cases in [('before', original, ['fork', 'session']),
                              ('after', revised, ['fork', 'session', 'owner'])]:
        rows[label] = []
        for window in cases:
            row = exercise(Path(exe).resolve(), Path(package).resolve(), digest,
                           path/(label + '-' + window), window)
            print(label, row, flush=True)
            rows[label].append(row)
            assert row['unchanged'] == (label == 'after')
            assert row['desired'] == ('RUNNING' if label == 'after' else 'STOPPED')
            assert row['child_exit'] == int(label == 'after')
    (path/'result.json').write_text(json.dumps(rows, indent=2) + '\n')
