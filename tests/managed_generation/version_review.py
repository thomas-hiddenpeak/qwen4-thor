"""Independent review reproductions. Only the isolated control process runs."""
import json
import os
from pathlib import Path
import subprocess
import sys

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from version_contract import ROOT, Registered, ledger, read, sha, store, uid
from tools.serve_recovery import profile_policy, profile_manager


def stage(base, policy):
    revision = base['state']['policy']['revision']
    receipt = dict(id=uid(), revision=revision+1, policy_sha256=ledger.digest(policy),
                   request_sha256=ledger.digest(dict(expected_revision=revision, policy=policy)))
    state = dict(policy=policy, receipts=[*base['state']['receipts'], receipt])
    return dict(base, state=state, sha256=ledger.digest(state), previous_sha256=base['sha256'])


def run(f, original, old):
    f.call(f.args(0))
    f.call(f.args(0, 0))
    f.seed(original)
    profile = f.state/'profile-selection/policy.json'
    pending = profile.with_suffix('.pending')
    core_pending = f.state/'ledger.pending'
    before = read(profile)
    source = before['state']['policy']
    fallback = read(f.packages[1][0]/'manifest.json')
    other = original['registration']['payloads']['fallback']['binding']
    candidate = profile_policy.resume(source, store.stamp())
    foreign = dict(candidate, registry_sha256=other['profile_registry_sha256'])
    profile_manager.matches(foreign, fallback)
    status = f.call(['managed-status', *f.identity(0)])
    command = [f.exe.parent/'q4t-guardian', '--managed-supervisor', f.state,
               f.sid, *f.packages[0], f.model, f.lease, str(f.fd),
               str(status['revision']), str(status['outer_revision']), f.cycle]
    result = dict(original=old, model_starts=0)
    env = dict(PATH='/nonexistent', LD_PRELOAD=str(f.work.parent/'version_cut.so'))

    def attempt(label, expected):
        initial = f.stable()
        staged = pending.read_bytes() if pending.exists() else None
        proc = subprocess.run(command, stdin=subprocess.DEVNULL, env=env, pass_fds=(f.fd,),
                              capture_output=True, timeout=15)
        assert proc.returncode == expected, (label, proc.returncode, proc.stderr[:150])
        assert not proc.stdout and b'/home/' not in proc.stderr
        if label == 'withheld_decision':
            assert (b'withheld' in proc.stderr) != old
            assert sha(f.state/'outer-recovery/policy.json') == initial[5]
            assert not read(f.state/'ledger.json')['state']['generations']['model']
        else:
            assert f.stable() == initial
            assert core_pending.exists() == (expected == 75)
            if core_pending.exists():
                assert read(core_pending)['state']['desired'] == 'RUNNING'
                core_pending.unlink()  # Disposable injection before the first rename.
            assert staged == (pending.read_bytes() if pending.exists() else None)
        result[label] = proc.returncode
        print('PASS', label, proc.returncode, flush=True)

    expected = 75 if old else 1
    profile.write_bytes(ledger.canonical(stage(before, foreign)))
    attempt('other_registry', expected)
    profile.write_bytes(ledger.canonical(before))
    pending.write_bytes(ledger.canonical(stage(before, foreign)))
    attempt('cross_registry_pending', expected)
    bad = stage(before, candidate)
    bad['state']['receipts'][-1]['request_sha256'] = 'a'*64
    bad['sha256'] = ledger.digest(bad['state'])
    pending.write_bytes(ledger.canonical(bad))
    attempt('bad_pending_receipt', expected)
    pending.write_bytes(ledger.canonical(stage(before, candidate)))
    attempt('same_registry_pending', 75)
    pending.unlink()
    env['Q4T_TEST_WITHHOLD'] = original['registration']['fallback_acceptance']['decision']['path']
    attempt('withheld_decision', 76 if old else 1)
    staged = f.state/'outer-recovery/policy.pending'
    assert staged.exists() == old
    if old:
        assert read(staged)['state']['policy']['total'] == 1
        staged.unlink()  # The test interrupted dispatch before any child or outer commit.
    assert f.call(['managed-stop', *f.identity(0)])['stop_durable']
    stopped = f.call(['managed-status', *f.identity(0)])
    assert stopped['state'] == 'STOPPED' and stopped['charged_total'] == 0
    return dict(result, stopped=True, charges=0)


if __name__ == '__main__':
    os.umask(0o077)
    binary, work, source, mode = sys.argv[1:]
    work = Path(work).resolve()
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    assert mode in ('before', 'review')
    original = read(Path(source))
    pair = [original['registration']['payloads'][key]['descriptor']
            for key in ('primary', 'fallback')]
    fixture = Registered(Path(binary).resolve(), work,
                         [(Path(d['package']), d['manifest_sha256']) for d in pair])
    result = run(fixture, original, mode == 'before')
    (work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
