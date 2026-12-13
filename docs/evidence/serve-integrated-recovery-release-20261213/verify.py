"""Verify both role-specific release builds, capacity observations and original HTTP offline."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(ROOT)]
from capacity_actor import check_http, READER
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_recovery import ledger, profile_live_reuse


def load(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def changed_responses(wire, sdk):
    """Check the semantic assertions even when the altered response has a matching digest."""
    msg = json.loads(wire['message'])
    wrong_message = dict(msg, run_id='run_wrong')
    cases = {'message': json.dumps(wrong_message), 'bad_thread': '{"error":{"param":"top_p"}}',
             'step': json.dumps(dict(json.loads(wire['step']), thread_id='another-thread')),
             'stream': wire['stream'].replace('event: thread.run.completed', 'event: thread.run.failed')}
    for name, changed in cases.items():
        assert changed != wire[name]
        candidate = copy.deepcopy(sdk)
        row, = [r for r in candidate['endpoint_receipts'] if r['name'] == name]
        row['sha256'] = sha(changed.encode())
        try:
            check_http(dict(wire, **{name: changed}), candidate)
        except (AssertionError, ValueError):
            continue
        raise ValueError('Incorrect service response accepted: ' + name)


def main():
    prior=HERE.parent/'serve-assistants-terminal-release-20261213'
    issued=load(prior/'issued.json')['publication']
    previous=load(prior/'registration/packages.json')
    planned=load(HERE.parent/'serve-host-trigger-admission-20261213/release-inputs.json')
    scope,device,lease=[load(HERE/(n+'.json')) for n in ('scope','device','lease')]
    assert scope['previous_publication']==device['previous']==issued['publication_revision']==774
    assert scope['native_and_client_commit']=='2edcb0fc4b8b346bbf1f8d1e999dcbece5ff1263'
    assert planned['baseline']==774 and planned['native_main']==scope['native_and_client_commit']
    assert len(planned['changes'])==28 and len(planned['role_specific_sources'])==3
    initial=load(HERE/'initial-attempt.json')
    assert initial['returned_status']==400 and initial['field']=='max_completion_tokens' and initial['requested']==192
    original=(HERE/'initial.http.json.gz').read_bytes()
    assert initial['original_http']==sha(original)
    failure=json.loads(gzip.decompress(original))
    bad,=[row for row in failure['receipts'] if row['name']=='next_run']
    assert bad['http_status']==400 and json.loads(bad['request'])['max_completion_tokens']==192
    assert json.loads(failure['wire']['next_run'])['error']['param']=='max_completion_tokens'
    assert initial['completed_handover'] and initial['registered_unchanged'] and initial['model_exit']==0
    with tarfile.open(HERE/'capacity.wire.tar.gz','r:gz') as data:
        def raw(name):
            return data.extractfile(name).read()
        def item(name):
            return json.loads(raw(name))
        jobs,plan=item('executions.json'),item('plan.json')
        samples=[json.loads(x) for x in raw('nvml-queries.jsonl').splitlines()]
        verify_lease_samples(lease,samples)
        pids={j['pid'] for g in jobs.values() for j in g.values()}
        assert len(pids)==4 and {p for row in samples for p in row['pids']}==pids and not samples[-1]['pids']
        assert lease['status']=='COMPLETED' and lease['nvml_session']['worker_reaped']
        assert device['lease_sha256']==sha((HERE/'lease.json').read_bytes()) and device['pid_samples']==len(samples)
        assert plan['sdk_actor_sha256']==sha((HERE/'reader.mjs').read_bytes())
        assert plan['actor_sha256']==sha((HERE/'capacity_actor.py').read_bytes())
        assert plan['source_sha256']==sha((prior/'issued.json').read_bytes())
        assert set(scope['roles'])==set(jobs)==set(device['programs'])=={'primary','fallback'}
        post_total=0
        engines=set()
        for role in ('primary','fallback'):
            old=previous[role]
            source=scope['roles'][role]['source']
            p=scope['roles'][role]['preflight']
            mat=load(HERE/(role+'-material.json'))
            verified=load(HERE/(role+'-verification.json'))
            program=plan['programs'][role]
            engines.add(program['engine'])
            assert source['registered_manifest']==p['manifest']==mat['previous_manifest']==issued[role]
            assert source['parent']==old['native_source']!=source['source']==program['source']==mat['source']
            assert set(source['native_modified']).isdisjoint(source['native_added'])
            assert sorted(source['native_modified']+source['native_added'])==sorted(planned['changes'])
            assert source['build_and_source_files']==sorted([*planned['changes'],'tests/server_owned_mps_client_test.cpp'])
            assert source['source_bundle_sha256']==sha((HERE/(role+'-source.bundle')).read_bytes())
            assert p['revision']==774 and p['program_identity']=='changed' and p['candidate_engine']==program['engine']
            assert p['registered_protocol']==old['protocol']!=p['candidate_protocol']
            assert p['manifest']==planned['roles'][role]['manifest'] and len(p['schemas'])==11
            assert {n:v for n,v in p['schemas'].items() if v['changed']}==planned['roles'][role]['schemas']
            assert set(p['registered_capacity_records'])=={'primary','light'}
            assert source['retained_role_differences']==planned['role_specific_sources']
            assert source['registered_inputs']==1148 and scope['roles'][role]['configured']['inputs']==program['inputs']==1151
            assert p['registered_engine']==old['binary']!=mat['engine']==program['engine']
            assert mat['protocol']==program['protocol']==p['candidate_protocol'] and mat['ingress']==old['ingress_sha256']
            assert verified['status']=='PASS' and verified['source']==mat['source']
            assert verified['acceptance']==sha((HERE/(role+'-material.json')).read_bytes())
            version='q4t-profile-business-v'+('211' if role=='primary' else '210')
            pins=profile_live_reuse.INTEGRATED_RELEASES[version]
            delta=planned['changes']['src/server/chat_tool_history.cpp']
            assert pins['tool_history_sources']==[delta['parent'],delta['candidate']]==[mat['history_change'][k] for k in ('parent','candidate')]
            assert pins['reviewed']==verified['profile_hashes'] and pins['acceptance']==verified['acceptance']
            assert len(verified['negative_controls'])==len(set(verified['negative_controls']))==72
            assert set(verified['profile_hashes'])==set(jobs[role])=={'primary','light'}
            for cap,job in jobs[role].items():
                prefix=role+'/'+cap+'/'
                sdk=item(prefix+'sdk.json')
                wire=json.loads(gzip.decompress(raw(prefix+'http.json.gz')))
                check_http(wire,sdk)
                if cap == 'primary':
                    changed_responses(wire, sdk)
                assert sdk['reader_sha256']==old['client_files'][READER]
                assert sdk['official_node']==('6.34.0' if role=='primary' else '7.47.0')
                assert sdk['revision']==774 and sdk['source_sha256']==plan['source_sha256'] and sdk['capacity']==cap
                obs=mat['witnesses'][cap]
                assert {k:v for k,v in sdk.items() if k!='endpoint_receipts'}==obs['customer']==device['programs'][role][cap]
                assert job['status']=='PASS' and job['starts']==1 and job['model_exit']==0 and job['ports_free'] and job['registered_unchanged']
                assert job['model_requests']==2 and job['http_calls']==sdk['requests']+1
                assert job['engine']==obs['engine']==program['engine'] and job['protocol']==obs['protocol']==program['protocol']
                assert obs['model_pid']==job['pid'] and obs['lease_cleanup'] and obs['lease_sha256']==device['lease_sha256']
                assert obs['retained_profile_sha256']==old['profile_sha256'][cap]
                assert ledger.digest(obs)==pins['witnesses'][cap]
                assert job['customer_sha256']==obs['sdk_sha256']==sha(raw(prefix+'sdk.json'))
                assert job['wire_sha256']==obs['wire_sha256']==sha(raw(prefix+'http.json.gz'))
                for field,file in [('configuration','settings.wire'),('capabilities','capabilities.wire'),('normalized_arguments','process-arguments.json')]:
                    assert job[field]==sha(raw(prefix+file))
                runtime=item(prefix+'settings.wire')['runtime']
                assert runtime['mtp_enabled']==(cap=='primary')
                quota=item(prefix+'settings.wire')['cuda_allocation_quota']
                assert quota['enabled'] and quota['requested_mib']=='auto' and quota['effective_limit_bytes']>0
                assert quota['physical_ram_limit'] is False and quota['scope']=='process_requested_cuda_bytes'
                caps=item(prefix+'capabilities.wire')
                assert caps['protocol_source_sha256']==p['candidate_protocol']
                assert caps['template']['tool_history_source_sha256']==delta['candidate']
                post_total+=job['http_calls']
    assert len(engines)==2 and device['public_requests']==post_total<=plan['maximum_public_requests']
    assert device['model_requests']==8 and device['starts']==4 and post_total==56
    for role in ('primary','fallback'):
        frozen=planned['roles'][role]
        assert frozen['matching_client_readers']==13 and len(frozen['service_delta'])==8
        assert set(frozen['schemas'])=={'schemas/config.json','schemas/openapi.json'}
    print(f'Two distinct programs, four configured capacities and {post_total} public requests matched original HTTP.')


if __name__=='__main__':
    main()
