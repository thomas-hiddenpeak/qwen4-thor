"""Argument-only L2 check. No resource binding is created or entered."""
import json
from pathlib import Path
import subprocess
import sys
import uuid

if not __debug__:
    raise SystemExit('Assertions required')

binary = Path(sys.argv[1]).resolve(strict=True)
missing = binary.parent/str(uuid.uuid4())
assert not missing.exists()
base = ['--directory', missing, '--service-id', str(uuid.uuid4()),
        '--binding-sha256', '0'*64, '--state', missing, '--package', missing,
        '--manifest-sha256', '0'*64, '--model-dir', missing, '--lease', missing,
        '--expected-revision', '0', '--expected-outer-revision', '0']
cycle = ['--version-cycle-id', str(uuid.uuid4())]
wait = ['--startup-timeout-ms', '100']
counts = dict(parsed=0, refused=0)
for op in ['managed-run', 'managed-resume']:
    for daemon, extra, parsed in [
            (False, [], True), (True, [], True), (True, wait, True),
            (False, cycle, True), (True, cycle, True), (True, wait+cycle, True),
            (False, wait, False), (True, cycle+cycle, False),
            (True, wait+['--other', '1'], False),
            (False, ['--version-cycle-id', 'invalid'], False)]:
        result = subprocess.run(['/usr/bin/sudo', '-n', binary, op,
                                 *(['--daemon'] if daemon else []), *base, *extra],
                                timeout=6, capture_output=True, stdin=subprocess.DEVNULL)
        reason = ('resource path or identity changed' if parsed
                  else 'invalid resource entry arguments')
        assert result.returncode == 1 and not result.stdout
        assert result.stderr.decode().strip() == 'Resource entry failed. ' + reason
        assert not missing.exists()
        counts['parsed' if parsed else 'refused'] += 1
print(json.dumps(counts))
