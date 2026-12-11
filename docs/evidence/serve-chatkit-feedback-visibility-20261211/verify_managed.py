"""Replay ChatKit feedback on both sealed service bundles and their normal stops."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from verify_device import inspect_case, require, verify_lease_samples


def main():
    public = json.loads((HERE / 'managed.json').read_bytes())
    data = (HERE / 'managed.http.json.gz').read_bytes()
    require(hashlib.sha256(data).hexdigest() == public['capture_sha256'], 'captured managed bodies')
    native_raw = (HERE / 'device.json').read_bytes()
    require(hashlib.sha256(native_raw).hexdigest() == public['native_device_sha256'], 'native business')
    native = json.loads(native_raw)
    archive = json.loads(gzip.decompress(data))
    require(set(archive['runs']) == set(public['packages']) == {'primary','fallback'}, 'paired packages')
    require(public['registered_predecessor'] == native['registered_predecessor'], 'physical registration')
    pids, pins, services = set(), set(), set()
    for role, row in archive['runs'].items():
        pkg = public['packages'][role]
        require(pkg['manifest'] not in pins and pkg['service_id'] not in services, 'independent package and state')
        pins.add(pkg['manifest'])
        services.add(pkg['service_id'])
        require(pkg['source'] == native['programs'][role]['source'] and
                pkg['engine'] == pkg['observed']['engine_sha256'] == native['programs'][role]['binary'] and
                pkg['parent'] == native['programs'][role]['parent_manifest'], 'observed executable')
        ready, cleanup = pkg['observed'], pkg['cleanup']
        require(ready['business_ready'] and ready['model_generation'] == 1 and
                cleanup['normal_stop'] and cleanup['owned_processes_gone'] and cleanup['ports_free'] and
                cleanup['service_id'] == pkg['service_id'] and
                cleanup['models'] == [[ready['model_pid'], ready['model_start_ticks']]], 'normal lifecycle')
        pids.add(ready['model_pid'])
        quality = inspect_case(row, public['registered_predecessor'], '6.34.0' if role == 'primary' else '7.47.0')
        require(pkg['answer_matched'] is bool(quality) and pkg['vote'] == row['sdk']['kind'] and
                pkg['committed'] == row['final_thread_sha256'], 'business outcome')
    require(len(pids) == 2 and public['model_starts'] == 2 and public['model_turns'] == 4 and
            public['http_requests'] == 20 and public['tool_executions'] == 2, 'bounded service runs')
    external = archive['monitor']
    samples, lease = external['samples'], external['exit']
    verify_lease_samples(lease, samples)
    require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and
            lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped'] and
            not samples[-1]['pids'] and {pid for s in samples for pid in s['pids']} == pids and
            len(samples) == public['strict_samples'], 'managed exclusive lease and cleanup')
    print('Verified feedback and durable revisions through both sealed service entry points.')


if __name__ == '__main__':
    main()
