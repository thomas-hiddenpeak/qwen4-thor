"""Replay admission and independent HTTP and lease checks. No device queries."""
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT),str(HERE)]
from compare import compare, manifest
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.examples.chat_client import read_json, read_sse
from tools.serve_recovery import ledger, profile_memory, profile_policy


def read(name):
    return json.loads((HERE/name).read_bytes())


def verify():
    assert compare()==read('compare.json')
    base=manifest('primary')
    reg=base['recovery_profiles']
    plan=read('plan.json')
    assert plan['engine']==reg['identity']['binary_sha256']
    raw=gzip.decompress((HERE/'fixture.json.gz').read_bytes())
    assert sha256(raw).hexdigest()==plan['fixture']
    expected=manifest('primary')
    expected['recovery_profile_policy']=plan['policy']
    for name,digest in plan['source'].items():
        expected['files']['source/'+name]=digest
    assert json.loads(raw)==expected
    device=read('device.json')
    assert device['publication']==782 and device['desired']=='STOPPED' and not any(device['active'].values())
    assert len(device['protected'])==13
    assert plan['policy']==dict(base['recovery_profile_policy'],minimum_light_seconds=60,
                                cooldown_seconds=60,recovery_seconds=30)
    assert plan['required']=={k:v['startup_required_bytes'] for k,v in reg['qualifications'].items()}
    for name,digest in plan['source'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest()==digest
    lease=read('lease.json')
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
    events=[json.loads(line) for line in gzip.decompress((HERE/'events.jsonl.gz').read_bytes()).splitlines()]
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['status']=='COMPLETED' and not any(r.get('conflicts') for r in events)
    assert 0<events[-1]['monotonic']-events[0]['monotonic']<plan['limits']['seconds']
    samples=[json.loads(line) for line in gzip.decompress((HERE/'nvml.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease,samples)
    assert samples[-1]['pids']==[]
    observed={pid for r in samples for pid in r['pids']}
    records=[read(name+'.json') for name in ('first','resumed')]
    first,second=records
    intent=read('intent.json')
    state=intent['policy']
    receipt=intent['receipt']
    assert receipt['durable'] and not receipt['replayed']
    assert receipt['policy_sha256']==profile_policy.digest(state)
    assert receipt['id']==state['pending']['request_id']
    assert state['pending']['source_generation']==1 and state['pending']['target']=='primary'
    assert state['history']==first['policy']['history']+[state['pending']]
    assert first['policy']['pending'] is None
    profile_policy.transition(first['policy'],state)
    detector=profile_memory.Detector(reg,plan['policy'])
    for snap in intent['samples']:
        result=detector.assess('light',snap,int(snap['sampled_monotonic']*ledger.SECOND))
    assert result==dict(target='primary',reason='sustained_memory_recovery')
    assert second['policy']['pending']==state['pending']
    for name in ('history','not_before_ns','light_since_ns','completed_generation',
                 'registry_sha256','profiles','configuration','selected'):
        assert second['policy'][name]==state[name]
    assert len(state['history'])==2 and second['policy']['revision']>state['revision']
    limits=plan['limits']
    ids=set()
    for number, row in enumerate(records,1):
        assert row['ready']['business_ready'] and row['ready']['model_generation']==number
        assert len(row['models'])==1 and row['models'][0][0]==row['ready']['model_pid'] in observed
        assert row['ports_free'] and row['all_reaped'] and row['returncode']==0
        assert row['stopped']==dict(controller=number, gateway=number,model=number)
        assert 0<row['held']<=limits['max_hold_mib']*(1<<20)
        assert row['held']==(len(row['free'])-1)*limits['chunk_mib']*(1<<20)
        assert min(row['free'])>=limits['floor_mib']*(1<<20)
        assert plan['required']['light']<=min(row['prelaunch'])<=max(row['prelaunch'])<plan['required']['primary']
        actual=profile_policy.validate(row['policy'])
        assert actual['selected']=='light' and actual['completed_generation']==1
        assert actual['configuration']==plan['policy']
        assert actual['registry_sha256']==state['registry_sha256']
        assert len(row['chats'])==number
        for i, chat in enumerate(row['chats']):
            name=('after' if i else str(number))+'.wire'
            raw=(gzip.decompress((HERE/'2.wire.gz').read_bytes()) if name=='2.wire'
                 else (HERE/name).read_bytes())
            stream=number==2 and not i
            assert chat['body']['stream'] is stream
            output=(read_sse if stream else read_json)(BytesIO(raw))
            assert output.id==chat['id'] and output.id not in ids
            assert output.finish_reason=='stop' and output.message['content'].strip()==chat['answer']=='42'
            ids.add(output.id)
    assert len(ids)==limits['public_chats']==3 and limits['starts']==2
    assert first['models']!=second['models']
    free=second['prelaunch'][-1]
    assert profile_memory.cold(reg,state,dict(total_bytes=128<<30,available_bytes=free))==dict(
        ready=True,target='light',reason='resume_light')
    for name in ('unit','regression','host'):
        log=(HERE/(name+'.log')).read_text()
        assert re.search(r'^Ran [1-9][0-9]* tests in .+\n\s*OK\s*\Z',log,re.M)
    assert 'FAILED (failures=3)' in gzip.decompress((HERE/'before.log.gz').read_bytes()).decode()
    host=(HERE/'host-unprivileged.log').read_text()
    assert len(re.findall(r'^test_.+ \.\.\. ok$',host,re.M))==8
    assert host.count('explicit root CPU validation required')>=3
    print('Pending promotion replay passed for two package identities and two real generations.')


if __name__=='__main__':
    verify()
