"""Manual CPU L2 using a real project lease and synthetic private installations.

Run with gpu_exclusive --inherit-lease and --private-etc on an unregistered
test path. No model, HTTP, production registration or system policy writes.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from transition_contract import ISOLATE, encode, fixtures, read, sha


def uid():
    return str(uuid.uuid4())


def inputs(roots):
    evidence = Path(__file__).resolve().parents[2]/'docs/evidence'
    old = read(evidence/'native-transition-20261228/host.json')
    path = evidence/'native-control-rebind-20261228/candidates.json'
    assert sha(path) == '91de3088ffa5f4fbc54cc70e9ec72422568ef0289c1d0ed324dfa5cac180ea04'
    candidates = read(path)['receipt']
    expected = old['manifests'][:2] + [candidates[k]['manifest_sha256']
                                       for k in ('primary', 'fallback')]
    observed = [sha(root/'manifest.json') for root in roots]
    assert observed == expected, 'different transaction package'
    dispatcher = old['control_build']['q4t']
    for root in roots[2:]:
        assert sha(root/'bin/q4t') == dispatcher == read(root/'manifest.json')['files']['bin/q4t']
    return dict(manifests=observed, dispatcher=dispatcher, driver=sha(Path(__file__)),
                candidate_record=sha(path))


def transact(temp, old, pair, which):
    assert not os.getuid() == 0 and temp.name.startswith('isolated-transition-')
    assert temp.is_relative_to(Path.cwd()/'.q4t-work')
    roles = ('primary', 'fallback')
    roots = [old/r/'bundle' for r in roles] + [pair/r for r in roles]
    digests = inputs(roots)['manifests']
    exe = roots[2]/'bin/q4t'
    model = read(roots[2]/'engine/manifest.json')['model_dir']
    # sudo does not preserve extra descriptors. stdin is the parent's existing
    # locked file, passed through unchanged and never read from or written to.
    lease = os.dup(0)
    assert lease >= 3 and os.path.samefile(f'/proc/self/fd/{lease}',
                                          read(roots[2]/'manifest.json')['lock_path'])
    state = temp/'synthetic-state'
    default = temp/'default'
    state.mkdir(0o700)
    default.mkdir(0o700)
    releases = [old/r/'service.release.json' for r in roles]
    releases.extend(temp/(r.upper()+'.synthetic-release.json') for r in roles)
    sid = read(releases[2])['service_id']
    assert read(releases[2])['synthetic_fixture'] is True
    copied = temp/'legacy-test-release.json'
    copied.write_bytes(encode(dict(read(releases[0]), synthetic_fixture=True,
                                   state=str(state), service_id=sid)))

    def call(op, idx, *flags, fail=False):
        args = [exe, 'service', op, '--service-id', sid, '--state', state,
                '--package', roots[idx], '--manifest-sha256', digests[idx],
                '--model-dir', model, *flags]
        result = subprocess.run(args, pass_fds=(lease,), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=75,
                                env={'PATH': '/nonexistent', 'Q4T_MANAGED_LEASE_FD': str(lease)})
        assert b'/home/' not in result.stderr and b'api_key' not in result.stdout
        if fail:
            assert result.returncode == 1 and not result.stdout, op
            return
        assert not result.returncode and not result.stderr, (op, result.stderr[:140])
        value = json.loads(result.stdout)
        assert not value.get('model_actions') and not value.get('automatic_start')
        return value

    def request(rev, ident):
        return ['--request-id', ident, '--expected-revision', str(rev), '--root', default]

    def publish(src, rev, release, ident):
        return [*request(rev, ident), '--expected-manifest-sha256', digests[src],
                '--release', release, '--release-sha256', sha(release)]

    def backup(i):
        return ['--fallback-package', roots[i], '--fallback-manifest-sha256', digests[i],
                '--fallback-release', releases[i], '--fallback-release-sha256', sha(releases[i])]

    def policy(name):
        return read(state/name/'policy.json')['state']['policy']

    def stopped(idx, revision, expected):
        assert (default/'service').resolve() == roots[idx]
        assert sha(default/'q4t') == sha(roots[idx]/'engine/q4t')
        assert read(state/'ledger.json')['state']['desired'] == 'STOPPED'
        assert policy('service-publication')['revision'] == revision
        view = call('verify-versions', idx)
        assert view['cycle_id'] == expected and not view['fallback_consumed']
        assert view['launch_payload'] == 'primary' and not view['role_launch_authority']
        return policy('version-selection')

    target = 2 + which
    peer = 3 - which
    before, after = uid(), uid()
    start = 0 if which == 0 else target
    call('managed-init', start, '--request-id', uid())
    first = call('managed-publish', start, *publish(
        start, 0, copied if start == 0 else releases[start], uid()))
    assert first['revision'] == 2 and first['desired'] == 'STOPPED'
    if which:
        wrong = publish(start, 2, releases[peer], uid())
        call('managed-publish', peer, *wrong, fail=True)
        assert policy('service-publication')['revision'] == 2
    args = [*request(2, before), *backup(peer if which else 1)]
    assert call('managed-register', start, *args)['registered']
    assert call('managed-register', start, *args)['replayed']
    prior = stopped(start, 2, before)
    print('PASS registration, replay and selection', start, flush=True)
    if which:
        return
    saved = [policy(k) for k in ('client-access', 'client-limits', 'client-usage')]
    upgrade = [*publish(start, 2, releases[target], after), '--version-cycle-id', before,
               '--expected-version-revision', '0', *backup(peer)]
    wrong = upgrade.copy()
    wrong[-1] = '0'*64
    call('managed-deploy', target, *wrong, fail=True)
    assert prior == stopped(start, 2, before)
    assert call('managed-deploy', target, *upgrade)['revision'] == 4
    assert call('managed-deploy', target, *upgrade)['replayed']
    changed = stopped(target, 4, after)
    assert changed['revision'] == prior['revision']+1
    print('PASS upgrade with distinct native fallback and exact replay', flush=True)
    rollback = [*request(4, uid()), '--expected-manifest-sha256', digests[target],
                '--version-cycle-id', after, '--target-version-cycle-id', before,
                '--generation-sha256', first['generation_sha256']]
    assert call('managed-rollback', start, *rollback)['revision'] == 6
    assert call('managed-rollback', start, *rollback)['replayed']
    assert stopped(start, 6, before) == dict(prior, revision=2)
    forward = [*publish(start, 6, releases[target], uid()), '--version-cycle-id', before,
               '--target-version-cycle-id', after]
    assert call('managed-publish', target, *forward)['revision'] == 8
    assert call('managed-publish', target, *forward)['replayed']
    assert stopped(target, 8, after) == dict(changed, revision=3)
    assert saved == [policy(k) for k in ('client-access', 'client-limits', 'client-usage')]
    print('PASS rollback and return preserved both checkpoints, clients and STOPPED', flush=True)


def trial(old, pair, work):
    assert work.is_relative_to(Path.cwd()/'.q4t-work')
    assert not os.path.lexists('/etc/q4t')
    lease = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    roots = [old/r/'bundle' for r in ('primary', 'fallback')]
    roots += [pair/r for r in ('primary', 'fallback')]
    record = inputs(roots)
    assert hashlib.sha256(encode(record)).hexdigest() == sys.argv[2]
    pins = record['manifests']
    print('INPUT', encode(record).decode().strip(), flush=True)
    model = read(roots[2]/'engine/manifest.json')['model_dir']
    assert os.path.samefile(f'/proc/self/fd/{lease}', read(roots[2]/'manifest.json')['lock_path'])
    for which in (0, 1):
        with tempfile.TemporaryDirectory(dir=work, prefix='isolated-transition-') as name:
            temp = Path(name)
            _, args = fixtures(roots, pins, temp, model, uid())
            proposal = subprocess.check_output(
                [roots[2]/'bin/q4t', 'service', 'qualify-release', *args,
                 '--prepare-approval', 'rev796'], stdin=subprocess.DEVNULL,
                env={'PATH': '/nonexistent'}, timeout=90)
            subprocess.run(['/usr/bin/sudo', '-n', '/usr/bin/unshare', '--mount',
                            '--propagation', 'private', '--', '/bin/sh', '-ec', ISOLATE,
                            'fixture', os.readlink('/proc/self/ns/mnt'), str(os.getuid()),
                            str(os.getgid()), *pins[2:], 'normal', proposal, proposal,
                            '/usr/bin/python3', '-IBu', Path(__file__).resolve(),
                            '--child', temp, old, pair, str(which)],
                           stdin=lease, check=True, timeout=200)
        assert not os.path.lexists('/etc/q4t')
        assert record == inputs(roots)


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:2] == ['--private-etc']:
        trial(*(Path(x).resolve() for x in sys.argv[3:]))
    elif sys.argv[1:2] == ['--child']:
        transact(*(Path(x).resolve() for x in sys.argv[2:5]), int(sys.argv[5]))
    else:
        raise SystemExit('Requires --private-etc')
