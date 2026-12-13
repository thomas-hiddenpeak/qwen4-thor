"""Replay the backing identity controls and compare scoped client headroom."""
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
with tarfile.open(HERE / 'runs.tar.gz') as archive:
    raw = {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}
row = json.loads((HERE / 'device.json').read_bytes())
assert row['receipts'] == {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()}
assert raw['lease-01/exit.json'] == (HERE / 'lease.json').read_bytes()
lease = json.loads(raw['lease-01/exit.json'])
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['status'] == 'OK'
assert lease['nvml_session']['completed_queries'] > 0
events = [json.loads(line)['event'] for line in raw['lease-01/events.jsonl'].splitlines()]
assert events[0] == 'lease_acquired' and events[-1] == 'lease_released'
result = json.loads(raw['probe-01/result.json'])
assert result['status'] == 'OBSERVED' and result['exit'] == 0 and result['limit'] == '512M'
assert result['source'] == row['receipts']['driver/backing.cpp']
assert result['drain']['kernel_echild'] and result['protected_unchanged'] and not result['remaining_mps']
assert result['registered'] == row['registered_revision'] == 774 and len(result['protected']) == 13
assert result['model_starts'] == row['model_starts'] == row['chat_requests'] == 0
lines = raw['probe-01/probe.txt'].decode().splitlines()
assert lines[:2] == ['attributes 1 0', 'backing 16777216 49 113 82'] and lines[-1] == 'released'
fds = {p[1]: p[2:] for line in lines if (p := line.split())[0] == 'fd'}
names = {'posix_A', 'posix_A_dup', 'posix_A_again', 'posix_B'}
assert set(fds) == names and len({tuple(fields) for fields in fds.values()}) == 1
assert fds['posix_B'][-2:] == ['0', '/dev/nvidiactl']
fdinfo = {name: {l.split()[2]: l.split()[3] for l in lines if l.startswith('info '+name+' ')} for name in names}
assert all(v == fdinfo['posix_A'] and v['ino:'] == fds['posix_A'][1] for v in fdinfo.values())
assert {l.split()[1]: int(l.split()[2]) for l in lines if l.startswith('range ')} == {
    'range_A': 1, 'range_A_again': 1, 'range_A_alias': 1, 'range_B': 1}
assert row['allocation_count'] == 2 and row['bytes_each'] == 16 << 20 and not row['dma_buf_supported']
assert row['distinct_storage_shared_device_inode'] and not row['aggregate_physical_hard_limit']
with tarfile.open(HERE.parent / 'serve-mps-aggregate-20261213/runs.tar.gz') as archive:
    get = lambda name: json.load(archive.extractfile(name))
    regular = {r['name']: r for r in get('policy-01/result.json')['clients']}
    traced = get('calibration-01/result.json')['clients'][0]
    second = get('business-02/business.json')['concurrent_client']
    final = get('business-final/result.json')
assert final['protected'] == result['protected']
deductions = {'untraced': [(512 << 20) - regular['primary']['start']['free'],
                          (256 << 20) - regular['next-256-False']['start']['free']],
              'traced': [(512 << 20) - traced['start']['free'], (256 << 20) - second['before']]}
assert deductions == row['default_context_headroom_deductions_bytes']
print('Verified distinct GPU allocations collided on device/inode, the unsupported range query, and four client headroom observations.')
