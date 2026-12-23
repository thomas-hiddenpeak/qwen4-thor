"""Sample Linux DRM memory fields from the GPU descriptors of an identified test child."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import select
import stat
import time

MAX_DESCRIPTORS = 2048
MAX_FDINFO = 32768
MEMORY_KEY = re.compile(r'drm-(?:total|shared|resident|memory|purgeable|active)-[A-Za-z0-9_.-]{1,80}')
VALUE = re.compile(r'([0-9]{1,20})(?:\s+(KiB|MiB))?')
UNITS = {None: 1, 'KiB': 1024, 'MiB': 1024**2}


def memory_fields(raw):
    """Keep individual fields and client identity. Gauges can overlap across both fields and descriptors."""
    info = {}
    memory = {}
    for line in raw.splitlines():
        key, colon, value = line.partition(':')
        if not colon or key.startswith('drm-total-cycles-'):
            continue
        value = value.strip()
        if key in ('drm-driver', 'drm-client-id', 'drm-pdev'):
            if key in info or not re.fullmatch(r'[A-Za-z0-9:_.-]{1,128}', value):
                raise ValueError('invalid DRM client identity field')
            if key == 'drm-client-id' and not value.isdecimal():
                raise ValueError('invalid DRM client ID')
            info[key] = value
        elif MEMORY_KEY.fullmatch(key):
            parsed = VALUE.fullmatch(value)
            if not parsed or key in memory:
                raise ValueError('invalid or repeated DRM memory field')
            size = int(parsed[1]) * UNITS[parsed[2]]
            if size > 2**64 - 1:
                raise ValueError('DRM memory field out of range')
            memory[key] = size
    return dict(identity=info, memory_bytes=memory)


def gpu_node(target):
    if target in ('/dev/nvidiactl', '/dev/nvidia-uvm', '/dev/nvidia-uvm-tools',
                  '/dev/nvidia-modeset', '/dev/nvmap'):
        return target
    if re.fullmatch(r'/dev/(?:nvidia[0-9]+|dri/(?:card|renderD)[0-9]+|'
                    r'nvhost-(?:(?:as|ctrl|prof|nvsched)-)?gpu|nvidia-caps/nvidia-cap[0-9]+|'
                    r'nvgpu/[A-Za-z0-9_./-]+)', target):
        return target
    return None


def identity(root, executable, parent, ticks):
    raw = (root / 'stat').read_text().rsplit(')', 1)[1].split()
    if (root.stat().st_uid != os.geteuid() or int(raw[1]) != parent or
            int(raw[19]) != ticks or not os.path.samefile(root / 'exe', executable) or
            (root / 'ns/net').stat().st_ino != Path('/proc/self/ns/net').stat().st_ino):
        raise ValueError('test process identity changed')


def sample(pid, parent, ticks, executable):
    if min(pid, parent, ticks) < 1:
        raise ValueError('invalid process identity')
    root = Path('/proc') / str(pid)
    handle = os.pidfd_open(pid)
    try:
        watched = select.poll()
        watched.register(handle, select.POLLIN)
        identity(root, executable, parent, ticks)
        started = time.monotonic()
        deadline = started + 0.75
        visited = 0
        capped = False
        failures = Counter()
        records = []
        with os.scandir(root / 'fd') as entries:
            for entry in entries:
                if visited >= MAX_DESCRIPTORS or time.monotonic() >= deadline:
                    capped = True
                    break
                visited += 1
                try:
                    target = gpu_node(os.readlink(entry.path))
                except OSError:
                    failures['descriptor_unclassified'] += 1
                    continue
                if not target:
                    continue
                record = dict(fd=int(entry.name), node=target)
                try:
                    before = os.stat(entry.path)
                    if not stat.S_ISCHR(before.st_mode):
                        raise ValueError('expected character device')
                    record['device'] = [os.major(before.st_rdev), os.minor(before.st_rdev)]
                    with (root / 'fdinfo' / entry.name).open('rb') as stream:
                        raw = stream.read(MAX_FDINFO + 1)
                    if len(raw) > MAX_FDINFO:
                        raise ValueError('oversize fdinfo')
                    fields = memory_fields(raw.decode('ascii'))
                    after = os.stat(entry.path)
                    if ((before.st_dev, before.st_ino, before.st_rdev) !=
                            (after.st_dev, after.st_ino, after.st_rdev) or
                            os.readlink(entry.path) != target):
                        raise ValueError('descriptor changed while reading')
                    record.update(fields)
                except (OSError, ValueError) as exc:
                    key = type(exc).__name__
                    record['observation_error'] = key
                    failures['gpu_' + key] += 1
                records.append(record)
        identity(root, executable, parent, ticks)
        if watched.poll(0):
            raise ValueError('observed process exited')
        complete = not failures and not capped
        reporting = sum(bool(row.get('memory_bytes')) for row in records)
        if reporting:
            status = 'memory_fields_observed'
        elif not complete:
            status = 'incomplete_observation'
        elif records:
            status = 'no_standard_memory_fields_on_observed_gpu_descriptors'
        else:
            status = 'no_matching_gpu_descriptor_observed'
        return dict(pid=pid, parent=parent, start_ticks=ticks, elapsed_seconds=time.monotonic()-started,
                    descriptors_visited=visited, descriptor_limit=MAX_DESCRIPTORS, read_limit_bytes=MAX_FDINFO,
                    enumeration_capped=capped, scan_complete=complete, failures=dict(failures), status=status,
                    gpu_descriptors=len(records), descriptors_with_memory_fields=reporting, records=records)
    finally:
        os.close(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--parent', type=int, required=True)
    parser.add_argument('--start-ticks', type=int, required=True)
    parser.add_argument('--engine', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(sample(args.pid, args.parent, args.start_ticks, args.engine), sort_keys=True))


if __name__ == '__main__':
    main()
