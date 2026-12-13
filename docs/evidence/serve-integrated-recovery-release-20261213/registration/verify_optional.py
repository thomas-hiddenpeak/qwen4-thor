"""Replay the opt-in private MPS profile, context recovery and typed same-thread response."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0]=[str(HERE), str(ROOT)]
from tools.evalscope.nvml_process_query import verify_lease_samples
from typed_followup import check as check_thread


def check():
    summary=json.loads((HERE/'optional-mps.json').read_bytes())
    assert hashlib.sha256((HERE/'optional-mps.tar.gz').read_bytes()).hexdigest()==summary['archive_sha256']
    with tarfile.open(HERE/'optional-mps.tar.gz') as archive:
        def raw(name): return archive.extractfile(name).read()
        def get(name): return json.loads(raw(name))
        def sha(name): return hashlib.sha256(raw(name)).hexdigest()
        source,service = get('combined/result.json'),get('recovery-02/result.json')
        solo=get('typed-03/result.json')
        typed=get('cross-recovery-04/result.json')
        stopped=get('recovery-02/stopped-state.json')
        seal,original = get('qualification.verified.json'),get('qualification.json')
        assert original['bundle']!=seal['bundle']==summary['manifest_sha256']
        assert sha('qualification.json')==seal['original_input_sha256']
        assert original['engine_manifest']==seal['engine_manifest']
        assert not summary['registered_as_default'] and summary['physical_limit'] is False
        ordinary=json.loads((HERE/'packages.json').read_bytes())['primary']
        assert seal['engine']==source['engine']==ordinary['binary']
        assert seal['ordinary_primary']==ordinary['manifest_sha256']
        assert seal['manager']==ordinary['manager'] and seal['protocol']==ordinary['protocol']
        assert seal['capacity']['owned_cuda_mps_limit_mib']==seal['capacity']['cuda_allocation_limit_mib']==98304
        assert seal['capacity']['owned_cuda_mps_next_client_limit_mib']==1
        assert source['management']==json.loads((HERE.parent.parent/'serve-host-trigger-admission-20261213/release-inputs.json').read_bytes())['optional_mps_sources']
        quota=get('combined/config.json')['cuda_allocation_quota']
        assert quota['effective_limit_bytes']==98304<<20 and quota['requested_mib']==98304
        assert not quota['physical_ram_limit'] and source['business']==['42','42']
        assert service['qualification']==seal and [a['tag'] for a in service['answers']]==['before','recovered_json','recovered_sse']
        assert all(a['answer'].strip()=='42' for a in service['answers'])
        assert service['first_reclaimed'] and typed['ports_free'] and service['ready_recovery_seconds']>0
        assert stopped['generations']=={'gateway':1,'controller':1,'model':2}
        assert stopped['desired']=='STOPPED' and not any(stopped['active'].values())
        assert typed['ledger_stopped']['desired']=='STOPPED' and typed['ledger_ready']['generations']=={'controller':1,'gateway':1,'model':2}
        assert source['exit']==service['exit']==0 and not source['remaining_mps'] and not service['remaining_mps']
        assert source['protected_unchanged'] and service['protected_unchanged'] and source['protected']==service['protected']
        assert len(service['protected'])==13
        assert source['status']==typed['status']=='OBSERVED' and service.get('status')!='OBSERVED'
        assert b'FileNotFoundError' in raw('recovery-02/client-error.log')
        assert typed['first_reclaimed'] and typed['ready_recovery_seconds']>0
        ready={t['status']['model_generation']:t['status'] for t in typed['transitions'] if t['status'].get('business_ready')}
        assert set(ready)=={1,2} and ready[1]['model_pid']!=ready[2]['model_pid']
        assert all(ready[1][key]==ready[2][key] for key in ('guardian_pid','controller_pid','gateway_pid'))
        assert service['drain']['kernel_echild'] and typed['drain']['kernel_echild']
        assert typed['protected_unchanged'] and typed['protected']==service['protected'] and not typed['remaining_mps']
        for role in ('model','server','owner','control'):
            assert service['first'][role]['pid']!=service['second'][role]['pid']
        observed=check_thread(json.loads(gzip.decompress(raw('cross-recovery-04/typed-history.http.json.gz'))))
        assert observed==typed['typed_history'] and observed['requests']==7 and observed['generations']==2
        assert solo['status']=='OBSERVED' and solo['ledger_ready']['generations']['model']==1
        assert solo['typed_history']==check_thread(json.loads(gzip.decompress(raw('typed-03/typed-history.http.json.gz'))))
        for name,status in [('observation','COMMAND_FAILED'),('recovery','COMMAND_FAILED'),('solo','COMPLETED'),('typed','COMPLETED')]:
            lease=get(name+'/exit.json')
            samples=[json.loads(s) for s in raw(name+'/nvml-queries.jsonl').splitlines()]
            assert lease['status']==status
            if status=='COMPLETED':
                verify_lease_samples(lease,samples)
            else:
                assert lease['child_returncode']!=0 and lease['compute_backend']=='nvml'
                session=lease['nvml_session']
                assert session['status']=='OK' and session['shutdown']['status']=='OK'
                assert len(samples)==session['queries']==session['completed_queries']>0
                assert len({v['request_id'] for v in samples})==len(samples)
                assert all(v['status']=='OK' and v['worker_pid']==session['worker_pid'] for v in samples)
            assert lease['status']==status and lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
            assert not samples[-1]['pids']
            assert sha(name+'/exit.json')==summary['leases'][name]
            if name=='recovery':
                pids={p for v in samples for p in v['pids']}
                assert all(service[g][role]['pid'] in pids for role in ('model','server') for g in ('first','second'))
            elif name=='solo':
                assert any(solo['first']['model']['pid'] in v['pids'] for v in samples)
            elif name=='typed':
                assert all(any(typed[g][role]['pid'] in v['pids'] for v in samples) for g in ('first','second') for role in ('server','model'))
            else:
                ready,=[ev for ev in source['events'] if ev['name']=='ready']
                assert any(ready['model']['pid'] in v['pids'] for v in samples)
        assert summary['model_starts']==6 and summary['model_generations']==9
        assert sha('cross-recovery-04/typed-history.http.json.gz')==summary['typed_history_sha256']
        assert summary['recovery_seconds']==typed['ready_recovery_seconds'] and summary['prior_recovery_seconds']==service['ready_recovery_seconds']
    return summary


if __name__=='__main__':
    report=check()
    print('Verified the explicit private MPS package, two model generations, normal cleanup and a stored refusal follow-up.')
