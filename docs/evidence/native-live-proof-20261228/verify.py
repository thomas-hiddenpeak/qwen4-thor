"""Verify public bindings and bounded results. Private inputs stay on Thor."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PAIR = HERE.parent/'native-release-pair-20261228'
CAPACITY = HERE.parent/'native-capacity-proof-20261228'
ORDER = [('primary','primary'),('fallback','primary'),('primary','light'),('fallback','light')]
if not __debug__:
    raise RuntimeError('Assertions required')


def read(path):
    return json.loads(path.read_bytes())


def pin(value):
    return re.fullmatch('[0-9a-f]{64}', value) is not None


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def validate(group, application):
    record = group['lease']
    assert record['released'] and record['status']=='COMPLETED' and record['child_returncode']==0
    assert not record['performance_acceptance'] and record['lease_inherited_by_child']
    assert record['compute_backend']=='nvml' and 0 < record['seconds'] < 1500
    nv = record['nvml_session']
    assert nv['status']=='OK' and nv['worker_reaped'] and nv['worker_returncode']==0
    assert nv['queries']==nv['completed_queries']==(190 if application else 162)
    assert set(record['sha256'])=={'events.jsonl','nvml-queries.jsonl','exit.json'}
    assert all(pin(d) for d in record['sha256'].values())
    assert pin(group['flight_sha256']) and pin(group['plan_sha256'])
    assert [(r['role'],r['profile']) for r in group['rows']]==ORDER
    assert len({r['pid'] for r in group['rows']})==4
    for r in group['rows']:
        regular = r['profile']=='primary'
        times = r['sample_offsets_us']
        values = r['available']
        assert len(times)==len(values)>=4 and times[0]==0 and times[-1]<120000000
        assert all(y-x>=1000000 for x,y in zip(times,times[1:]))
        assert r['threshold']==(121319879596 if regular else 114770886964)
        assert min(values[-4:])>=r['threshold']
        assert not any(min(values[i:i+4])>=r['threshold'] for i in range(len(times)-4))
        checks = r['memory']['checks']
        for name in ('before_metadata','before_allocations','before_ready'):
            m=checks[name]
            assert m['state']=='admitted' and m['headroom_bytes']==2*1024**3
            assert m['required_bytes']<=m['observed_available_bytes']<=m['observed_total_bytes']
        assert checks['before_allocations']['required_bytes']+512*1024**2==r['threshold']
        q=r['quota']
        assert q['enabled'] and not q['poisoned'] and 0<q['peak_bytes']<=q['limit_bytes']
        assert not q['physical_ram_limit'] and all(q[k]==0 for k in (
            'charged_bytes','live_bytes','pending_bytes','unknown_bytes','entries',
            'byte_rejections','entry_rejections','stream_rejections','contract_failures','backend_failures'))
        assert len(r['files'])==(21 if application else 12) and all(pin(v) for v in r['files'].values())
        assert {'model-identity.json','result.json','cleanup.json','configuration.wire',
                'capabilities.json','quota.json','available.jsonl','plan.json'}<=r['files'].keys()
        counts=r['counts']
        assert counts['starts']==counts['ingress_starts']==1 and 0<r['seconds']<300
        if application:
            assert counts['chats']==3 and counts['videos']==counts['embeddings']==1
            assert r['https']==5 and r['embedding']==32 and r['schema']==42
            assert r['media']==['red','blue']
            assert r['tool_digest']==digest(HERE.parents[1]/'SERVE_MEMORY_STOP_2026-11-03.md')
            assert r['files']['observed-args.json'] != r['previous_arguments_sha256']
        else:
            assert r['media_created']==201 and r['session_closed'] and r['recordings_enabled']
            assert r['returned_chat']=='42' and counts['chats']==counts['sdk_posts']==1
            assert r['conversation']==('created' if regular else 'recovered')
            assert r['other']==404 and r['terminal']==['response.failed']
            assert r['error_code']=='server_error' and r['cause']=='background_execution_interrupted'
            assert r['terminal_sha256']!=r['original_sha256']


def main():
    review=read(HERE/'review.json')
    candidates=read(HERE/'candidates.json')
    host=read(HERE/'host.json')
    assert review['images']==read(PAIR/'host.json')['verification']['report']
    assert review['sources']==read(PAIR/'source.json')['roles']
    assert review['capacity_sha256']==read(CAPACITY/'comparison.json')['receipt']['capacity_evidence_sha256']
    assert not review['deployment_authorized'] and 'live' not in review['retained']
    assert len(set(review['retained']))==16 and 'prompt_voice' in review['retained']
    validate(review['live'],False)
    validate(review['application'],True)
    assert read(HERE/'lease.json')==review['application']['lease']
    assert review['live']['lease']['sha256']['exit.json']!=review['application']['lease']['sha256']['exit.json']
    assert len({r['original_sha256'] for r in review['live']['rows']})==1
    assert host['prior_business_records']==4 and host['initial_voice_receipt_missing']
    assert host['registered']==dict(revision=796,desired='STOPPED',files=42,locks=5,unchanged=True)
    assert host['assertions']==dict(capacity=43,control=26,pair=47,images=50,old_directions=2)
    assert all(digest(HERE/(key+'.py.txt'))==v for key,v in host['drivers'].items())
    assert candidates['review']==digest(HERE/'review.json') and candidates['tool']==host['tool']
    assert candidates['independently_rebuilt'] and candidates['verified_profiles']==4
    assert candidates['files']==40 and len(set(candidates['rejected']))==48
    assert {'old-arguments','legacy-error','double-terminal','wrong-answer',
            'retained','changed-port','foreign-engine','wrong-owner','schema-strict',
            'tool-choice','follow-choice','follow-base','follow-assistant','follow-tool',
            'follow-order','embedding-dimensions'}<=set(candidates['rejected'])
    receipt=candidates['receipt']
    assert not any(receipt[k] for k in ('model_actions','managed_service_accepted','deployment_authorized'))
    assert receipt['forward_sha256'] != receipt['reverse_sha256']
    for role in ('primary','fallback'):
        row=receipt[role]
        assert row['images_sha256']==review['images'][role]['images_sha256']
        assert row['interruption_profiles']==3 and all(pin(v) for k,v in row.items() if k.endswith('_sha256'))
    assert receipt['primary']['manifest_sha256']!=receipt['fallback']['manifest_sha256']
    startup = read(HERE/'startup.json')
    direct = read(PAIR/'direct.json')
    assert not startup['dlopen_observed'] and startup['checked']==22
    assert len(startup['libraries'])==39 and startup['executables'].keys()==direct.keys()
    for name, files in startup['executables'].items():
        assert set(direct[name])<=set(files) and all(pin(startup['libraries'][f]) for f in files)
        assert not any(re.search('python|libnode|quickjs|libjvm|libperl|libruby',f,re.I) for f in files)
    print('Two strict leases, four native profiles, 40 private files, 22 ELF programs. No deployment.')


if __name__=='__main__':
    main()
