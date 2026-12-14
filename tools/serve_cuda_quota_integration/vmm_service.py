"""Exercise a single disposable import client alongside an already running q4t.

This is a lease-bound diagnostic. Only the fixed-size test producer supplies
storage. The model never receives a handle or loads the diagnostic code.
"""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from tools.serve_cuda_quota_integration import vmm_import as probe
from tools.serve_recovery import resource_kernel
from tools.serve_service import owned_mps


def validate(plan, ready, owner, consumer):
    """Check the denial point, held credit and recovery of this client's quota."""
    quota = int(ready.split()[3])
    probe.require(16 << 20 <= quota < 128 << 20, 'unexpected importer quota')
    if plan == 'small':
        held = quota - (16 << 20)
        expected = f'sample 16777216 access 0 Y {quota} {held} {held} {held} {quota}'
        original = 'sample 16777216 access 0 Y '
    elif plan == 'guard':
        expected = f'discard 134217728 {quota} {quota}'
        original = 'sample 134217728 access 0 N '
    elif plan == 'refuse':
        expected = f'sample 134217728 import 2 N {quota} {quota} {quota} {quota} {quota}'
        original = 'sample 134217728 access 0 N '
    else:
        raise ValueError('unknown import probe')
    probe.require(consumer == expected and owner.startswith(original), 'import evidence differs')


def require_members(scope, pids):
    scope.check()
    location = '0::/' + str((scope.root / 'service').relative_to(resource_kernel.CGROUP))
    for pid in pids:
        probe.require(Path('/proc', str(pid), 'cgroup').read_text().strip() == location,
                      'unexpected service membership')


def checkpoint(owner, label, observe):
    # The separate direct context survives consumer exit. Compare at the same
    # point in each cohort, with the private server and model still alive.
    start = time.monotonic()
    time.sleep(1.5)
    owner.stdin.write(b'P')
    line = probe.line_from(owner).split()
    probe.require(len(line) == 2 and line[0] == 'free', 'missing direct observation')
    available = int(line[1])
    free = int(Path('/proc/meminfo').read_text().split('MemFree:')[1].split()[0]) * 1024
    row = dict(label=label, begin=start, end=time.monotonic(),
               direct_free=available, host_free=free)
    row['health'] = observe()
    return row


def single(*, plan, binary, lease, scope, enter, join, pipe, server, model, out,
           observe, while_held):
    probe.require(plan in ('refuse', 'guard', 'small'), 'unexpected import plan')
    probe.check_lease(lease)
    private = owned_mps.private_environment(pipe)
    expected = str(model.pid)

    def check_server(pids):
        probe.require(model.poll() is None, 'model exited')
        probe.require(owned_mps.admin(private, 'get_server_list') == str(server),
                      'MPS server changed')
        members = owned_mps.admin(private, f'get_client_list {server}').split()
        probe.require(sorted(members) == sorted(pids), 'private client membership changed')
        probe.require(owned_mps.admin(private, f'get_device_pinned_mem_limit {server} 0')
                      == '256M', 'different client quota')
        require_members(scope, [server, *map(int, pids)])
        return members

    result = dict(plan=plan, before=check_server([expected]), clients={}, checkpoints=[])
    base = dict(PATH=os.defpath, LC_ALL='C', CUDA_VISIBLE_DEVICES='0')
    processes = {}
    with tempfile.TemporaryDirectory(prefix='q4t-direct-') as temp, ExitStack() as stack:
        try:
            direct = owned_mps.private_environment(temp)
            a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with a, b:
                for role, sock, overrides in [('owner', a, direct), ('consumer', b, private)]:
                    fd = sock.fileno()
                    err = stack.enter_context((out / f'{plan}-{role}.stderr').open('xb'))
                    proc = subprocess.Popen([*enter, binary, role, str(fd), plan],
                        pass_fds=(join, fd), env=dict(base, **overrides), bufsize=0,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
                    processes[role] = stack.enter_context(proc)
                    result['clients'][role] = dict(pid=proc.pid)
            for role, proc in processes.items():
                line = probe.line_from(proc)
                result['clients'][role]['ready'] = line
                probe.require(line.split()[:3] ==
                              ['ready', str(proc.pid), '1' if role == 'consumer' else '0'],
                              'wrong CUDA context')
            owner = processes['owner']
            consumer = processes['consumer']
            require_members(scope, [owner.pid])
            result['joined'] = check_server([expected, str(consumer.pid)])
            result['checkpoints'].append(checkpoint(owner, 'baseline', observe))
            for proc in processes.values():
                proc.stdin.write(b'G')
            for role, proc in processes.items():
                result['clients'][role]['reply'] = probe.line_from(proc)
            clients = result['clients']
            validate(plan, clients['consumer']['ready'],
                     clients['owner']['reply'], clients['consumer']['reply'])
            result['checkpoints'].append(checkpoint(owner, 'held', observe))
            result['business'] = while_held()
            check_server([expected, str(consumer.pid)])
            probe.finish(consumer, clients['consumer'])
            result['checkpoints'].append(checkpoint(owner, 'reaped', observe))
            result['after'] = check_server([expected])
            probe.finish(owner, clients['owner'])
        finally:
            for proc in processes.values():
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=4)
            probe.save(out / (plan + '.json'), result)
    probe.check_lease(lease)
    return result
