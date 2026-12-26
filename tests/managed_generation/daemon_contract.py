"""Thor L2 only. Hold one inherited exclusive lease across both private daemons."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from types import SimpleNamespace

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from domain_contract import inspect, wait_for
from owner_contract import ROOT, control, exchange, install, read, store, usage_policy
from previous_boot import ledger, transact


def run(exe, package, digest, work, mode):
    assert mode in ('negative', 'timeout', 'bound', 'lost')
    assert os.geteuid() and work.is_relative_to(ROOT/'.q4t-work')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    root = work/'state'
    sid, model = install(root, package, digest)
    manifest = read(package/'manifest.json')
    gateway = read(package/'gateway-policy.json')
    assert gateway['listen_host'] == '127.0.0.1' and not manifest['tls']
    guardian = exe.with_name('q4t-guardian')
    lease = Path(manifest['lock_path'])
    env = {'PATH': '/nonexistent', 'LANG': 'C.UTF-8'}
    identity = ['--state', root, '--package', package, '--manifest-sha256', digest]
    service = ['--service-id', sid]
    directory = Path('/run')/('q4t-daemon-test-' + sid)
    common = ['--directory', directory, *service]
    start = ['--model-dir', model, '--lease', lease,
             '--expected-revision', '0', '--expected-outer-revision', '1']

    def command(args, **options):
        return subprocess.run(args, env=options.pop('env', env),
                              stdin=options.pop('stdin', subprocess.DEVNULL),
                              timeout=options.pop('timeout', 65), capture_output=True, **options)

    def cli(op):
        result = command([exe, 'service', op, *identity, *service])
        assert result.returncode == 0 and not result.stderr, (op, result.returncode)
        return json.loads(result.stdout)

    def admin(op, *args):
        result = command(['/usr/bin/sudo', '-n', exe.with_name('q4t-resource-control'),
                          op, *common, *args])
        assert result.returncode == 0, (op, result.stderr[:160])
        return json.loads(result.stdout)

    before = cli('managed-status')
    assert before['state'] == 'STOPPED' and before['charged_total'] == 0
    report = dict(approved=digest, mode=mode)
    if mode == 'negative':
        cases = [
            ('managed-status', ['--daemon']),
            ('managed-stop', ['--daemon']),
            ('managed-replay', ['--daemon']),
            ('managed-reconcile', ['--daemon', *start[4:]]),
            ('managed-run', ['--daemon', '--daemon', *start]),
            ('managed-run', ['--startup-timeout-ms', '10', *start]),
            ('managed-run', ['--daemon', '--startup-timeout-ms', '0', *start]),
            ('managed-resume', ['--daemon', '--startup-timeout-ms', '600001', *start]),
            ('managed-resume', ['--daemon', '--startup-timeout-ms', '-1', *start]),
            ('managed-run', ['--daemon', '--startup-timeout-ms', '2',
                             '--startup-timeout-ms', '3', *start])]
        for op, extra in cases:
            result = command([exe, 'service', op, *extra, *identity, *service])
            assert result.returncode in (1, 2) and cli('managed-status') == before
        return dict(report, rejections=len(cases), unchanged=True)
    # Reparent the daemon to this isolated test driver. This also keeps all
    # model work inside the development lease's observable descendants.
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    assert fd >= 3 and os.path.samefile(f'/proc/self/fd/{fd}', lease)
    if mode == 'lost':
        # A vanished waiting client has no authority over the detached owner.
        with socket.socket() as hold:
            hold.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            hold.bind(('127.0.0.1', gateway['upstream_port']))
            hold.listen(1)
            with subprocess.Popen(
                    [exe, 'service', 'managed-run', '--daemon', *identity, *service, *start],
                    env=dict(env, Q4T_MANAGED_LEASE_FD=str(fd)), pass_fds=(fd,),
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE) as client:
                def warming():
                    assert client.poll() is None
                    try:
                        row = control.request(sid, 'status', timeout=.8)
                    except OSError:
                        return None
                    if row['controller_ready'] and row['gateway_pid']:
                        return row

                try:
                    original = wait_for(warming, 18)
                    owner = original['outer_owner_pid']
                    assert owner > 1 and owner != client.pid and os.getsid(owner) == owner
                    assert Path(f'/proc/{client.pid}/exe').samefile(guardian)
                    client.kill()
                    assert client.wait(timeout=5) == -signal.SIGKILL
                    live = cli('managed-status')
                    assert live['owner_pid'] == owner and not live['business_ready']
                    after = control.request(sid, 'status', timeout=.8)
                    for key in ('guardian_pid', 'controller_pid', 'gateway_pid', 'outer_owner_pid'):
                        assert after[key] == original[key]
                    assert not after['model_generation']
                finally:
                    end = cli('managed-stop')
                assert end['stop_durable'] and end['cleanup_confirmed'] and end['charged_total'] == 1
                assert os.waitpid(owner, 0) == (owner, 0)
                return dict(report, model_starts=0, same_roles=True, stopped=True,
                            charged=1, reaped=True)
    bound = mode == 'bound'
    group = None
    owner = None
    finished = False
    if bound:
        assert not directory.exists()
        public = admin('init', '--runtime-uid', str(os.getuid()), '--runtime-gid', str(os.getgid()),
                       '--memory-high-mib', '117760', '--memory-max-mib', '122880',
                       '--tasks-max', '1024')
        group = Path(public['record']['root'])
    try:
        if bound:
            binding = dict(directory=str(directory), publication=public)
            # sudo closes extra fds. Transport only the existing test lease.
            args = ['/usr/bin/sudo', '-n', '/bin/sh', '-c',
                    'exec 3<&0 </dev/null; export Q4T_MANAGED_LEASE_FD=3; exec "$@"',
                    'lease', exe.with_name('q4t-resource-enter'), 'managed-run', '--daemon',
                    '--startup-timeout-ms', '140000', *common,
                    '--binding-sha256', ledger.digest(binding), *identity, *start]
            receipt = command(args, stdin=fd, timeout=150)
        else:
            def resume(wait_ms):
                return command([exe, 'service', 'managed-resume', '--daemon',
                                '--startup-timeout-ms', str(wait_ms), *identity, *service, *start],
                               pass_fds=(fd,), env=dict(env, Q4T_MANAGED_LEASE_FD=str(fd)))

            assert resume(5000).returncode == 1
            assert wait_for(lambda: cli('managed-status') == before, 5)
            with store.Store(root, sid) as writer:
                transact(writer, 'desired', state='RUNNING')
            start[5] = str(cli('managed-status')['revision'])
            receipt = resume(1)
            with (root/'outer-runtime.lock').open('rb') as held:
                try:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    report['runtime_held_at_timeout'] = True
                else:
                    raise AssertionError('offline operation possible after timeout')
        assert receipt.returncode == (0 if bound else 1), (mode, receipt.returncode,
                                                           receipt.stderr[:160])
        assert not receipt.stderr and sid.encode() not in receipt.stdout
        answer = json.loads(receipt.stdout)
        print('receipt', mode, answer['state'], flush=True)

        def ready():
            nonlocal owner
            try:
                row = control.request(sid, 'status', timeout=.7)
            except OSError:
                return None
            if owner is None:
                owner = row['outer_owner_pid']
            assert owner > 1 and row['outer_owner_pid'] == owner
            assert row['model_generation'] <= 1 and not row['recovery_frozen']
            if row['business_ready'] and row['state'] == 'READY' and not row['outer_owner_lost']:
                return row

        current = wait_for(ready, 160)
        expected = dict(daemon_start=True, startup_confirmed=bound, business_ready=bound,
                        owner_pid=owner if bound else 0,
                        startup_receipt='READY' if bound else 'UNKNOWN',
                        state='READY' if bound else 'UNKNOWN')
        assert answer == expected
        base = Path('/proc')/str(owner)
        assert os.getsid(owner) == owner and (base/'exe').samefile(guardian)
        assert all((base/'fd'/str(i)).samefile('/dev/null') for i in range(3))
        assert not os.waitpid(owner, os.WNOHANG)[0]
        if bound:
            for role in ('outer_owner', 'guardian', 'controller', 'gateway', 'journal', 'model'):
                leaf = 'outer' if role == 'outer_owner' else 'service'
                inspect(current[role+'_pid'], package/'engine/q4t' if role == 'model' else guardian,
                        group.name+'/'+leaf)
            pending = read(root/'outer-recovery/policy.json')['state']['policy']['pending']
            assert pending['resource'] == binding
        live = wait_for(lambda: (row if (row := cli('managed-status'))['business_ready'] else None), 4)
        assert live['owner_pid'] == owner and live['state'] == 'READY'
        case = SimpleNamespace(c=SimpleNamespace(ports=[gateway['listen_port']]))
        chat = exchange(case, gateway['clients'][0]['api_key'], 200, chat=True)
        print('Chat', chat, flush=True)
        end = cli('managed-stop')
        assert end['stop_durable'] and end['cleanup_confirmed'] and end['charged_total'] == 1
        assert end['state'] == 'STOPPED'
        assert os.waitpid(owner, 0) == (owner, 0)
        finished = True
        assert not list(root.glob('managed-*'))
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
        report.update(chats=[chat], receipt=answer['startup_receipt'], ready_after_return=True,
                      daemon_session=True, stdio_null=True, binding_checked=bound,
                      stopped=True, reaped=True, charged=1, locks_released=4,
                      port_closed=True, usage_sealed=True)
    finally:
        if not finished:
            cli('managed-stop')
            if owner:
                os.waitpid(owner, 0)
        if group:
            wait_for(lambda: all('populated 0' in (group/n/'cgroup.events').read_text().splitlines()
                                 for n in ('service', 'outer')), 6)
            removed = admin('remove')
            assert removed['history_retained'] and removed['removed'] and not group.exists()
            report['removed'] = True
    return report


if __name__ == '__main__':
    def stop(*_):
        raise TimeoutError('daemon contract deadline')

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(270)
    binary, package, digest, directory, mode = sys.argv[1:]
    work = Path(directory).resolve()
    report = run(Path(binary).resolve(), Path(package).resolve(), digest, work, mode)
    (work/'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PASS daemon', mode)
