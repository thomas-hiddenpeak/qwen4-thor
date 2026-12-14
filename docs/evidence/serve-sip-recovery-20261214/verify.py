"""Verify recorded CPU, Thor kernel, entry and TLS results without a GPU."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
BASE = D.parent / 'serve-memory-observation-20261214'
FREEZE = D.parent / 'serve-recovery-distribution-20261214'
ISSUED = D.parent / 'serve-inference-contract-release-20261214'
LIVE = D.parent / 'serve-live-address-space-20261214'


def read(path):
    return json.loads((D / path).read_bytes())


def unpack(path):
    return gzip.decompress((D / (str(path) + '.gz')).read_bytes())


def identity(files):
    return sha256(''.join(f'{k}:{v}\n' for k, v in sorted(files.items())).encode()).hexdigest()


previous = read(BASE / 'native.json')
native, first = read('native.json'), read('first-native.json')
prior = json.loads(unpack(BASE / 'sources.json'))
sources = unpack('sources.json')
assert sha256(sources).hexdigest() == native['candidate_sources_sha256']
sources = json.loads(sources)
assert len(sources) == native['native_inputs'] == 1152
assert identity(prior) == native['prior_protocol'] == previous['candidate_protocol']
assert previous['lib'] == native['previous_archive']
assert previous['candidate_engine'] == native['prior']
changed = {k: [prior[k], v] for k, v in sources.items() if prior[k] != v}
assert changed == first['changed'] == native['changed']
assert set(changed) == {'src/server/' + name for name in (
    'chat_http.cpp', 'sip_service.cpp', 'sip_child.cpp', 'sip_child.h', 'sip_outbound_call.cpp')}
assert all(sha256((ROOT/k).read_bytes()).hexdigest() == v[1] for k, v in changed.items())
assert identity(sources) == first['candidate_protocol'] == native['candidate_protocol']
assert native['lib'] == first['lib']
assert native['ingress'] == previous['ingress'] != first['ingress']
assert native['retained'] == previous['retained']
missing = {o for o in previous['recompiled'] if not o.startswith('CMakeFiles/q4t_server.dir/')}
assert len(missing) == 6 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in missing
assert set(native['recompiled']) == set(first['recompiled']) | missing
assert set(first['retained']) - set(native['retained']) == missing
intermediate = read('intermediates.json')
for tag, descriptor, count in [('first-', first, 12), ('', native, 18)]:
    log = (D/'first-build.log').read_text() if tag else unpack('build.log').decode()
    assert 'warning:' not in log and 'error:' not in log
    assert log.splitlines()[-1] == 'built ' + descriptor['candidate_engine']
    compiled = [s.split()[1] for s in log.splitlines() if s.startswith('compiled ')]
    assert len(compiled) == len(set(compiled)) == count
    assert sorted(compiled) == descriptor['recompiled']
    assert set(compiled) <= intermediate.keys()
    assert intermediate[('first/' if tag else '') + 'q4t'] == descriptor['candidate_engine']
assert intermediate['libq4t_server.a'] == native['lib']
for prefix, fault, message in [('entry-', 'SIGSEGV', 'Invalid web search deployment policy'),
                               ('entry-late-', 'SIGBUS', 'Invalid file input policy')]:
    assert 'received signal ' + fault in (D/(prefix+'first.log')).read_text()
    for version in ('prior', 'final'):
        text = (D/(prefix+version+'.log')).read_text()
        assert message in text and 'exited with code 01' in text and 'received signal' not in text

preview = read('preview.json')
primary, fallback = (json.loads(unpack(FREEZE/(role+'-inputs.json'))) for role in ('primary','fallback'))
assert primary['src/server/sip_service.cpp'] == fallback['src/server/sip_service.cpp'] == prior['src/server/sip_service.cpp']
assert preview['changes'] == {k:v for k,v in sources.items() if v != primary[k]}
kept = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(kept) == 3 and kept == preview['retained_fallback_inputs']
assert not kept.keys() & preview['changes'].keys() and len(preview['changes']) == 63
candidate = preview['bindings']['candidate']
assert identity(sources) == candidate['primary']['protocol_sha256']
assert identity(sources | kept) == candidate['fallback']['protocol_sha256']
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [v['status'] for v in preview['transitions']] == ['needs_review'] * 6

inventory = read('inventory.json')
assert not inventory['errors'] and inventory['inventory_current']
assert inventory['mutation_checks'] == 41 and inventory['reviewed_source_anchors'] == 1455
harness = (D/'first-owner.log').read_text()
assert 'FAILED (errors=5)' in harness
assert re.search(r'^test_config_distinguishes_unknown_trace_metrics_and_optional_media_health .* ok$', harness, re.M)
cases = set()
for path, count in [('owner.log', 13), ('revocation.log', 1), ('lifetime.log', 1)]:
    log = (D/path).read_text()
    names = re.findall(r'^(test_\w+) .* ok$', log, re.M)
    assert len(names) == count and not set(names).intersection(cases)
    assert log.strip().endswith('OK')
    cases.update(names)
assert len(cases) == 15
for name in re.findall(r'^ERROR: (test_\w+)', harness, re.M):
    assert name in cases
for version in ('before','after'):
    kernel = read('kernel-'+version+'.json')
    assert kernel['removed'] and kernel['owner_exit'] == 0 and not any(kernel['memory'].values())
    low, high = kernel['samples']
    assert low['owner_pid'] == high['owner_pid']
    assert [r['phase'] for r in (low,high)] == ['three_tasks','restored']
    assert all(r['health']['configured'] == 2 for r in (low,high))
    if version == 'before':
        assert all(r['health']['ready'] == 1 and r['health']['activation_failures'] == 1
                   and r['tasks'] == 3 and r['refused'] == 1 for r in (low,high))
        assert sorted(n for _,n in low['processes']) == [1,2]
    else:
        assert all(r['refused'] == 2 and r['health']['activation_failures'] == 2 for r in (low,high))
        assert low['health']['ready'] == 0 and low['processes'] == [[low['owner_pid'], 2]]
        assert high['health']['ready'] == high['health']['recovery_attempts'] == 2
        assert sorted(n for _,n in high['processes']) == [1,1,4]

issued = read(ISSUED / 'issued.json')['publication']
for prefix, expected in [('first-', 'COMMAND_FAILED'), ('', 'COMPLETED')]:
    result = read(prefix+'result.json')
    lease = read(prefix+'lease.json')
    nvml = lease['nvml_session']
    assert lease['status'] == expected and lease['child_returncode'] == int(bool(prefix))
    assert lease['compute_backend'] == 'nvml' and nvml['worker_reaped'] and nvml['status'] == 'OK'
    events = [json.loads(s) for s in unpack(prefix+'events.jsonl').splitlines()]
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == expected and not any(
        r.get('conflicts') or r.get('unreadable_processes') for r in events)
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
    queries = [json.loads(s) for s in unpack(prefix+'nvml-queries.jsonl').splitlines()]
    assert len(queries) == nvml['queries'] == nvml['completed_queries'] == (4 if prefix else 38)
    assert all(q['status']=='OK' and q['worker_pid']==nvml['worker_pid'] for q in queries)
    assert {tuple(q['pids']) for q in queries} == ({()} if prefix else {(),(result['pid'],)})
    assert result['registered_revision'] == 782 and result['registered_engine'] == issued['engine']
    assert result['manifest'] == issued['primary'] and len(result['protected']) == 13
    assert result['protected_unchanged'] and result['ports_free'] and result['starts']==1
    assert result['worker_sha256'] == read(LIVE/'candidate.json')['binaries']
    if prefix:
        assert result['model_exit'] == -7 and result['engine'] == first['candidate_engine']
        assert result['status'] == 'INCOMPLETE' and 'business' not in result
assert result['status']=='PASS' and result['model_exit']==0
assert result['engine']==native['candidate_engine'] and result['ingress']==native['ingress']
assert result['protocol']==native['candidate_protocol']
assert result['protected']==read('first-result.json')['protected']
business=read('business.json')
assert result['business']==business and business['sdk']=='7.47.0'
steps=business['steps']
assert [s['label'] for s in steps]==['initial','degraded','restored','complete']
assert len({s['ingress_pid'] for s in steps})==1
assert all(s['model_pid']==result['pid'] and s['http_ready']==200 for s in steps)
assert all(s['sip']['configured']==2 and s['sip']['webhook_failures']==s['sip']['activation_failures']==0 for s in steps)
assert [[s['sip'][field] for s in steps] for field in
        ('ready','worker_losses','recovery_attempts','webhooks_delivered')]==[
            [2,1,2,2],[0,1,1,1],[0,0,1,1],[0,0,1,2]]
calls=business['calls']
assert len(calls)==len({call['event'] for call in calls})==len({call['body_sha256'] for call in calls})==2
assert set(business['before'])==set(business['after'])=={str(c['port']) for c in calls}
for index,c in enumerate(calls):
    assert c['verified_call_id'] and c['disposition']==[180,486,'ACK']
    assert c['type']=='live.transport.incoming'
    assert c['control']==dict(foreign=404,invalid=400,owner=200,empty=True,retired=404)
    assert (business['before'][str(c['port'])]!=business['after'][str(c['port'])])==bool(index)
    label='chat'+str(index+1)
    request, reply=read(label+'.json'),read(label+'.wire')
    assert request['temperature']==0 and request['seed']==42 and request['model']==reply['model']
    assert business[label]==dict(status=200,answer='42',tenant='alpha')
    assert reply['choices'][0]['finish_reason']=='stop' and reply['choices'][0]['message']['content']=='42'
assert 'FAIL: test_shipped_contract_pair_and_option_are_current' in (D/'first-schema.log').read_text()
semantics = read(ROOT/'docs/serve-input-semantics-v1.json')['sources_sha256']
delta = read('semantics-delta.json')
assert len(delta) == 8
for key, (old, current) in delta.items():
    assert old != current == semantics[key] == sha256((ROOT/key).read_bytes()).hexdigest()
packages = read(ISSUED/'registration/packages.json')
declared = read('declarations.json')
assert set(declared) == {'primary', 'fallback'}
for role, entry in declared.items():
    assert entry['engine_manifest'] == packages[role]['engine_manifest_sha256']
    assert entry['count'] == 11
    assert set(entry['changes']) == {'schemas/config.json','schemas/message.json','schemas/openapi.json'}
    for change in entry['changes'].values():
        assert change['registered'] != change['candidate'] == sha256((ROOT/change['path']).read_bytes()).hexdigest()
bundle = read(ROOT/'docs/serve-openapi-bundle-v1.json')
config = read(ROOT/'docs/serve-config-v1.schema.json')
assert config['properties']['sip'] == bundle['components']['schemas']['serve-config-v1.schema.json']['properties']['sip']
print('SIP recovery evidence verified. rev782 unchanged.')
