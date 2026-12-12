"""Verify both role-specific release builds, capacity observations and original HTTP offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(ROOT)]
from capacity_actor import check_stream
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_recovery import ledger, profile_live_reuse


def load(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_http(wire, sdk, issued):
    ids=[r['name'] for r in sdk['endpoint_receipts']]
    assert set(ids)==wire.keys() and len(ids)==len(wire)==sdk['requests']
    assert ids[:3]==['file','assistant','thread'] and ids[-4:]==['stream','message','foreign','passage']
    assert ids[3:-4]==['index-'+str(i) for i in range(len(ids)-7)] and 8<=len(ids)<=15
    assert json.loads(wire[ids[-5]])['status']=='completed'
    assert all(r['sha256']==sha(wire[r['name']].encode()) and
               r['http_status']==(404 if r['name']=='foreign' else 200) for r in sdk['endpoint_receipts'])
    run,msg,step,call,citation,count=check_stream(wire['stream'],sdk['file'])
    assert json.loads(wire['file'])['id']==sdk['file'] and json.loads(wire['assistant'])['id']==run['assistant_id']
    thread=json.loads(wire['thread'])
    assert thread['id']==sdk['thread']==msg['thread_id']==run['thread_id']
    assert thread['tool_resources']['file_search']['vector_store_ids']==[sdk['store']]
    assert msg==json.loads(wire['message']) and sdk['message']==msg['id']
    assert msg['run_id']==sdk['id']==run['id'] and (step['id'],call['id'])==(sdk['step'],sdk['call_id'])
    assert (citation,count,msg['content'][0]['text']['value'])==(sdk['citation'],sdk['events'],sdk['answer'])
    assert str(issued['publication_revision']) in sdk['answer'].replace(citation['text'],'')
    assert sdk['stored_matches'] and sdk['foreign_status']==404 and sdk['model_requests']==1
    passage=json.loads(wire['passage'])
    assert passage['id']==step['id'] and passage['run_id']==run['id']
    hit,=passage['step_details']['tool_calls'][0]['file_search']['results']
    assert hit['file_id']==sdk['file'] and hit['file_name']=='q4t-publication.txt'
    assert any('"publication_revision": '+str(issued['publication_revision']) in chunk['text'] for chunk in hit['content'])
    assert json.loads(wire['foreign'])['error']['code'] and sdk['file'] not in wire['foreign']


def main():
    prior=HERE.parent/'serve-python-runtime-release-20261212'
    issued=load(prior/'issued.json')['publication']
    previous=load(prior/'registration/packages.json')
    planned=load(HERE.parent/'serve-shell-provider-retry-20261213/next-package-inputs.json')
    scope,device,lease=[load(HERE/(n+'.json')) for n in ('scope','device','lease')]
    assert scope['previous_publication']==device['previous']==issued['publication_revision']==770
    assert scope['native_and_client_commit']=='545d8b96d182a7da34e676a23f6f15a30df8a6b8'
    assert len(planned['inputs'])==9 and len(planned['retained_role_differences'])==3
    initial=json.loads(gzip.decompress((HERE/'initial-stream.json.gz').read_bytes()))
    assert load(HERE/'initial-lease.json')['status']=='COMMAND_FAILED'
    assert ': keepalive' in initial['stream']
    check_stream(initial['stream'],initial['file'])
    for before,after in [('event: done',': missing'),('event: thread.message.delta','event: unrelated'),
                         (': keepalive','invalid')]:
        altered=initial['stream'].replace(before,after)
        try:
            check_stream(altered,initial['file'])
        except (AssertionError,ValueError):
            continue
        raise ValueError('Damaged stream accepted: '+before)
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
        assert device['lease_sha256']==sha((HERE/'lease.json').read_bytes()) and device['pid_samples']==len(samples)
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
            assert source['native_modified']==sorted(planned['inputs'])
            assert source['source_bundle_sha256']==sha((HERE/(role+'-source.bundle')).read_bytes())
            assert p==dict(planned['roles'][role]['comparison'],candidate_engine=program['engine'])
            assert source['registered_inputs']==scope['roles'][role]['configured']['inputs']==program['inputs']==1148
            assert p['registered_engine']==old['binary']!=mat['engine']==program['engine']
            assert mat['protocol']==program['protocol']==p['candidate_protocol'] and mat['ingress']==old['ingress_sha256']
            assert verified['status']=='PASS' and verified['source']==mat['source']
            assert verified['acceptance']==sha((HERE/(role+'-material.json')).read_bytes())
            version='q4t-profile-business-v'+('207' if role=='primary' else '206')
            pins=profile_live_reuse.INTEGRATED_RELEASES[version]
            assert pins['reviewed']==verified['profile_hashes'] and pins['acceptance']==verified['acceptance']
            assert len(verified['negative_controls'])==len(set(verified['negative_controls']))==54
            assert set(verified['profile_hashes'])==set(jobs[role])=={'primary','light'}
            for cap,job in jobs[role].items():
                prefix=role+'/'+cap+'/'
                sdk=item(prefix+'sdk.json')
                wire=json.loads(gzip.decompress(raw(prefix+'http.json.gz')))
                check_http(wire,sdk,issued)
                assert sdk['revision']==770 and sdk['source_sha256']==plan['source_sha256'] and sdk['capacity']==cap
                obs=mat['witnesses'][cap]
                assert {k:v for k,v in sdk.items() if k!='endpoint_receipts'}==obs['customer']==device['programs'][role][cap]
                assert job['status']=='PASS' and job['starts']==1 and job['model_exit']==0 and job['ports_free'] and job['registered_unchanged']
                assert job['model_requests']==1 and job['http_calls']==sdk['requests']+1
                assert job['engine']==obs['engine']==program['engine'] and job['protocol']==obs['protocol']==program['protocol']
                assert obs['model_pid']==job['pid'] and obs['lease_cleanup'] and obs['lease_sha256']==device['lease_sha256']
                assert obs['retained_profile_sha256']==old['profile_sha256'][cap]
                assert ledger.digest(obs)==pins['witnesses'][cap]
                assert job['customer_sha256']==obs['sdk_sha256']==sha(raw(prefix+'sdk.json'))
                assert job['wire_sha256']==obs['wire_sha256']==sha(raw(prefix+'http.json.gz'))
                for field,file in [('configuration','settings.wire'),('capabilities','capabilities.wire'),('normalized_arguments','process-arguments.json')]:
                    assert job[field]==sha(raw(prefix+file))
                assert item(prefix+'settings.wire')['runtime']['mtp_enabled']==(cap=='primary')
                assert item(prefix+'capabilities.wire')['protocol_source_sha256']==p['candidate_protocol']
                post_total+=job['http_calls']
    assert len(engines)==2 and device['public_requests']==post_total<=plan['maximum_public_requests']
    assert device['model_requests']==device['starts']==4
    print(f'Two distinct programs, four configured capacities and {post_total} public requests matched original HTTP.')


if __name__=='__main__':
    main()
