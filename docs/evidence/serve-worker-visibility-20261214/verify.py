"""Check the before/after CUDA probes, process isolation and one live structured response."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
E = D.parent/'serve-inference-contract-release-20261214'
F = D.parent/'serve-recovery-distribution-20261214'
MIB = 1024**2


def read(name):
    return json.loads((D/name).read_bytes())


def decompress(name):
    return gzip.decompress((D/(name+'.gz')).read_bytes())


def identity(sources):
    return sha256(''.join(f'{p}:{h}\n' for p,h in sorted(sources.items())).encode()).hexdigest()


native = read('native.json')
pair = read('registered.json')
issued = read(E/'issued.json')['publication']
build = decompress('build.log').decode()
raw = decompress('sources.json')
assert sha256(raw).hexdigest() == native['candidate_sources_sha256']
sources = json.loads(raw)
assert len(sources) == native['native_inputs'] == 1152
assert identity(sources) == native['candidate_protocol']
assert len(native['changed']) == 4
assert all('warning:' not in log and 'error:' not in log for log in (build,))
assert build.splitlines()[-1] == 'built ' + native['candidate_engine']
objects = [line.split()[1] for line in build.splitlines() if line.startswith('compiled ')]
assert len(objects)==17 and sorted(objects)==native['recompiled']
assert set(read('intermediates.json')) >= set(objects)
prior = sources.copy()
for name,(old,new) in native['changed'].items():
    assert old != new == sources[name] == sha256((ROOT/name).read_bytes()).hexdigest()
    prior[name] = old
assert prior == json.loads(gzip.decompress((D.parent/'serve-asset-transfer-20261214/sources.json.gz').read_bytes()))
assert identity(prior) == native['prior_protocol']
registered = {}
for role in ('primary','fallback'):
    before = pair[role]
    original = json.loads(gzip.decompress((F/(role+'-inputs.json.gz')).read_bytes()))
    registered[role] = original
    assert before['manifest'] == issued[role]
    assert identity(original) == before['protocol'] == read(E/'registration/packages.json')[role]['protocol']
    assert len(before['inputs']) == 4 and set(before['inputs']) >= native['changed'].keys()
    for path, pin in before['inputs'].items():
        assert pin == original[path]
        if path.endswith('.cpp') and path in native['changed']:
            assert 'CMakeFiles/q4t_server.dir/'+path+'.o' in objects
preview = read('preview.json')
primary, fallback = registered['primary'], registered['fallback']
assert preview['changes'] == {p:h for p,h in sources.items() if primary[p] != h}
assert len(preview['changes']) == 59
keep = {p:h for p,h in fallback.items() if primary[p] != h}
assert len(keep) == 3 and keep == preview['retained_fallback_inputs']
assert not keep.keys() & preview['changes'].keys()
assert preview['bindings']['candidate']['primary']['protocol_sha256'] == native['candidate_protocol']
assert preview['bindings']['candidate']['fallback']['protocol_sha256'] == identity(sources | keep)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert all(r['status'] == 'needs_review' for r in preview['transitions'])
assert len(preview['transitions']) == 6
result = read('result.json')
lease = read('lease.json')
worker = lease['nvml_session']
assert lease['status'] == 'COMPLETED'
assert lease['child_returncode'] == 0 and lease['compute_backend'] == 'nvml'
assert worker['worker_reaped'] and worker['status'] == 'OK'
events = [json.loads(l) for l in decompress('events.jsonl').splitlines()]
duration = events[-1]['monotonic'] - events[0]['monotonic']
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < duration < 420 and events[-1]['status'] == lease['status']
assert not any(row.get('conflicts') or row.get('unreadable_processes') for row in events)
queries = [json.loads(l) for l in decompress('nvml-queries.jsonl').splitlines()]
assert len(queries) == worker['completed_queries'] == worker['queries']
assert all(row['status']=='OK' and row['worker_pid']==worker['worker_pid'] for row in queries)
assert {tuple(row['pids']) for row in queries} == {(),(result['pid'],)}
assert result['registered_revision'] == 782 and result['registered_engine'] == issued['engine']
assert result['manifest'] == issued['primary'] and result['starts'] == 1
assert result['engine'] == native['candidate_engine'] and result['ingress'] == native['ingress']
assert result['protocol'] == native['candidate_protocol']
assert len(result['protected']) == issued['protected_files'] == 13
assert result['ports_free'] and result['protected_unchanged'] and result['model_exit'] == 0
domain = read('domain.json')
assert read('cleanup.json') == dict(removed=True,child=0,domain=domain['domain_id'])
business = read('business.json')
assert business['status']==result['status']=='PASS' and result['business']==business
assert business['pid']==result['pid'] and business['ready']==[200,200]
assert not any(business['events'].values())
assert business['chat']==dict(status=200,reply=dict(answer=42))
request=read('request.json')
schema=request['response_format']['json_schema']
assert schema['strict'] is True and schema['schema']['properties']['answer']['const']==42
answer=read('chat.wire')['choices'][0]
assert answer['finish_reason']=='stop' and json.loads(answer['message']['content'])=={'answer':42}
unit=(D/'unit.log').read_text().splitlines()
assert unit[-1]=='26 tests, 26 passed, 0 failed, 0 skipped'
assert len({row for row in unit if row.startswith('[PASS] ')})==26
media=(D/'media.log').read_text()
assert media.endswith('OK\n') and media.count(' ... ok\n')==4
early=read('early-lease.json')
assert early['status']=='COMPLETED' and early['child_returncode']==0 and early['compute_backend']=='nvml'
nvml=early['nvml_session']
samples=[json.loads(v) for v in decompress('early-nvml-queries.jsonl').splitlines()]
assert nvml['worker_reaped'] and nvml['status']=='OK'
assert nvml['queries']==nvml['completed_queries']==len(samples)>0
assert all(s['status']=='OK' and not s['pids'] and s['worker_pid']==nvml['worker_pid'] for s in samples)
extra=[json.loads(v) for v in decompress('early-events.jsonl').splitlines()]
assert extra[0]['event']=='lease_acquired' and extra[-1]['event']=='lease_released'
assert extra[-1]['status']=='COMPLETED' and not any(s.get('conflicts') or s.get('unreadable_processes') for s in extra)
elapsed=extra[-1]['monotonic']-extra[0]['monotonic']
assert 0<elapsed<70
for tag in ('before','after'):
    expected=['unset','0','1'] if tag=='before' else ['empty','100','-1']
    for suffix in ('','-early'):
        lines=[v.split() for v in (D/(tag+suffix+'.txt')).read_text().splitlines()]
        workers=['worker-'+str(n) for n in range(12)]
        more=[] if suffix else ['sip','webrtc','sip-media']
        assert [v[0] for v in lines]==['initial',*workers,*more,'final']
        assert lines[0][1:]==lines[-1][1:] and lines[0][2:]==['0','0','1','clean']
        assert len({v[1] for v in lines})==len(lines)-1
        for name,pid,mask,code,count,env in lines[1:-1]:
            assert int(pid)>1 and env=='clean'
            if suffix or name in more:
                assert [mask,code,count]==expected
            else:
                # Under the address-space limit both versions report allocation
                # failure, which cannot establish whether a device is visible.
                assert mask==expected[0] and [code,count]==['2','-1']
print(f'30 contracts, 15 exec environments per version, structured HTTP, {duration:.1f}s + {elapsed:.1f}s.')
print('The 12 post-limit allocation failures in each version are inconclusive for visibility.')
