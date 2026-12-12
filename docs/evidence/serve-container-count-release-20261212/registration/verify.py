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
    packages=check_managed()
    receipt=read('../issued.json')
    base=read('../../serve-audio-shell-release-20261212/issued.json')['publication']
    pub=receipt['publication']
    assert receipt['previous']==base and pub['publication_revision']==base['publication_revision']+2
    assert pub['status']=='PASS' and pub['desired']=='STOPPED' and pub['model_starts']==0
    assert pub['protected_files']==13 and pub['profile_budget_preserved']
    for role, pkg in packages.items():
        assert pkg['parent']==base[role] and pkg['manifest_sha256']==pub[role]
        assert pkg['manager']==receipt['source_phase']['commit']==receipt['manager_review']['headRefOid']
    assert pub['engine']==packages['primary']['binary'] and receipt['source_phase']['checked']
    assert receipt['manager_review']['state']=='MERGED'
    lease=read('lease.json')
    assert receipt['monitored_registration']['lease_sha256']==sha((HERE/'lease.json').read_bytes())
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert receipt['monitored_registration']['samples']>0
    suite=receipt['phase_host_suite']
    assert suite['total']==suite['passed'] and suite['total']>4239 and suite['failed']==suite['skipped']==0
    assert suite['job_seconds']>0
    plans=receipt['retention_plan_reuse']
    assert plans['physical_revision']==base['publication_revision'] and plans['model_actions']==0
    for kind,actual in receipt['maintenance']['pools'].items():
        reused=plans['reused'][kind]
        assert actual['archived']==[reused['selected']] and actual['sha256']==reused['plan_sha256']
    boundary=read('parallel-source.json')
    assert boundary['frozen_native_commit']==receipt['runtime_source']
    assert boundary['both_packages']=={role:pub[role] for role in packages}
    assert boundary['native_files']==len(boundary['delta'])==16
    assert all(v['packaged']!=v['programmatic_source'] for v in boundary['delta'].values())
    types=boundary['node_program_types']
    qualified=json.loads((HERE.parents[3]/types['qualified_record']).read_bytes())
    assert types['source']==qualified['declaration_sha256']
    assert set(types['sealed'])==set(packages)
    for role,pin in types['sealed'].items():
        assert pin==packages[role]['client_files'][types['path']] and pin!=types['source']
    assert receipt['required_methods']==231 and receipt['declared_methods']==219 and len(receipt['pending_methods'])==12
    assert receipt['day']['day_owned_by']=='user' and receipt['day']['hours_executed']==0 and receipt['day']['source_verified']
    assert receipt['cold']['checked'] and not receipt['cold']['actually_executed']
    for pool in receipt['maintenance']['pools'].values():
        assert len(pool['archived'])==1 and pool['unchanged_bytes_and_inodes']
    print('Verified both supervised Node histories, migration, exact phase and stopped registration.')

if __name__=='__main__':
    verify()
