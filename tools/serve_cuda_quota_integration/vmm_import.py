"""Bounded VMM import diagnostic. No model, daemon installation or host lockdown."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope import gpu_exclusive
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_cuda_quota_integration.common import read, save, sha
from tools.serve_recovery import child, outer_tree
from tools.serve_service import owned_mps


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_lease(fd):
    lease = gpu_exclusive.common_lock()
    child.verify_lease(fd, lease)
    child.require_recovered(lease)


def snapshot(build, published):
    verify_registration(build, published)
    state = build / 'service-native-state'
    ledger = read(state / 'ledger.json')['state']
    require(ledger['desired'] == 'STOPPED' and not any(ledger['active'].values()),
            'registered service is not stopped')
    files = {str(p.relative_to(build)): sha(p) for p in state.rglob('*')
             if p.is_file() and (p == state / 'ledger.json' or
                 p.relative_to(state).parts[0].startswith(('client-', 'outer-recovery')))}
    require(len(files) == published['protected_files'], 'unexpected service state')
    return files


def controllers():
    found = []
    for entry in Path('/proc').glob('[0-9]*/comm'):
        try:
            if entry.read_text().strip().startswith('nvidia-cuda-mps'):
                found.append(int(entry.parent.name))
        except (FileNotFoundError, ProcessLookupError):
            pass
    return sorted(found)


def line_from(proc):
    require(select.select([proc.stdout], [], [], 8)[0], 'context deadline')
    line = proc.stdout.readline(512)
    require(line.endswith(b'\n'), 'missing probe observation')
    return line.decode('ascii').strip()


def checkpoint(result, label, owner):
    # Leave the allocation state unchanged over a complete lease monitor poll.
    row = dict(label=label, begin=time.monotonic())
    time.sleep(1.40)
    owner.stdin.write(b'P')
    observation = line_from(owner).split()
    require(len(observation) == 2 and observation[0] == 'free', 'owner observation')
    row['free_bytes'] = int(observation[1])
    row['meminfo_kib'] = {k: int(v.split()[0]) for k, v in
                          (line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
                          if k in ('MemFree', 'MemAvailable')}
    processes = {k: v['pid'] for k, v in result['clients'].items()}
    processes['server'] = result['server']
    row['fds'] = {}
    for name, pid in processes.items():
        if name == 'consumer' and label in ('client_exit', 'server_exit'):
            continue
        if name == 'server' and label == 'server_exit':
            continue
        counts = row['fds'][name] = {}
        for fd in Path('/proc', str(pid), 'fd').iterdir():
            try:
                path = os.readlink(fd)
            except FileNotFoundError:
                continue
            key = path if path.startswith(('/dev/nvidia', '/dev/nvhost')) else 'other'
            counts[key] = counts.get(key, 0) + 1
    row['end'] = time.monotonic()
    result.setdefault('checkpoints', []).append(row)


def finish(proc, receipt):
    proc.stdin.write(b'E')
    receipt['exit'] = proc.wait(timeout=5)
    require(receipt['exit'] == 0 and proc.stdout.read(1) == b'', 'probe exit')


def transfer(probe, direct, private, tree, result, out):
    samples = result['clients'] = {}
    processes = {}
    limit = result['limit_mib']
    with ExitStack() as stack:
        try:
            a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with a, b:
                for role, sock, env in [('owner', a, direct), ('consumer', b, private)]:
                    err = stack.enter_context((out / f'{limit}-{role}.stderr').open('xb'))
                    fd = sock.fileno()
                    proc = subprocess.Popen([probe, role, str(fd)], env=env, pass_fds=(fd,), bufsize=0,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=err)
                    processes[role] = stack.enter_context(proc)
                    samples[role] = dict(pid=proc.pid, lines=[])
            for role, proc in processes.items():
                line = line_from(proc)
                samples[role]['ready'] = line
                parts = line.split()
                require(len(parts) == 4 and parts[:3] ==
                        ['ready', str(proc.pid), '1' if role == 'consumer' else '0'],
                        f'{role} context identity')
            owner, consumer = processes['owner'], processes['consumer']
            with owned_mps.bound_client(private, result['daemon'], consumer.pid, limit) as (server, _):
                result['server'] = int(server)
                result['control_readback'] = owned_mps.admin(
                    private, f'get_device_pinned_mem_limit {server} 0')
                checkpoint(result, 'baseline', owner)
                for label in ('discard', 'import_1', 'import_2', 'import_3', 'small'):
                    for proc in processes.values():
                        proc.stdin.write(b'G')
                    for role, proc in processes.items():
                        samples[role]['lines'].append(line_from(proc))
                    checkpoint(result, label, owner)
                finish(consumer, samples['consumer'])
                require(owned_mps.admin(private, 'get_server_list') == server, 'server changed')
                checkpoint(result, 'client_exit', owner)
            owned_mps.admin(private, 'quit')
            end = time.monotonic() + 5
            while tree.poll() is None or controllers():
                require(time.monotonic() < end, 'private MPS exit')
                time.sleep(.05)
            checkpoint(result, 'server_exit', owner)
            finish(owner, samples['owner'])
        finally:
            for proc in processes.values():
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=4)


def measure(probe, limit, result, out):
    result['limit_mib'] = limit
    base = dict(PATH=os.defpath, LC_ALL='C', CUDA_VISIBLE_DEVICES='0')
    with tempfile.TemporaryDirectory(prefix='q4t-import-') as temp, outer_tree.Tree() as tree:
        # The owner must use a direct context. Do not consult a system MPS pipe.
        owner = Path(temp) / 'direct'
        owner.mkdir(mode=0o700)
        direct = dict(base, **owned_mps.private_environment(str(owner)))
        private = dict(base, **owned_mps.private_environment(temp))
        daemon = tree.launch([owned_mps.CONTROL, '-f'], env=private)
        result['daemon'] = daemon['pid']
        try:
            pidfile = Path(temp) / 'nvidia-cuda-mps-control.pid'
            end = time.monotonic() + 6
            while not pidfile.is_file() or pidfile.read_text().strip() != str(daemon['pid']):
                require(time.monotonic() < end and tree.poll() is None, 'MPS daemon deadline')
                time.sleep(.05)
            require(not owned_mps.admin(private, f'set_default_device_pinned_mem_limit 0 {limit}M'),
                    'MPS limit rejected')
            require(owned_mps.admin(private, 'get_default_device_pinned_mem_limit 0') == f'{limit}M',
                    'MPS default differs')
            transfer(probe, direct, private, tree, result, out)
        finally:
            try:
                if tree.poll() is None:
                    owned_mps.admin(private, 'quit')
            finally:
                result['cleanup'] = tree.drain(term_seconds=2, kill_seconds=4)
    result['remaining_mps'] = controllers()
    require(not result['remaining_mps'], 'MPS process after cleanup')


def run(probe, build, issued, out):
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    check_lease(fd)
    require(os.getuid() == os.geteuid() != 0 and not controllers(), 'private user session required')
    mem = Path('/proc/meminfo').read_text().split('MemAvailable:')[1]
    require(int(mem.split()[0]) >= 4 * 1024**2, 'insufficient headroom')
    pub = read(issued)['publication']
    before = snapshot(build, pub)
    out.mkdir(mode=0o700)
    result = dict(revision=pub['publication_revision'], protected=before, model_starts=0,
                  driver=sha(__file__), source=sha(Path(__file__).with_suffix('.cpp')),
                  probe=sha(probe), control=sha(owned_mps.CONTROL), measurements=[])
    try:
        for limit in (256, 512):
            current = {}
            result['measurements'].append(current)
            check_lease(fd)
            measure(probe, limit, current, out)
        result['status'] = 'observed'
    finally:
        result.update(protected_unchanged=snapshot(build, pub) == before,
                      remaining_mps=controllers())
        save(out / 'result.json', result)
        check_lease(fd)
        require(result['protected_unchanged'] and not result['remaining_mps'], 'postflight differs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('probe', 'build', 'issued', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    run(args.probe.resolve(strict=True), args.build.resolve(strict=True),
        args.issued.resolve(strict=True), args.output.resolve())
