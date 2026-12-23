"""Run one native serve PID with a private, lease-bound NVIDIA MPS server."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import child, outer_tree

CONTROL = '/usr/bin/nvidia-cuda-mps-control'
OPTION = '--owned-cuda-mps-limit-mib'
NEXT_OPTION = '--owned-cuda-mps-next-client-limit-mib'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def selected_limit(command, option=OPTION):
    require(len(command) >= 4 and Path(command[0]).is_absolute() and
            command[1] == 'serve' and command.count(option) == 1,
            'expected one owned MPS limit on a native serve command')
    index = command.index(option) + 1
    require(index < len(command), 'missing owned MPS limit')
    value = command[index]
    require(re.fullmatch(r'[1-9][0-9]{0,6}', value) and int(value) <= 1048576,
            'invalid owned MPS limit')
    return int(value)


def confirms_limit(answer, selected):
    # The control utility floors GiB output (1025M and 2047M both print 1G).
    # Our private control received the exact MiB command, and the joined native
    # PID independently checks its exact per-client CUDA environment.
    return (answer == f'{selected}M' or
            (selected >= 1024 and answer == f'{selected // 1024}G'))


def admin(environment, command):
    reply = subprocess.run([CONTROL], env=environment, input=command+'\n',
                           encoding='ascii', stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=2, check=True)
    return reply.stdout.strip()


def private_environment(directory):
    return dict(CUDA_MPS_PIPE_DIRECTORY=directory, CUDA_MPS_LOG_DIRECTORY=directory)


@contextmanager
def bound_client(environment, daemon, model, limit):
    server = admin(environment, 'get_server_list')
    require(re.fullmatch(r'[1-9][0-9]*', server), 'expected one private MPS server')
    fd = os.pidfd_open(int(server))
    try:
        fields = Path('/proc', server, 'stat').read_text().rsplit(')', 1)[1].split()
        require(int(fields[1]) == daemon and
                os.path.basename(os.readlink(f'/proc/{server}/exe')) == 'nvidia-cuda-mps-server',
                'MPS server is outside the private control process')
        require(admin(environment, f'get_client_list {server}') == str(model),
                'model is not the sole private MPS client')
        require(confirms_limit(admin(environment, f'get_device_pinned_mem_limit {server} 0'), limit),
                'effective MPS server memory limit differs')
        yield server, fd
    finally:
        os.close(fd)


def limit_later_clients(environment, server, model, limit):
    # NVIDIA applies these values only to future clients. Cover both the
    # active server and its successor before allowing the first model to load.
    for setter, getter in (
            ('set_default_device_pinned_mem_limit', 'get_default_device_pinned_mem_limit'),
            (f'set_device_pinned_mem_limit {server}', f'get_device_pinned_mem_limit {server}')):
        require(not admin(environment, f'{setter} 0 {limit}M') and
                confirms_limit(admin(environment, f'{getter} 0'), limit),
                'later MPS client limit unconfirmed')
    require(admin(environment, 'get_server_list') == server and
            admin(environment, f'get_client_list {server}') == str(model),
            'private MPS client membership changed during admission')


def serve_owner(channel, parent, lease, limit, next_limit):
    # Bulk TERM of the service tree must allow the model to release its context.
    # A kernel pidfd, including after SIGKILL of the model, drives cleanup.
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    parent_fd = os.pidfd_open(parent)
    try:
        require(os.getppid() == parent, 'model disappeared before MPS startup')
        child.verify_lease(lease, os.readlink(f'/proc/self/fd/{lease}'))
        death = select.poll()
        death.register(parent_fd, select.POLLIN)
        with tempfile.TemporaryDirectory(prefix='q4t-mps-', dir='/tmp') as directory:
            environment = dict(PATH=os.defpath, LC_ALL='C', CUDA_VISIBLE_DEVICES='0',
                               **private_environment(directory))
            with outer_tree.Tree() as tree:
                try:
                    root = tree.launch([CONTROL, '-f'], env=environment, stdio=subprocess.DEVNULL)
                    pidfile = Path(directory, 'nvidia-cuda-mps-control.pid')
                    deadline = time.monotonic() + 6
                    while not (pidfile.exists() and pidfile.read_text().strip() == str(root['pid'])):
                        require(tree.poll() is None and not death.poll(0) and
                                time.monotonic() < deadline, 'private MPS startup failed')
                        time.sleep(.02)
                    require(not admin(environment, 'get_server_list'), 'private MPS already has a server')
                    require(not admin(environment, f'set_default_device_pinned_mem_limit 0 {limit}M') and
                            confirms_limit(admin(environment, 'get_default_device_pinned_mem_limit 0'), limit),
                            'private MPS default limit differs')
                    channel.sendall(('READY '+directory).encode())
                    channel.settimeout(30)
                    request = channel.recv(64)
                    limits = f'{limit} {next_limit}' if next_limit else str(limit)
                    require(request == f'BIND {limits}'.encode(), 'model did not request its selected limits')
                    with bound_client(environment, root['pid'], parent, limit) as (server, fd):
                        if next_limit:
                            limit_later_clients(environment, server, parent, next_limit)
                        reply = f'BOUND {limits}'.encode()
                        require(socket.send_fds(channel, [reply], [fd]) == len(reply),
                                'private MPS server handle handoff failed')
                    channel.close()
                    death.poll()
                finally:
                    if tree.root is not None:
                        # The private directory and verified foreground PID are the only
                        # admin target. Never send a global quit or signal a foreign PID.
                        if tree.poll() is None:
                            try:
                                admin(environment, 'quit')
                            except (OSError, subprocess.SubprocessError):
                                pass
                        while True:
                            try:
                                tree.drain(term_seconds=1, kill_seconds=4)
                                break
                            except TimeoutError:
                                # Retain the real lease while owned children survive.
                                time.sleep(1)
    finally:
        os.close(parent_fd)


def launch(command):
    limit = selected_limit(command)
    next_limit = selected_limit(command, NEXT_OPTION) if NEXT_OPTION in command else 0
    require(next_limit <= limit, 'later MPS client limit exceeds model limit')
    require(os.environ.get('CUDA_VISIBLE_DEVICES', '0') == '0',
            'private MPS requires the Thor device at ordinal zero')
    raw = os.environ.get('Q4T_LEASE_FD') or os.environ.get('Q4T_MANAGED_LEASE_FD')
    require(raw and raw.isdecimal(), 'owned MPS requires an inherited exclusive GPU lease')
    lease = int(raw)
    path = os.environ.get('Q4T_LEASE_PATH') or os.readlink(f'/proc/self/fd/{lease}')
    child.verify_lease(lease, path)
    local, remote = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with local, remote:
        worker = subprocess.Popen(
            [sys.executable, '-IB', __file__, '--owner', str(remote.fileno()),
             str(os.getpid()), str(lease), str(limit), str(next_limit)],
            pass_fds=(remote.fileno(), lease), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        remote.close()
        try:
            local.settimeout(15)
            ready = local.recv(256).decode('ascii')
            require(re.fullmatch(r'READY /tmp/q4t-mps-[a-z0-9_]+', ready),
                    ready or 'private MPS owner exited before startup')
            directory = ready.removeprefix('READY ')
            env = {k: v for k, v in os.environ.items() if not k.startswith('CUDA_MPS_')}
            env.update(private_environment(directory), CUDA_MPS_PINNED_DEVICE_MEM_LIMIT=f'0={limit}M',
                       Q4T_OWNED_MPS_FD=str(local.fileno()))
            local.set_inheritable(True)
            os.execve(command[0], command, env)
        finally:
            # Reached only on failure before exec. EOF tells the worker to drain.
            local.close()
            worker.wait(timeout=22)


def main(argv):
    if argv[:1] == ['--owner'] and len(argv) == 6:
        fd, parent, lease, limit, next_limit = map(int, argv[1:])
        with socket.socket(fileno=fd) as channel:
            try:
                serve_owner(channel, parent, lease, limit, next_limit)
            except Exception as error:
                try:
                    channel.sendall(('ERROR '+str(error))[:220].encode('ascii', 'replace'))
                except OSError:
                    pass
                raise
    else:
        require(argv[:1] == ['--'], 'expected -- before the native command')
        launch(argv[1:])


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'owned CUDA MPS startup rejected: {error}', file=sys.stderr)
        raise SystemExit(1)
