"""Manual L2 on a disposable cgroup. Requires the exclusive Thor test lease."""
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from owner_contract import ROOT, control, exchange, install, read, usage_policy
from tools.serve_recovery import ledger, runtime_identity


def wait_for(probe, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(.15)
    raise AssertionError('domain deadline')


def inspect(pid, binary, leaf):
    loc = Path('/proc')/str(pid)
    assert (loc/'exe').samefile(binary)
    assert (loc/'cgroup').read_text() == '0::/' + leaf + '\n'
    fields = {k: v.split() for k, v in
              (line.split(':', 1) for line in (loc/'status').read_text().splitlines())}
    assert fields['NoNewPrivs'] == ['1']
    assert list(map(int, fields['Uid'])) == [os.getuid()] * 4
    assert list(map(int, fields['Gid'])) == [os.getgid()] * 4
    assert sorted(map(int, fields['Groups'])) == runtime_identity.groups(os.getuid(), os.getgid())
    for field in ('CapPrm', 'CapEff', 'CapInh', 'CapAmb'):
        assert not int(fields[field][0], 16)
    assert b'libpython' not in (loc/'maps').read_bytes()


def run(exe, package, digest, work, mode):
    assert mode in ('run', 'resume', 'recover')
    resume = mode != 'run'
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    root = work/'state'
    service, model = install(root, package, digest)
    manifest = read(package/'manifest.json')
    lease = Path(manifest['lock_path'])
    inherited = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    assert inherited >= 3 and os.path.samefile(f'/proc/self/fd/{inherited}', lease)
    gateway = read(package/'gateway-policy.json')
    assert gateway['listen_host'] == '127.0.0.1' and not manifest['tls']
    case = SimpleNamespace(c=SimpleNamespace(ports=[gateway['listen_port']]))
    entry = exe.with_name('q4t-resource-enter')
    guardian = exe.with_name('q4t-guardian')
    admin = exe.with_name('q4t-resource-control')
    directory = Path('/run')/('q4t-managed-test-' + service)
    assert not directory.exists()
    env = {'PATH': '/nonexistent', 'LANG': 'C.UTF-8'}
    common = ['--directory', directory, '--service-id', service]
    identity = ['--state', root, '--service-id', service, '--package', package,
                '--manifest-sha256', digest]

    def command(args, deny=False, fd=False):
        result = subprocess.run(args, stdin=inherited if fd else subprocess.DEVNULL,
                                timeout=68, capture_output=True, env=env)
        if deny:
            assert result.returncode in (1, 2) and not result.stdout, args[1]
            return result.stderr
        assert result.returncode == 0, (args[1], result.returncode, result.stderr[-160:])
        return json.loads(result.stdout)

    def manage(name, *args, deny=False):
        return command(['/usr/bin/sudo', '-n', admin, name, *common, *args], deny)

    def cli(op):
        return command([exe, 'service', op, *identity])

    def active():
        assert proc.poll() is None, ('owner exited', proc.returncode)
        try:
            current = control.request(service, 'status', timeout=.8)
        except OSError:
            return {}
        assert current['model_generation'] <= 1
        vector = (current['state'], current['model_generation'],
                  (current.get('controller_health') or {}).get('reason'))
        if vector != report.get('last'):
            print('status', vector, flush=True)
            report['last'] = vector
        return current

    def ready():
        row = active()
        if row.get('business_ready') and row['state'] == 'READY':
            return row

    def degraded():
        row = active()
        if (row.get('business_ready') and row['state'] == 'READY_DEGRADED' and
                row['controller_health']['reason'] == 'resource_observation_unavailable'):
            return row

    def check(row):
        assert row['gateway_bound_model'] == 1 and not row['outer_owner_lost']
        assert row['outer_heartbeat_age_ms'] is not None
        current = {}
        for name in ('outer_owner', 'guardian', 'controller', 'gateway', 'journal', 'model'):
            pid = row[name+'_pid']
            leaf = 'outer' if name == 'outer_owner' else 'service'
            inspect(pid, package/'engine/q4t' if name == 'model' else guardian,
                    group.name+'/'+leaf)
            current[name] = pid
        # The outer observer samples the Guardian twice per second. Pin both
        # identities while waiting for the same ready state on both sockets.
        def published():
            live = cli('managed-status')
            assert live['owner_pid'] == current['outer_owner']
            assert live['live_control'] and not live['stop_requested']
            return live['business_ready'] and live['state'] == row['state']

        wait_for(published, 3)
        observed = active()
        assert observed['business_ready'] and observed['state'] == row['state']
        assert all(observed[key+'_pid'] == pid for key, pid in current.items())
        pending = read(root/'outer-recovery/policy.json')['state']['policy']['pending']
        assert pending['resource'] == binding
        assert pending['owner']['pid'] == current['guardian']
        assert pending['custody']['supervisor']['pid'] == current['outer_owner']
        report['chats'].append(exchange(case, gateway['clients'][0]['api_key'], 200, chat=True))
        return current

    def empty():
        return all('populated 0' in (group/n/'cgroup.events').read_text().splitlines()
                   for n in ('service', 'outer'))

    report = dict(approved=digest, mode=mode, chats=[], rejected=[])
    before = cli('managed-status')
    assert before['state'] == 'STOPPED' and before['charged_total'] == 0
    public = manage('init', '--runtime-uid', str(os.getuid()), '--runtime-gid', str(os.getgid()),
                    '--memory-high-mib', '117760', '--memory-max-mib', '122880',
                    '--tasks-max', '1024')
    group = Path(public['record']['root'])
    binding = dict(directory=str(directory), publication=public)
    pin = ledger.digest(binding)
    proc = None
    try:
        assert empty()
        # Test transport only. sudo closes extra descriptors. Keep the already
        # locked file description on stdin and duplicate it before self-entry.
        bridge = ['/usr/bin/sudo', '-n', '/bin/sh', '-c',
                  'exec 3<&0 </dev/null; export Q4T_MANAGED_LEASE_FD=3; exec "$@"',
                  'lease', entry]
        config = [*common, '--binding-sha256', pin, '--state', root, '--package', package,
                  '--manifest-sha256', digest, '--model-dir', model, '--lease', lease,
                  '--expected-revision', '0', '--expected-outer-revision', '1']
        other = list(config)
        other[5] = ('f' if pin[0] != 'f' else 'a') + pin[1:]
        for label, args in [('wrong_digest', ['managed-run', *other]),
                            ('missing_binding', ['managed-run', *config[2:]]),
                            ('stopped_resume', ['managed-resume', *config])]:
            command([*bridge, *args], deny=True, fd=True)
            assert cli('managed-status') == before
            wait_for(empty, 5)
            report['rejected'].append(label)
        # Even a valid public digest cannot substitute for kernel membership.
        bad = subprocess.run(
            [exe, 'service', 'managed-run', *identity, *config[12:],
             '--resource-directory', directory, '--resource-binding-sha256', pin],
            stdin=subprocess.DEVNULL, pass_fds=(inherited,), capture_output=True,
            env=dict(env, Q4T_MANAGED_LEASE_FD=str(inherited)), timeout=10)
        assert bad.returncode == 1 and cli('managed-status') == before
        report['rejected'].append('outside_outer')
        print('verified refusals', flush=True)
        if resume:
            from previous_boot import history
            if mode == 'recover':
                history(root, service, digest, 'same-empty', domain=binding)
            else:
                history(root, service, digest, 'idle')
            current = cli('managed-status')
            assert current['desired'] == 'RUNNING' and current['charged_total'] == 1
            config[-3] = str(current['revision'])
            config[-1] = str(current['outer_revision'])
        start = time.monotonic()
        with (work/'service.log').open('xb') as log:
            op = 'managed-resume' if resume else 'managed-run'
            proc = subprocess.Popen([*bridge, op, *config], stdin=inherited,
                                    env=env, stdout=log, stderr=log)
        first = check(wait_for(ready, 160))
        if resume:
            assert time.monotonic() - start >= 30
            a, b = read(root/'outer-recovery/policy.json')['state']['policy']['starts']
            assert b['serial'] == 2 and a['serial'] == 1
            assert b['at'] - a['at'] >= 30_000_000_000
            report['cooldown_ns'] = b['at'] - a['at']
            report['cooldown'] = True
        else:
            assert b'waiting for empty' in manage('remove', deny=True)
            assert manage('status')['phase'] == 'revoking'
            command([*bridge, 'managed-run', *config], deny=True, fd=True)
            report['rejected'].append('revoked')
            assert first == check(wait_for(degraded, 15))
        report.update(same_roles=sorted(first), binding_recorded=True,
                      service_retained=True, privileges_dropped=True)
        end = cli('managed-stop')
        assert proc.wait(timeout=10) == 0
        assert end['stop_durable'] and end['cleanup_confirmed']
        assert end['state'] == 'STOPPED' and end['charged_total'] == 1 + int(resume)
        assert not any(read(root/'ledger.json')['state']['active'].values())
        assert read(root/'outer-recovery/policy.json')['state']['policy']['pending'] is None
        usage = usage_policy.describe(read(root/'client-usage/policy.json')['state']['policy'])
        assert usage['sealed'] and usage['generation'] == 1
        for name in ('guardian', 'outer-runtime', 'deployment', 'writer'):
            with (root/(name+'.lock')).open('r+b') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with socket.socket() as sock:
            sock.settimeout(1)
            assert sock.connect_ex(('127.0.0.1', gateway['listen_port'])) != 0
        report.update(usage_sealed=True, locks_released=4, charged=end['charged_total'],
                      stopped=True, port_closed=True)
    finally:
        if proc and proc.poll() is None:
            try:
                cli('managed-stop')
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=65)
        wait_for(empty, 5)
        removed = manage('remove')
        assert removed['history_retained'] and removed['removed'] and not group.exists()
        report['removed'] = True
        print('removed empty test domain', flush=True)
    return report


if __name__ == '__main__':
    def stop(*_):
        raise TimeoutError('manual domain check interrupted')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(330)
    binary, package, digest, directory, mode = sys.argv[1:]
    work = Path(directory).resolve()
    report = run(Path(binary).resolve(), Path(package).resolve(), digest, work, mode)
    (work/'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PASS bound managed service and revocation')
