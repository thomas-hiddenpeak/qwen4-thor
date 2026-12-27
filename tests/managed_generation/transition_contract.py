"""Manual Thor L2. Synthetic receipts, no writes to a device registration.

Run only with --private-etc on an idle operator host. This uses noninteractive
sudo for a private, short-lived tmpfs. The service and the contract executable
always run with the original unprivileged UID and no inherited capabilities.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


if not __debug__ or not os.getuid():
    raise SystemExit('Require assertions, unprivileged caller and --private-etc')


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# No private inputs are read as root. Only fixed-name files on the *new*
# tmpfs are touched. All test code runs after the credential drop.
ISOLATE = r"""
set -eu
test "$(/usr/bin/readlink /proc/self/ns/mnt)" != "$1"
uid=$2 gid=$3 a=$4 b=$5 mode=$6
test "$uid" -gt 0 && test "$gid" -gt 0 || exit 90
case "$a$b" in *[!a-f0-9]*) exit 91;; esac
/usr/bin/mount -n -t tmpfs -o size=1M,mode=0755,nodev,nosuid,noexec tmpfs /etc
test "$(/usr/bin/stat -f -c %T /etc)" = tmpfs
umask 022
/usr/bin/mkdir /etc/q4t /etc/q4t/approvals
dir=/etc/q4t/approvals
p=$dir/$a.json q=$dir/$b.json
printf %s "$7" >"$p"
printf %s "$8" >"$q"
/usr/bin/chmod 0444 "$p" "$q"
shift 8
case "$mode" in
    missing) /usr/bin/unlink "$q";;
    writable) /usr/bin/chmod 0644 "$p";;
    owner) /usr/bin/chown "$uid" "$q";;
    parent) /usr/bin/chmod 0777 /etc/q4t;;
    directory) /usr/bin/chmod 0775 "$dir";;
    link) /usr/bin/unlink "$p"; /usr/bin/ln -s "$q" "$p";;
    extra) /usr/bin/ln "$q" "$dir/extra";;
    normal) ;;
    *) exit 92;;
esac
exec /usr/bin/setpriv --reuid="$uid" --regid="$gid" --clear-groups \
    --no-new-privs /usr/bin/env -i PATH=/nonexistent "$@"
"""


def fixtures(roots, pins, temp, model, sid):
    """These receipts are test inputs. Never copy them to an installation."""
    release_args = []
    options = ['--model-dir', model]
    for i, role in enumerate(('PRIMARY', 'FALLBACK'), 2):
        package, pin = roots[i], pins[i]
        prefix = '--' if i == 2 else '--fallback-'
        engine = package/'engine'
        status = 'PASS_PACKAGED_RESPONSES_GROUP_' + role
        business = dict(status=status, model_starts=1, model_requests=2,
                        http_requests=3, answer_matches=True, stored_matches=True,
                        answer='SYNTHETIC', citation='SYNTHETIC', env_abort=False,
                        last_event='response.completed', foreign_status=404,
                        postflight=dict(sources_unchanged=True, owned_processes_gone=True,
                                        ports_free=True, lock_released=True))
        common = dict(synthetic_fixture=True, acceptance='ACCEPT_' + status[5:],
                      source_head=read(engine/'acceptance.json')['source_commit'],
                      manifest_sha256=pin, engine_binary_sha256=sha(engine/'q4t'))
        decision = temp/(role + '.synthetic-decision.json')
        decision.write_bytes(encode(dict(common, status=status, actual_business=business)))
        release = temp/(role + '.synthetic-release.json')
        release.write_bytes(encode(dict(
            common, acceptance_record=str(decision), acceptance_sha256=sha(decision),
            version=1, profile=read(package/'manifest.json')['profile'],
            engine_release_sha256=sha(engine/'q4t.release.json'), recovery_accepted=True,
            package=str(package), service_id=sid,
            state=str(temp/'synthetic-state'))))
        release_args.extend([release, sha(release)])
        options.extend([prefix+'package', package, prefix+'manifest-sha256', pin,
                        prefix+'release', release, prefix+'release-sha256', sha(release)])

    return release_args, options


def trial(exe, matrix, old, pair, temp):
    state = Path('build/service-native-state')
    roots = [old / role / 'bundle' for role in ('primary', 'fallback')]
    roots.extend(pair / role for role in ('primary', 'fallback'))
    pins = [sha(p / 'manifest.json') for p in roots]
    assert len(set(pins)) == 4
    assert not os.path.lexists('/etc/q4t')
    assert read(state/'ledger.json')['state']['desired'] == 'STOPPED'
    assert read(state/'service-publication/policy.json')['state']['policy']['revision'] == 796
    files = [state/k/'policy.json' for k in
             ('profile-selection', 'client-access', 'client-limits')]
    before = [p.read_bytes() for p in files]
    body = encode({p.parent.name: json.loads(b)['state']['policy']
                   for p, b in zip(files, before, strict=True)})
    model = read(roots[2]/'engine/manifest.json')['model_dir']
    packages = [x for row in zip(roots, pins, strict=True) for x in row]
    base = [matrix, model, *packages]
    subprocess.run(base, input=body, env={'PATH': '/nonexistent'},
                   check=True, timeout=90)
    ns = os.readlink('/proc/self/ns/mnt')
    admin = ['/usr/bin/sudo', '-n', '/usr/bin/unshare', '--mount',
             '--propagation', 'private', '--', '/bin/sh', '-ec', ISOLATE,
             'fixture', ns, str(os.getuid()), str(os.getgid()), *pins[2:]]
    release_args, options = fixtures(roots, pins, temp, model,
                                     '56ea5313-4751-4870-8641-e7740ecf4ff0')

    def propose(extra, *, fail=False, args=options):
        run = subprocess.run([exe, 'service', 'qualify-release', *args, *extra],
                             capture_output=True, env={'PATH': '/nonexistent'}, timeout=90)
        if fail:
            assert run.returncode == 1 and not run.stdout and run.stderr
            return
        assert not run.returncode and not run.stderr, run.stderr[:120]
        assert b'/home/' not in run.stdout and b'api_key' not in run.stdout
        return run.stdout

    prepare = ['--prepare-approval', 'rev796']
    normal = json.loads(propose([]))
    assert normal['deployment_authorized'] is normal['model_actions'] is False
    proposal = propose(prepare)
    doc = json.loads(proposal)
    assert encode(doc) == proposal
    assert doc['pair_sha256'] == normal['pair_sha256']
    assert doc['qualification'] == normal['qualification']
    assert doc['stopped_v28'] == pins[:2]
    assert doc['releases'] == dict(primary=release_args[1], fallback=release_args[3])
    isolated = propose(['--prepare-approval', 'none'])
    assert isolated == encode(dict(doc, stopped_v28=[]))
    propose(['--prepare-approval', 'any'], fail=True)
    propose([*prepare, *prepare], fail=True)
    for key, value in [('env_abort', True), ('foreign_status', 200),
                       ('stored_matches', False), ('model_requests', 1)]:
        altered = read(release_args[0])
        invalid = read(Path(altered['acceptance_record']))
        invalid['actual_business'][key] = value
        decision = temp/'invalid-decision.json'
        decision.write_bytes(encode(invalid))
        release = temp/'invalid-release.json'
        release.write_bytes(encode(dict(altered, acceptance_record=str(decision),
                                        acceptance_sha256=sha(decision))))
        options2 = list(options)
        options2[options.index('--release')+1] = release
        options2[options.index('--release-sha256')+1] = sha(release)
        propose(prepare, fail=True, args=options2)
    print('PASS proposals and 6 CLI refusals', flush=True)

    def run(cmd, data=proposal, mode='normal', peer=None, *, success=False):
        other = data if peer is None else peer
        result = subprocess.run([*admin, mode, data, other, *cmd], input=body,
                                capture_output=True, timeout=120)
        assert not os.path.lexists('/etc/q4t') and ns == os.readlink('/proc/self/ns/mnt')
        if success:
            assert result.returncode == 0 and not result.stderr, result.stderr[:190]
            print(result.stdout.decode(), end='', flush=True)
        else:
            assert result.returncode == 1 and result.stderr.startswith((
                b'native release requires administrator approval',
                b'invalid managed registration', b'managed registration identity changed',
                b'managed version binding changed')), result.stderr[:190]

    run([*base, *release_args], success=True)
    probe = [matrix, '--probe', pins[2], pins[0]]
    run([matrix, '--probe', pins[3], ''], isolated, success=True)
    for mode in ('missing', 'writable', 'owner', 'parent', 'directory', 'link', 'extra'):
        run(probe, mode=mode)
    run(probe, peer=isolated)
    run(probe, isolated)
    run([matrix, '--probe', pins[2], 'f'*64])
    for data in [b'\n'+proposal, proposal[:-1], b'{' + proposal[1:10],
                 b'{"format":"duplicate",'+proposal[1:], b' '*8193,
                 encode(dict(doc, stopped_v28=['0'*64])),
                 encode(dict(doc, stopped_v28=[pins[0], pins[0]])),
                 encode(dict(doc, pair_sha256='f'*64)), encode(dict(doc, extra=True))]:
        run(probe, data)
    bad = deepcopy(doc)
    bad['qualification']['reverse']['payloads']['primary']['binding_sha256'] = '0'*64
    bad['pair_sha256'] = hashlib.sha256(encode(bad['qualification'])[:-1]).hexdigest()
    run(probe, encode(bad))
    print('PASS 20 isolated approval refusals', flush=True)
    assert before == [p.read_bytes() for p in files]
    assert pins == [sha(p / 'manifest.json') for p in roots]


if __name__ == '__main__':
    if sys.argv[1:2] != ['--private-etc']:
        raise SystemExit('Require --private-etc')
    os.umask(0o077)
    exe, matrix, old, pair, work = map(lambda name: Path(name).resolve(), sys.argv[2:])
    assert work.is_relative_to(Path.cwd()/'.q4t-work')
    with tempfile.TemporaryDirectory(dir=work, prefix='synthetic-') as name:
        trial(exe, matrix, old, pair, Path(name))
