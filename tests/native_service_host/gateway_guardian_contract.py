"""Exercise the new gateway actor under the compiled v28 Guardian on a private CPU lease."""
from contextlib import ExitStack
import fcntl
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gateway_role_contract import ALPHA, BETA, Case, Model, policies, sha
from tools.serve_recovery import control, journal, store
from tools.serve_service import package

TOOLS = HERE.parents[1] / 'tools/serve_recovery'


def controller(file):
    """CPU stand-in for the model controller behind the original exec gate."""
    plan = json.loads(file.read_bytes())
    channel = control.ControllerChannel()
    channel.event('ready')
    proof = dict(cleanup_complete=True, identity_valid=True, resources_safe=True,
                 lease_continuous=True, device_usable=True)
    reply = channel.transact('authorize', dict(role='model', proof=proof))
    assert reply['ok'] and reply['result']['allowed']
    grant = reply['result']['grant']
    lease = int(os.environ['Q4T_LEASE_FD'])

    def spawn(cmd, **options):
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with parent, child:
            process = subprocess.Popen([
                sys.executable, '-IB', str(TOOLS/'child.py'), '--fd', str(child.fileno()),
                '--parent-pid', str(os.getpid()), '--parent-start',
                str(journal.process_start(os.getpid())), '--lease-fd', str(lease),
                '--lease-path', os.environ['Q4T_LEASE_PATH'],
                '--controller-generation', str(channel.generation), '--', *cmd],
                pass_fds=(child.fileno(), lease), start_new_session=True, **options)
            child.close()
            parent.settimeout(3)
            owner = journal.receive(parent)
            assert owner.pop('version') == 1 and owner['pid'] == process.pid
            assert channel.transact('spawned', dict(role='model', ticket=grant['ticket'],
                                                    owner=owner))['ok']
            journal.send(parent, dict(version=1, ticket=grant['ticket'],
                                     controller_generation=channel.generation,
                                     model_generation=grant['generation']))
            return process

    p = plan['policy']
    owner = SimpleNamespace(
        plan=plan, config=policies()[1], id=channel.service_id,
        ports=[p['listen_port'], p['upstream_port'], p['upstream_operations_port']])
    model = Model(owner, grant['generation'], 'primary', sha(grant['ticket'].encode()), spawn=spawn)
    assert channel.transact('bind', dict(role='model', ticket=grant['ticket'],
                                        binding=model.row['binding']))['ok']
    assert channel.transact('ready', dict(role='model', ticket=grant['ticket'],
                                         verified=True))['ok']
    while model.proc.poll() is None:
        channel.event('heartbeat')
        time.sleep(.08)
    raise AssertionError('test model exited')


def exercise(compat, actor, ingress, tmp):
    with tempfile.TemporaryDirectory(dir=tmp) as directory, ExitStack() as cleanup:
        case = Case(actor, ingress, Path(directory), cleanup, synthetic_root=False)
        with store.Store(case.root, case.id, initialize=True) as writer:
            writer.require_service_contract()
        lease = case.root / 'cpu-only.lock'
        handle = cleanup.enter_context(lease.open('xb+'))
        os.fchmod(handle.fileno(), 0o600)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        package.save(case.file, case.plan)
        config = dict(
            version=1, directory=str(case.root), service_id=case.id,
            python=sys.executable, journal=str(TOOLS / 'journal.py'),
            controller=[sys.executable, '-IBu', str(Path(__file__).resolve()),
                        '--controller', str(case.file)],
            gateway=[str(actor), '--managed-gateway', sha(compat.read_bytes()),
                     sha(case.file.read_bytes()), '--config', str(case.file)],
            lease_path=str(lease), lease_fd=handle.fileno(), quota_enforced=False,
            resource_mode='process', require_hard_memory_limit=False,
            term_ms=2500, kill_ms=1500, heartbeat_ms=5000, critical_memory_mib=64,
            launch=dict(mode='foreground', parent_pid=os.getpid(), startup_fd=0,
                        parent_start_ticks=journal.process_start(os.getpid()), timeout_ms=30000))
        file = case.run / 'guardian.json'
        package.save(file, config)
        proc = subprocess.Popen([compat, '--config', file, '--activate'],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, pass_fds=(handle.fileno(),),
                                env=dict(PATH='/nonexistent', LANG='C.UTF-8'))
        handle.close()

        def ready(generation):
            end = time.monotonic()+16
            row = {}
            while time.monotonic() < end and proc.poll() is None:
                try:
                    row = control.request(case.id, 'status', timeout=.5)
                    if row['business_ready'] and row['gateway_generation'] == generation:
                        assert row['gateway_bound_model'] == row['model_generation'] == 1
                        return row
                except OSError:
                    pass
                time.sleep(.05)
            raise AssertionError(('registration timeout', proc.poll(), row.get('state'),
                                  row.get('gateway_binding_reason'), row.get('failure')))

        def request(key, code):
            conn = http.client.HTTPConnection('127.0.0.1', case.ports[0], timeout=4)
            try:
                conn.request('POST', '/v1/chat/completions', '{}',
                             {'Authorization': 'Bearer '+key})
                reply = conn.getresponse()
                raw = reply.read()
                assert reply.status == code, (reply.status, code)
                if code == 200:
                    assert json.loads(raw)['generation'] == 1
            finally:
                conn.close()

        try:
            first = ready(1)
            case.serial = 1
            request(ALPHA, 200)
            case.rotate([])
            request(ALPHA, 401)
            request(BETA, 200)
            pid = first['gateway_pid']
            fd = os.pidfd_open(pid)
            try:
                assert journal.process_start(pid) == first['gateway_start_ticks']
                assert Path(f'/proc/{pid}/exe').resolve() == actor
                parent = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1]
                assert int(parent) == proc.pid
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            finally:
                os.close(fd)
            second = ready(2)
            assert first['gateway_pid'] != second['gateway_pid']
            for key in ('guardian_pid', 'controller_pid', 'model_pid', 'model_start_ticks'):
                assert first[key] == second[key]
            request(ALPHA, 401)
            request(BETA, 200)
            control.request(case.id, 'stop', timeout=9)
            assert proc.wait(timeout=10) == 0
            with lease.open('rb') as probe:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = json.loads((case.root / store.STATE).read_bytes())['state']
            assert state['desired'] == 'STOPPED' and not any(state['active'].values())
            print('PASS real compatibility Guardian, 2 gateway generations, 1 CPU model, 5 HTTP, STOPPED and lease free')
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=12)
            output = proc.stdout.read()
            proc.stdout.close()
            if output:
                # The actor uses generated input. Never print the raw channel.
                print('fixture output bytes', len(output), 'assertions', output.count(b'AssertionError'))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    if sys.argv[1] == '--controller':
        controller(Path(sys.argv[2]))
    else:
        exercise(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
