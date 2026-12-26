"""Interrupt the instrumented writer and recover via unmodified production CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, install
from previous_boot import access_store, history, read_core, read_outer


def exercise(exe, package, digest, adapter, cwd, core, outer):
    root = cwd/'fixture'
    sid, _ = install(root, package, digest)
    history(root, sid, digest, 'quarantine')
    binding = access_store.binding(root, sid)
    before = read_core(root, sid)
    policy = read_outer(binding)
    options = dict(cwd=cwd, env={'PATH': '/nonexistent'}, capture_output=True, timeout=12)
    args = [before['revision'], policy['revision'], core, outer]
    cut = subprocess.run([adapter, '--previous-boot', *map(str, args)], **options)
    assert cut.returncode == 75 and not cut.stderr and not cut.stdout, cut.returncode
    command = [exe, 'service', 'managed-status', '--state', root, '--service-id', sid,
               '--package', package, '--manifest-sha256', digest]

    def invoke(cmd):
        run = subprocess.run(cmd, **options)
        assert run.returncode == 0 and not run.stderr, (core, outer, run.returncode,
                                                          run.stderr[:100])
        return json.loads(run.stdout)

    # No repair by a Python journal reader between the failure and either CLI.
    unknown = subprocess.run(command, **options)
    assert unknown.returncode == 1 and json.loads(unknown.stdout)['state'] == 'UNKNOWN'
    replay = [*command[:2], 'managed-replay', *command[3:]]
    result = invoke(replay)
    assert invoke(replay) == result
    current = invoke(command)
    assert result == dict(revision=current['revision'], outer_revision=current['outer_revision'],
                          desired='STOPPED', device_authorized=False, model_actions=False)
    assert current['stop_durable'] and current['quarantined']
    remaining = 3 - core if core else 3 if outer == 1 else 0
    assert current['reconciliation_required'] == (outer != 2)
    run = invoke([*command[:2], 'managed-reconcile', *command[3:],
                  '--expected-revision', str(current['revision']),
                  '--expected-outer-revision', str(current['outer_revision'])])
    assert run['retired'] == remaining and run['desired'] == 'STOPPED', run
    final = invoke(command)
    assert final['cleanup_confirmed'] and final['stop_durable'] and final['quarantined']
    after, done = read_core(root, sid), read_outer(binding)
    assert after['revision'] == before['revision'] + 3
    assert done['revision'] == policy['revision'] + 2 and not done['pending']
    assert done['starts'] == policy['starts'] and done['total'] == policy['total']
    assert not any(after['active'].values())
    for key in ('desired', 'failures', 'quarantine', 'attempts', 'not_before',
                'circuit_until', 'generations'):
        assert before[key] == after[key]
    return dict(core=core, outer=outer, remaining=remaining, stopped=True,
                quarantined=True, preserved=True)


if __name__ == '__main__':
    exe, package, digest, work, adapter = sys.argv[1:]
    work = Path(work).resolve()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    rows = []
    for core, outer in ((0, 1), (1, 0), (2, 0), (3, 0), (0, 2)):
        with tempfile.TemporaryDirectory(dir=work) as folder:
            rows.append(exercise(Path(exe).resolve(), Path(package).resolve(), digest,
                                 Path(adapter).resolve(), Path(folder), core, outer))
        print('PASS interruption', core, outer, flush=True)
    (work/'result.json').write_text(json.dumps(rows, indent=2) + '\n')
