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
    assert run['physical_revision']==768 and run['lease_held_for_both'] and run['monitor_reaped']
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
            assert reader['parent']==sdk['parent'] and sdk['caller']=='programmatic'
            assert sdk['source_sha256']==sha((HERE.parent.parent/'serve-container-count-release-20261212/issued.json').read_bytes())
            assert (result['model_requests'],result['http_requests'])==(1,7)
            assert result['official_reader_sha256']==sha(raw('reader.json')) and result['sdk_capture_sha256']==sha(raw('sdk.json'))
            assert result['wire_sha256']==sha(raw('http.json.gz'))
    python=read('python-sdk.json')
    assert python['model_starts']==python['device_requests']==0 and set(python['roles'])==set(packages)
    for role,versions in python['roles'].items():
        assert set(versions)=={'2.8.1','2.33.0','3.42.1','3.55.1'}
        case=run['packages'][role]['metrics']
        with tarfile.open(HERE/'managed.http.tar.gz') as archive:
            live=json.load(archive.extractfile(role+'/reader.json'))
        for version,item in versions.items():
            assert item['version']==version and item['wire_sha256']==case['wire_sha256']
            assert item['proof']==case['answer'] and item['rejected_missing_parent']
            assert item['packaged_reader_sha256']==packages[role]['client_files']['tools/serve_responses/program_client.py']
            assert (item['id'],item['child'],item['parent'],item['frames'])==(live['id'],live['call_id'],live['parent'],live['count'])
    return packages


def check_generated_file():
    data=read('file-sdk.json')
    assert (data['evidence_level'],data['model_starts'],data['device_requests'])==(1,0,0)
    previous=HERE.parent.parent/'serve-program-python-progress-20261212'
    capture=previous/'wire.json.gz'
    assert data['source']==str(capture.relative_to(HERE.parents[3]))
    assert sha(capture.read_bytes())==data['wire_sha256'] and sha((previous/'execution.json').read_bytes())==data['receipt_sha256']
    raw=json.loads(gzip.decompress(capture.read_bytes()))
    run=json.loads((previous/'execution.json').read_bytes())['business']
    manifest={item['name']:item for item in run['requests']}
    names=['empty','committed','content']
    for name in names:
        assert manifest[name]['status']==200 and manifest[name]['sha256']==sha(raw[name].encode())
    assert json.loads(raw['empty'])['data']==[] and raw['content']=='X'
    file,=json.loads(raw['committed'])['data']
    assert set(data['versions'])=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for name,client in data['versions'].items():
        assert name.split('-',1)[1]==client['version'] and client['requests']==names
        assert client['file']==file['id'] and client['container']==file['container_id']==run['container']
        assert client['path']==file['path']=='/mnt/data/runs.txt' and client['bytes']==file['bytes']==1
        assert client['content_sha256']==manifest['content']['sha256']


def verify():
    check_generated_file()
    packages=check_managed()
    receipt=read('../issued.json')
    base=read('../../serve-container-count-release-20261212/issued.json')['publication']
    pub=receipt['publication']
    assert receipt['previous']==base and pub['publication_revision']==base['publication_revision']+2
    assert pub['status']=='PASS' and pub['desired']=='STOPPED' and pub['model_starts']==0
    assert pub['protected_files']==13 and pub['profile_budget_preserved']
    for role, pkg in packages.items():
        assert pkg['parent']==base[role] and pkg['manifest_sha256']==pub[role]
        assert pkg['manager']==receipt['source_phase']['commit']==receipt['manager_review']['headRefOid']
    assert pub['engine']==packages['primary']['binary'] and receipt['source_phase']['checked']
    assert receipt['manager_review']['state']=='MERGED'
    reuse=read('review-reuse.json')
    assert reuse['corrected_review']==receipt['source_phase']['commit'] and reuse['original_review']!=reuse['corrected_review']
    assert reuse['production_files_changed']==reuse['model_restarts_for_rebinding']==reuse['device_requests_for_rebinding']==0
    assert [n for n in reuse['source_delta'] if not n.startswith('docs/')]==['tests/server_conversation_state_test.cpp']
    failed=HERE.parent.parent/'serve-conversation-python-projection-20261212/phase-first.txt'
    assert '4246 tests, 4245 passed, 1 failed, 0 skipped' in failed.read_text() and sha(failed.read_bytes())==reuse['failed_receipt_sha256']
    for role,source in reuse['roles'].items():
        assert (source['native_inputs'],source['management_files'],source['client_files'],source['git_blobs_equal'])==(1148,170,13,True)
        assert source['engine']==packages[role]['binary'] and source['manifest']==pub[role]
        assert source['http_sha256']==read('managed.json')['packages'][role]['metrics']['wire_sha256']

    lease=read('lease.json')
    assert receipt['monitored_registration']['lease_sha256']==sha((HERE/'lease.json').read_bytes())
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert receipt['monitored_registration']['samples']>0
    suite=receipt['phase_host_suite']
    assert suite['total']==suite['passed'] and suite['total']>4239 and suite['failed']==suite['skipped']==0
    assert suite['job_seconds']>0
    plans=receipt['retention_plans']
    assert plans['physical_revision']==base['publication_revision'] and plans['model_actions']==0
    for kind,actual in receipt['maintenance']['pools'].items():
        reused=plans['reused'][kind]
        assert actual['archived']==[reused['selected']] and actual['sha256']==reused['plan_sha256']
    scope=read('../scope.json')
    freeze=read('../../serve-python-runtime-freeze-20261212/scope.json')
    assert receipt['runtime_source']==scope['native_and_client_commit']==freeze['frozen']
    measured=read('../device.json')
    assert (receipt['qualification']['capacity_http_requests'],measured['public_requests'])==(28,28)
    for role,pkg in packages.items():
        expected=freeze['roles'][role]
        assert len(expected['changes'])==17 and pkg['native_source']==expected['source']
        assert pkg['protocol']==expected['comparison']['candidate_protocol']
        assert pkg['binary']==scope['roles'][role]['preflight']['candidate_engine']
        reader=expected['reader']
        assert reader['frozen']==pkg['client_files'][reader['path']] and reader['frozen']!=reader['issued']
        assert scope['roles'][role]['configured']['inputs']==freeze['protocol_inputs_per_role']==1148
        assert pkg['native_source_count']==86 and pkg['source_files']==170
    assert {case['metrics']['official_node'] for case in read('managed.json')['packages'].values()}=={'6.34.0','7.47.0'}
    assert receipt['required_methods']==231 and receipt['declared_methods']==219 and len(receipt['pending_methods'])==12
    assert receipt['day']['day_owned_by']=='user' and receipt['day']['hours_executed']==0 and receipt['day']['source_verified']
    assert receipt['cold']['checked'] and not receipt['cold']['actually_executed']
    for pool in receipt['maintenance']['pools'].values():
        assert len(pool['archived'])==1 and pool['unchanged_bytes_and_inodes']
    print('Verified both supervised Node histories, migration, exact phase and stopped registration.')

if __name__=='__main__':
    verify()
