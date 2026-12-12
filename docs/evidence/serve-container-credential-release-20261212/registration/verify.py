"""Recheck the shipped pair, Node contract, protected registration, phase and handoffs offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from verify import verify_customer

def read(name):
    return json.loads((HERE / name).read_bytes())

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def check_managed():
    run, lease, packages = (read(n) for n in ('managed.json','managed-lease.json','packages.json'))
    assert run['status']=='PASS' and (run['model_starts'],run['model_requests'],run['http_requests'])==(2,2,14)
    assert run['physical_revision']==766 and run['lease_held_for_both'] and run['monitor_reaped']
    assert run['lease_sha256']==sha((HERE/'managed-lease.json').read_bytes())
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert set(run['packages'])==set(packages)=={'primary','fallback'}
    assert packages['primary']['binary']!=packages['fallback']['binary']
    migrations=read('migrations.json')
    with tarfile.open(HERE/'managed.http.tar.gz') as archive:
        for role, pkg in packages.items():
            case=run['packages'][role]
            def raw(name):
                return archive.extractfile(role+'/'+name).read()
            assert case['manifest']==pkg['manifest_sha256'] and case['engine']==pkg['binary']
            m=migrations[role]
            assert m['previous']==pkg['parent'] and m['target']==case['manifest']
            assert m['automatic_reverse_sha256'] and m['reverse_sha256'] and m['malformed_refused']
            assert m['model_starts']==0 and case['observed']['model_generation']==1
            assert all(case['cleanup'][k] for k in ('normal_stop','ports_free','owned_processes_gone'))
            sdk=json.loads(raw('sdk.json'))
            verify_customer(json.loads(gzip.decompress(raw('http.json.gz'))),sdk)
            reader=json.loads(raw('reader.json'))
            result=case['metrics']
            assert reader['id']==sdk['id'] and reader['version']==result['official_node']
            assert reader['count']==sdk['events'] and reader['call_id']==sdk['call_id']
            assert reader['answer']==sdk['proof']==result['answer'] and reader['container']==result['container']
            assert (result['model_requests'],result['http_requests'])==(1,7)
            assert result['official_reader_sha256']==sha(raw('reader.json')) and result['sdk_capture_sha256']==sha(raw('sdk.json'))
            assert result['wire_sha256']==sha(raw('http.json.gz'))
    return packages

def verify():
    packages = check_managed()
    failure = (HERE.parent.parent/'serve-container-count-fix-20261212/phase-first.txt').read_text()
    assert '4239 tests, 4238 passed, 1 failed' in failure
    assert all(p['manager'] == '93a54abadedf01b12f943108d1aa40780c1301f8' for p in packages.values())
    print('Verified the two managed runs on the rejected candidate and the original host failure.')


if __name__=='__main__':
    verify()
