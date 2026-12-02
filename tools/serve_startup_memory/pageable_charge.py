"""Measure one CPU-populated, GPU-accessible mapping under an owned memory.max."""

import json
import os
import re
import time
from pathlib import Path

from tools.serve_recovery import resource_kernel as kernel
from tools.serve_service import package
from tools.serve_startup_memory import hard_charge, pool_accounting as pool


SIZES_MIB = (32, 256)
PHASES = {
    'baseline': 'pageable_mapping_reserved_untouched',
    'host': 'cpu_initialized_all_words',
    'transformed': 'gpu_transform_synchronized',
    'verified': 'cpu_verified_every_gpu_word',
    'freed': 'release_returned_success',
}
VMA_COUNTERS = {'Size', 'Rss', 'Anonymous', 'Swap'}


def mapping(smaps, address, size):
    """Sum exactly the guarded anonymous range, including contiguous VMA splits."""
    end = address + size
    ranges = []
    selected = None
    for line in smaps.splitlines():
        header = re.match(r'^([0-9a-f]+)-([0-9a-f]+) ', line)
        if header:
            first, last = (int(value, 16) for value in header.groups())
            selected = None
            if first >= end or last <= address:
                continue
            fields = line.split()
            previous_end = ranges[-1][1] if ranges else address
            if (first != previous_end or last > end or first >= last or len(fields) != 5
                    or fields[1] != 'rw-p' or fields[3:5] != ['00:00', '0']):
                raise ValueError('unexpected pageable mapping extent or backing')
            selected = {}
            ranges.append((first, last, selected))
            continue
        if selected is not None:
            key, _, value = line.partition(':')
            if key in VMA_COUNTERS:
                parts = value.split()
                if key in selected or len(parts) != 2 or parts[1] != 'kB' or not parts[0].isdecimal():
                    raise ValueError('invalid pageable mapping counter')
                selected[key] = int(parts[0]) * 1024
    if not ranges:
        return None
    if ranges[-1][1] != end or any(row.keys() != VMA_COUNTERS or row['Size'] != hi-lo
                                    for lo, hi, row in ranges):
        raise ValueError('incomplete pageable mapping counters')
    return {key: sum(row[key] for _, _, row in ranges) for key in VMA_COUNTERS}


def sample(scope, pid, address, size):
    row = pool.kernel_sample(scope, pid)
    fd = scope.fds['service']
    row['anon_bytes'] = kernel.counters(kernel.read(fd, 'memory.stat'))['anon']
    limit = 16 << 20
    with Path('/proc', str(pid), 'smaps').open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('bounded probe smaps too large')
    row['mapping'] = mapping(raw.decode('ascii', errors='surrogateescape'), address, size)
    return row


def check_phase(native, name, size):
    if not isinstance(native, dict) or tuple(native.get(key) for key in
            ('kind', 'phase', 'touch', 'bytes')) != ('pageable', name, PHASES[name], size):
        raise ValueError('wrong pageable probe or data verification phase')


def observe(binary, folder, mib, scope):
    if mib not in SIZES_MIB or not scope.empty('service'):
        raise ValueError('pageable probe requires an empty bounded service leaf')
    fd = scope.fds['service']
    limits = {key: int(kernel.read(fd, key)) for key in
              ('memory.max', 'memory.swap.max', 'memory.oom.group')}
    if limits != {'memory.max': hard_charge.LIMIT_MIB << 20,
                  'memory.swap.max': 0, 'memory.oom.group': 1}:
        raise ValueError('unexpected kernel limits for pageable probe')
    size = mib << 20
    phases = {}
    with pool.probe_process(binary, folder, 'pageable', scope, str(mib)) as proc:
        row = dict(pid=proc.pid, size_bytes=size, limits=limits, phases=phases)
        for name in PHASES:
            native = pool.checkpoint(proc, folder, name,
                                     allow_exit=mib == SIZES_MIB[1] and name != 'baseline')
            if native is None:
                row.update(missing_phase=name, exit_code=proc.returncode)
                break
            check_phase(native, name, size)
            region = json.loads((folder/'mapping.json').read_bytes())
            if (region['bytes'] != size or type(region['address']) is not int or region['address'] <= 0
                    or region['address'] % os.sysconf('SC_PAGE_SIZE')):
                raise ValueError('invalid measured pageable address or size')
            if name == 'baseline':
                address = region['address']
            elif region['address'] != address:
                raise ValueError('pageable probe changed mapping identity')
            first = sample(scope, proc.pid, address, size)
            time.sleep(.25)
            phases[name] = dict(native=native, samples=[first, sample(scope, proc.pid, address, size)])
            package.save(folder/(name+'-samples.json'), phases[name])
            (folder/(name+'.continue')).touch(exist_ok=False)
        else:
            row['exit_code'] = proc.wait(timeout=10)
            row['result'] = json.loads((folder/'result.json').read_bytes())
    if not scope.empty('service'):
        raise RuntimeError('owned service leaf still populated')
    row.update(device=json.loads((folder/'device.json').read_bytes()),
               events_after=kernel.counters(kernel.read(fd, 'memory.events')))
    return row


def checked_samples(row):
    size = row['size_bytes']
    phases = row['phases']
    expected = list(PHASES)
    if 'missing_phase' in row:
        expected = expected[:expected.index(row['missing_phase'])]
    if set(phases) != set(expected) or 'baseline' not in phases:
        raise ValueError('incomplete pageable checkpoint')
    last = 0
    readings = {}
    for name in expected:
        phase = phases[name]
        check_phase(phase['native'], name, size)
        samples = phase['samples']
        if len(samples) != 2:
            raise ValueError('two kernel samples required')
        for s in samples:
            pool.integers(s, ('anon_bytes', 'current_bytes', 'monotonic_ns'))
            pool.integers(s['events'], ('max', 'oom', 'oom_kill'))
            if s['monotonic_ns'] <= last or s['current_bytes'] > row['limits']['memory.max']:
                raise ValueError('kernel samples exceeded their time or charge boundary')
            last = s['monotonic_ns']
            if name == 'freed':
                if s['mapping'] is not None:
                    raise ValueError('pageable mapping not released')
            elif name == 'baseline':
                if s['mapping'] != {'Size': size, 'Rss': 0, 'Anonymous': 0, 'Swap': 0}:
                    raise ValueError('reserved pageable mapping already resident')
            elif s['mapping'] != {'Size': size, 'Rss': size, 'Anonymous': size, 'Swap': 0}:
                raise ValueError('guarded mapping is not wholly resident and anonymous')
        readings[name] = {key: [s[key] for s in samples] for key in ('anon_bytes', 'current_bytes')}
    if 'missing_phase' not in row:
        expected_result = dict(passed=True, bytes=size, verified_words=size//4, allocations=1, releases=1)
        if row['exit_code'] != 0 or row['result'] != expected_result:
            raise ValueError('GPU transform, CPU readback or release differs')
    return readings


def compare(small, large):
    expected_limits = {'memory.max': hard_charge.LIMIT_MIB << 20,
                       'memory.swap.max': 0, 'memory.oom.group': 1}
    if (tuple(row['size_bytes'] for row in (small, large)) != tuple(mib << 20 for mib in SIZES_MIB)
            or small['pid'] == large['pid']
            or any(row['limits'] != expected_limits for row in (small, large))
            or small['device'] != large['device'] or small['device'].get('integrated') != 1
            or small['device'].get('pageable_memory_access') != 1):
        raise ValueError('payload sizes, leaf limits or device identity differ')
    admitted = checked_samples(small)
    other = checked_samples(large)
    if ('missing_phase' in small or small['events_after']['oom_kill'] !=
            small['phases']['baseline']['samples'][0]['events']['oom_kill']):
        raise ValueError('small GPU mapping did not complete inside the cap')
    before = large['phases']['baseline']['samples'][-1]['events']
    if before['oom_kill'] != small['events_after']['oom_kill']:
        raise ValueError('intervening OOM between pageable probes')
    if 'missing_phase' in large:
        if not hard_charge.kernel_oom(before, large['events_after'], large['exit_code']):
            raise ValueError('probe exit lacks the single-victim kernel OOM evidence')
        outcome = 'kernel_oom_before_' + large['missing_phase']
    else:
        if large['events_after']['oom_kill'] != before['oom_kill']:
            raise ValueError('completed probe coincided with a kernel OOM')
        outcome = 'large_mapping_completed'
    return dict(memory_max_bytes=expected_limits['memory.max'], small_verified_bytes=small['size_bytes'],
                small_charge=admitted, large_requested_bytes=large['size_bytes'], large_outcome=outcome,
                large_charge=other, total_service_hard_limit_proved=False)
