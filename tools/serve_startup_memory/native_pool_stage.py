"""Observe CUDA pool accounting in an owned service leaf under the GPU lease."""
import argparse
import json
import os
from pathlib import Path
import pwd
import socket
import subprocess
import sys
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tools/evalscope')]
from tools.serve_recovery import resource_kernel as kernel
from tools.serve_startup_memory import hard_charge, pageable_charge, weight_charge
from tools.serve_startup_memory import pool_accounting as pool


def verify_device_lease(fd):
    from tools.evalscope import gpu_exclusive
    from tools.serve_recovery.child import verify_lease
    verify_lease(fd, gpu_exclusive.common_lock())


def receive_device_lease():
    # sudo closes extra descriptors. Standard input carries only this
    # socketpair, so the unprivileged observer can verify the original lock.
    with socket.socket(fileno=os.dup(0)) as channel:
        channel.settimeout(3)
        tag, files, flags, _ = socket.recv_fds(channel, 1, 1)
    try:
        if tag != b'L' or len(files) != 1 or flags & socket.MSG_CTRUNC:
            raise ValueError('missing exclusive GPU lease handoff')
        verify_device_lease(files[0])
        return files[0]
    except BaseException:
        for fd in files:
            os.close(fd)
        raise


def owned_domain(binary, output, hard_limit=False, pageable=False, weight_upload=False):
    if os.geteuid() != 0:
        raise ValueError('temporary kernel resource setup requires root')
    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
    if uid <= 0 or gid <= 0:
        raise ValueError('expected an unprivileged invoking user')
    user = pwd.getpwuid(uid)
    bounded = hard_limit or pageable or weight_upload
    limits = (hard_charge.LIMIT_MIB, hard_charge.LIMIT_MIB) if bounded else (1536, 2048)
    record = kernel.create(str(uuid.uuid4()), str(uuid.uuid4()), uid,
                           kernel.policy(*limits, 64))
    root = Path(record['root'])
    try:
        with kernel.Scope(record) as scope:
            pid = os.fork()
            if not pid:
                try:
                    entry = scope.join_descriptor('outer')
                    try:
                        scope.join_self('outer',entry)
                    finally:
                        os.close(entry)
                    os.initgroups(user.pw_name,gid)
                    os.setresgid(gid,gid,gid)
                    os.setresuid(uid,uid,uid)
                    lease_fd = receive_device_lease()
                    result = dict(record=record)
                    if weight_upload:
                        result['observations'] = [
                            weight_charge.observe(binary, output/f'{mode}-{mib}', mode, mib, scope)
                            for mode, mib in weight_charge.CASES]
                    elif pageable:
                        result['observations'] = [
                            pageable_charge.observe(binary, output/f'pageable-{mib}', mib, scope)
                            for mib in pageable_charge.SIZES_MIB]
                    else:
                        if hard_limit:
                            result['anonymous_control'] = hard_charge.anonymous_control(
                                binary, output/'anonymous', scope)
                        modes = ('async-retained',) if hard_limit else ('async','async-retained')
                        result['observations'] = [pool.observe(binary, output/mode, mode, scope,
                                                              hard_limit=hard_limit)
                                                  for mode in modes]
                    verify_device_lease(lease_fd)
                    os.close(lease_fd)
                    print(json.dumps(result),flush=True)
                    os._exit(0)
                except BaseException:
                    traceback.print_exc()
                    os._exit(1)
            _, status = os.waitpid(pid,0)
            if os.waitstatus_to_exitcode(status) != 0:
                raise RuntimeError('unprivileged observation failed')
    finally:
        # Revalidate the exact original tree before attempting empty rmdir.
        with kernel.Scope(record) as scope:
            if not all(scope.empty(role) for role in kernel.NAMES):
                raise RuntimeError('owned resource domain remains populated')
            for role in kernel.NAMES:
                (root/role).rmdir()
        root.rmdir()


def run(binary, output, hard_limit=False, pageable=False, weight_upload=False):
    from tools.serve_service import memory, package
    uid = os.getuid()
    if not uid or os.geteuid() != uid:
        raise ValueError('start this driver as the ordinary GPU lease holder')
    lease_fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_device_lease(lease_fd)
    if memory.read()['available_bytes'] < 16*1024**3:
        raise RuntimeError('insufficient host headroom for isolated characterization')
    binary = binary.resolve(strict=True)
    output = output.absolute()
    output.mkdir(mode=0o700)
    hashes = {str(p):package.sha(p) for p in
              (binary,Path(__file__),Path(pool.__file__),Path(hard_charge.__file__),Path(kernel.__file__),
               Path(__file__).with_name('memory_probe.cu'))}
    if pageable:
        hashes[str(pageable_charge.__file__)] = package.sha(pageable_charge.__file__)
    if weight_upload:
        hashes[str(weight_charge.__file__)] = package.sha(weight_charge.__file__)
    sender, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with sender, receiver, (output/'root.stderr').open('xb') as errors:
        socket.send_fds(sender, [b'L'], [lease_fd])
        command = ['sudo','-n','/usr/bin/python3','-I','-B',__file__,
                   '--domain','--binary',binary,'--output',output]
        if hard_limit:
            command.append('--hard-limit-control')
        if pageable:
            command.append('--pageable-control')
        if weight_upload:
            command.append('--weight-upload-control')
        result = subprocess.run(command,
                                stdin=receiver, stdout=subprocess.PIPE, stderr=errors, check=True)
    record = json.loads(result.stdout)
    bounded = hard_limit or pageable or weight_upload
    if bounded:
        # Retain the kernel counters even if the comparison rejects the run.
        package.save(output/'measurements.json', record)
    rows = record['observations']
    expected = ['async-retained'] if hard_limit else ['async', 'async-retained']
    if not (pageable or weight_upload) and [row['mode'] for row in rows] != expected:
        raise ValueError('unexpected pool modes or order')
    if any(row['device'] != rows[0]['device'] for row in rows):
        raise ValueError('device identity changed between probes')
    if bounded:
        if record['record']['policy'] != kernel.policy(hard_charge.LIMIT_MIB, hard_charge.LIMIT_MIB, 64):
            raise ValueError('kernel resource record identifies a different hard limit')
        if weight_upload:
            record['managed_weight_comparison'] = weight_charge.compare(rows)
        elif pageable:
            if len(rows) != len(pageable_charge.SIZES_MIB):
                raise ValueError('missing pageable observation')
            record['pageable_comparison'] = pageable_charge.compare(*rows)
        else:
            record['hard_charge_comparison'] = hard_charge.compare(record['anonymous_control'], rows[0])
    else:
        for row in rows:
            if pool.summarize(row['mode'], row['phases']) != row['deltas_from_baseline']:
                raise ValueError('recorded pool deltas differ from measurements')
    if Path(record['record']['root']).exists() or any(
            package.sha(p) != value for p,value in hashes.items()):
        raise ValueError('resource cleanup or input identity changed')
    record.update(status='PASS',sources=hashes,model_starts=0,owned_domains_removed=1,
                  physical_ram_limit_proved=False)
    package.save(output/'result.json',record)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    control = parser.add_mutually_exclusive_group()
    control.add_argument('--hard-limit-control', action='store_true',
                         help='compare an anonymous allocation and GPU pool under a 128 MiB memory.max')
    control.add_argument('--pageable-control', action='store_true',
                         help='GPU-transform CPU-populated mappings in one 128 MiB leaf')
    control.add_argument('--weight-upload-control', action='store_true',
                         help='compare managed weight uploads under one 128 MiB hard limit')
    parser.add_argument('--domain', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    (owned_domain if args.domain else run)(args.binary, args.output, args.hard_limit_control,
                                          args.pageable_control, args.weight_upload_control)
