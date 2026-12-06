"""Inspect the Jetson NvMap client's charge during a bounded CUDA allocation.

This is an operator probe. It reads one debugfs table and only retains the aggregate and
rows for the CUDA child. The serving process and its memory admission policy do not use
this counter.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from tools.serve_startup_memory import pool_accounting as pool


CLIENTS = Path('/sys/kernel/debug/nvmap/iovmm/clients')
TABLE_LIMIT = 2 << 20
MODES = {
    'device': ('baseline', 'held', 'freed'),
    'async-retained': ('baseline', 'held', 'freed', 'trimmed'),
}
TOUCH = {
    'baseline': 'context_initialized',
    'held': 'gpu_all_words_verified_edges',
    'freed': 'release_returned_success',
    'trimmed': 'pool_trim_returned_success',
}


def kib_bytes(value):
    if not re.fullmatch(rb'[0-9]{1,17}K', value):
        raise ValueError('unrecognized NvMap size')
    return int(value[:-1]) * 1024


def client_counters(raw, pid):
    """Keep the system total separate from every row attributed to this PID."""
    if type(pid) is not int or pid <= 0:
        raise ValueError('expected a positive child PID')
    if len(raw) > TABLE_LIMIT or not raw.endswith(b'\n'):
        raise ValueError('truncated NvMap client table')
    lines = raw.splitlines()
    if len(lines) < 2 or lines[0].split() != [b'CLIENT', b'PROCESS', b'PID', b'SIZE']:
        raise ValueError('unexpected NvMap client header')
    footer = lines[-1].split()
    if len(footer) != 2 or footer[0] != b'total':
        raise ValueError('incomplete NvMap client table')
    total = kib_bytes(footer[1])
    charges = []
    for line in lines[1:-1]:
        fields = line.rsplit(None, 2)
        if len(fields) != 3 or not fields[1].isascii() or not fields[1].isdigit():
            raise ValueError('unrecognized NvMap client row')
        size = kib_bytes(fields[2])
        if int(fields[1]) == pid:
            charges.append(size)
    return sorted(charges), total


def meminfo_nvmap(raw):
    values = [line.split()[1:] for line in raw.splitlines() if line.startswith(b'NvMapMemUsed:')]
    if not values:
        return None
    if (len(values) != 1 or len(values[0]) != 2 or values[0][1] != b'kB'
            or not values[0][0].isdigit()):
        raise ValueError('invalid NvMapMemUsed counter')
    return int(values[0][0]) * 1024


def read_clients(use_sudo):
    if use_sudo:
        # The privileged reader only sees the fixed debugfs entry. The CUDA
        # program and all output files belong to the unprivileged operator.
        return subprocess.run(
            ['sudo', '-n', '/usr/bin/head', '-c', str(TABLE_LIMIT + 1), str(CLIENTS)],
            check=True, capture_output=True, timeout=3, stdin=subprocess.DEVNULL).stdout
    with CLIENTS.open('rb') as stream:
        return stream.read(TABLE_LIMIT + 1)


def single_client_delta(before, after):
    """Compute a delta only when each sample has the same single client charge."""
    def single(samples):
        if not samples or any(len(row) != 1 for row in samples):
            return None
        first = samples[0][0]
        return first if all(row[0] == first for row in samples) else None
    a, b = single(before), single(after)
    return None if a is None or b is None else b - a


def observe(binary, directory, mode, use_sudo):
    directory.mkdir(mode=0o700)
    phases = {}
    with (directory / 'stderr.log').open('xb') as log:
        process = subprocess.Popen([binary, mode, directory], stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log)
        try:
            for name in MODES[mode]:
                native = pool.checkpoint(process, directory, name)
                if (native.get('kind'), native.get('phase'), native.get('touch'), native.get('bytes')) != (
                        mode, name, TOUCH[name], pool.PAYLOAD_BYTES):
                    raise ValueError('unexpected CUDA allocation checkpoint')
                sizes, totals, meminfo = [], [], []
                for _ in range(3):
                    if process.poll() is not None:
                        raise ValueError('original CUDA child exited during a sample')
                    charges, total = client_counters(read_clients(use_sudo), process.pid)
                    sizes.append(charges)
                    totals.append(total)
                    meminfo.append(meminfo_nvmap(Path('/proc/meminfo').read_bytes()))
                    time.sleep(.4)
                if process.poll() is not None:
                    raise ValueError('original CUDA child exited before acknowledgement')
                phases[name] = dict(native=native, nvmap_client_bytes=sizes,
                                    nvmap_system_total_bytes=totals, meminfo_nvmap_used_bytes=meminfo)
                (directory / (name + '.continue')).touch(exist_ok=False)
            if process.wait(timeout=10) != 0:
                raise ValueError('CUDA probe did not exit successfully')
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
    result = json.loads((directory / 'result.json').read_bytes())
    if result != dict(passed=True, bytes=pool.PAYLOAD_BYTES, allocations=1, releases=1):
        raise ValueError('CUDA probe allocation and release receipt differs')
    if mode == 'async-retained':
        old = phases['baseline']['native']
        for name, used, reserved in [('held', pool.PAYLOAD_BYTES, pool.PAYLOAD_BYTES),
                                    ('freed', 0, pool.PAYLOAD_BYTES), ('trimmed', 0, 0)]:
            actual = phases[name]['native']
            if (actual['pool_used_bytes'] - old['pool_used_bytes'] != used or
                    actual['pool_reserved_bytes'] - old['pool_reserved_bytes'] != reserved):
                raise ValueError('unexpected native pool accounting')
    return dict(mode=mode, pid=process.pid, phases=phases,
                nvmap_delta_from_baseline={name: single_client_delta(
                    phases['baseline']['nvmap_client_bytes'], point['nvmap_client_bytes'])
                    for name, point in phases.items() if name != 'baseline'},
                device=json.loads((directory / 'device.json').read_bytes()))


def run(binary, output, use_sudo=False):
    from tools.serve_startup_memory.native_pool_stage import verify_device_lease
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    verify_device_lease(fd)
    if os.geteuid() == 0:
        raise ValueError('run the CUDA allocation as an unprivileged operator')
    available = next(int(line.split()[1]) * 1024 for line in Path('/proc/meminfo').read_text().splitlines()
                     if line.startswith('MemAvailable:'))
    if available < 2 * pool.PAYLOAD_BYTES:
        raise ValueError('insufficient host memory for the bounded CUDA allocation')
    binary = binary.resolve(strict=True)
    output = output.absolute()
    client_counters(read_clients(use_sudo), os.getpid())
    with binary.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    output.mkdir(mode=0o700)
    rows = [observe(binary, output / mode, mode, use_sudo) for mode in MODES]
    if rows[0]['device'] != rows[1]['device']:
        raise ValueError('CUDA device identity changed between probes')
    verify_device_lease(fd)
    receipt = dict(native_probe_sha256=digest, observations=rows, model_starts=0,
                   allocations=len(rows), payload_bytes_each=pool.PAYLOAD_BYTES,
                   system_table=str(CLIENTS), physical_limit_proved=False)
    with (output / 'result.json').open('x') as stream:
        json.dump(receipt, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sudo-read', action='store_true',
                        help='use a bounded read of the NvMap table if debugfs requires root')
    args = parser.parse_args()
    run(args.binary, args.output, args.sudo_read)
