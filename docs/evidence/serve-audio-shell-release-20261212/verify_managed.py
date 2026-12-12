"""Check the actual sealed service, supervisor generation, owner replay and post-stop cleanup."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from verify import check_wire, read


def verify_managed():
    record, packages = read('managed.json'), read('packages.json')
    assert record['status'] == 'PASS' and record['model_starts'] == record['model_requests'] == 2
    assert record['http_requests'] == 14 and record['protected_files'] == 20 and record['physical_revision'] == 764
    assert record['lease_held_for_both'] and record['monitor_reaped'] and record['strict_samples'] > 0
    lease = read('managed-lease.json')
    assert lease['status'] == 'COMPLETED' and lease['nvml_session']['worker_reaped']
    assert hashlib.sha256((HERE/'managed-lease.json').read_bytes()).hexdigest() == record['lease_sha256']
    with tarfile.open(HERE / 'managed.wire.tar.gz', 'r:gz') as tar:
        for role, service in record['services'].items():
            assert service['package'] == packages[role]['manifest_sha256'] and service['binary'] == packages[role]['binary']
            members = {}
            for name, pin in service['member_sha256'].items():
                raw = tar.extractfile(name).read()
                assert hashlib.sha256(raw).hexdigest() == pin
                members[name.split('/', 1)[1]] = raw
            wire = json.loads(gzip.decompress(members['client/http.json.gz']))
            sdk, reader = (json.loads(members['client/' + name + '.json']) for name in ('sdk', 'reader'))
            check_wire(wire, sdk)
            pid = service['observed']['model_pid']
            assert service['observed']['model_generation'] == 1 and service['observed']['business_ready']
            assert service['observed']['engine_sha256'] == service['binary']
            clean = json.loads(members['cleanup.json'])
            assert clean == service['cleanup'] and clean['models'] == [[pid, service['observed']['model_start_ticks']]]
            assert all(clean[k] for k in ('normal_stop', 'ports_free', 'owned_processes_gone'))
            assert reader['id'] == sdk['id'] and reader['count'] == sdk['events']
            assert reader['version'] == {'primary': '6.34.0', 'fallback': '7.47.0'}[role]
            assert reader['program'] == service['metrics']['program']
            stored = json.loads(wire['stored'])
            assert next(o['call_id'] for o in stored['output'] if o['type'] == 'program') == reader['program']
            assert len(reader['events']) == 2 and service['metrics']['answer'] == sdk['answer']


if __name__ == '__main__':
    verify_managed()
    print('Verified both managed services, two Node SDK replays, 14 HTTP calls and normal stops.')
