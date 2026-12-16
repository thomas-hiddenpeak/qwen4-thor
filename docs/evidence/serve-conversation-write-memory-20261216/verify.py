"""Verify conversation write admission under private cgroup pressure."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-write-keys-20261216'
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'conversation_write_memory_exhausted'


def read(name, root=HERE):
    data = (root/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources(data):
    prior = read('native.json', PRIOR)
    new = read('native.json')
    before = read('sources.json.gz', PRIOR)
    current = read('sources.json.gz')
    assert set(before) == set(current) and len(current) == 1155
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}
    assert delta == {'include/q4t/server/conversation_state.h',
                     'src/server/conversation_state.cpp',
                     'src/server/conversation_api.cpp',
                     'src/server/stored_read.h'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 178 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 137
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz', PRIOR)
    assert len(ingress['objects']) == 22 and ingress['binary'] != ingress['prior']
    sources = {}
    for record in ingress['objects'].values():
        for key, h in record['inputs'].items():
            assert digest(ROOT/key) == h
            sources[key] = h
    assert len(sources) == 91 and 'src/service/ingress_main.cpp' in sources
    assert sources['src/server/http_request.cpp'] == current['src/server/http_request.cpp']
    registered = read('issued.json', ISSUED)['publication']
    assert registered['publication_revision'] == 792 and registered['desired'] == 'STOPPED'
    assert ingress['prior'] == read('registration/packages.json', ISSUED)['primary']['ingress_sha256']
    run = data['after']
    assert run['engine'] == new['engine'] and run['protocol'] == new['protocol']
    assert run['registered_engine'] == registered['engine'] == new['prior']
    assert run['manifest'] == registered['primary'] and run['ingress'] == ingress['binary']
    linked = read('primary-linked.json', ISSUED)['libraries']
    build = unit['build']
    assert build['inputs'] == 1155 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/('tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    old = unit['before']
    assert old['source_manifest'] == prior['source_manifest']
    old_sources = read('unit.json.gz', PRIOR)['build']['test_sources']
    assert old['test_sources'] == {
        **old_sources, 'server_chat_storage_test.cpp':build['test_sources']['server_chat_storage_test.cpp']}
    assert old['linked'] == {**build['linked'], 'libq4t_server.a': prior['server']}
    checks = unit['logs']
    assert all('warning:' not in checks[k] for k in ['native.log','old/build.log','unit-01/build.log'])
    assert len(set(unit['targets'])) == 39
    assert {'conversation_mutations_reserve_history_before_write_or_compaction',
            'conversation_compact_commit_rechecks_pressure_after_generation',
            'conversation_reads_charge_web_image_expansion_only_when_selected',
            'conversation_keyed_compaction_replays_without_another_model_plan'} <= set(unit['targets'])
    before, after = checks['old/unit.log'], checks['unit-01/unit.log']
    assert '1 tests, 0 passed, 1 failed, 0 skipped' in before
    for name in ('create','append','remove','compact'):
        same, plan = int(name in ('create','compact')), int(name=='compact')
        assert f'op={name} status=200 code= same={same} plan={plan}' in before
        assert f'op={name} status=503 code={DENIAL} same=1 plan=0' in after
    assert all('[PASS] ' + n + '\n' in after for n in unit['targets'])
    assert '39 tests, 39 passed, 0 failed, 0 skipped' in after
    inv = json.loads(checks['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41
    assert not inv['errors'] and not checks['contract.log'] and not checks['semantics.log']


def resources(data):
    lease = read('lease.json')
    thor = read('thor.json')
    assert thor['arch']=='aarch64' and 'Thor' in thor['model']
    assert thor['revision']==792 and thor['registered_state']=='STOPPED'
    assert thor['active_processes_remaining']==0 and thor['lease_released']
    assert thor['credentials_removed'] and thor['policy_removed']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
    nvml = lease['nvml_session']
    assert nvml['status']=='OK' and nvml['worker_reaped']
    assert nvml['queries']==nvml['completed_queries']==len(data['queries'])>0
    assert {q['status'] for q in data['queries']}=={'OK'}
    assert {tuple(q['pids']) for q in data['queries']}=={(),(data['after']['pid'],)}
    events=data['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<335
    for side in ('after',):
        cleanup=thor['cleanup'][side]
        assert cleanup['child']==0 and cleanup['removed']
        run=data[side]
        assert run['status']=='PASS' and run['starts']==1 and run['model_exit']==0 and run['ports_free']
        assert run['protected_unchanged'] and len(run['protected'])==13
        assert sum(' event=end ' in s and ' outcome=success ' in s for s in run['trace'])==2
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert [x['label'] for x in samples]==['baseline','loaded','limited','continued','complete']
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            assert not s['body'] and s['optional']==samples[0]['optional']
            if s['label'] in ('limited', 'continued'):
                assert 550*2**20 < s['headroom'] < s['optional']
            else:
                assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def business(b):
    rows = {r['name']:r for r in b['requests']}
    wire = {k:json.loads(reply) for k,reply in b['wire'].items()}
    assert set(rows)==set(wire) and len(rows)==len(b['requests'])==20
    assert len({r['headers']['x-request-id'] for r in rows.values()})==20
    assert b['answers']==dict(chat='42',online='43')
    for name, answer in b['answers'].items():
        choice, = wire[name]['choices']
        assert choice['message']['content'].strip()==answer
        assert choice['finish_reason']=='stop'
    assert {k for k,r in rows.items() if r['tenant']=='beta'}=={'foreign','online'}
    assert wire['original']==wire['replay']==wire['remove']
    assert rows['original']['stored']==rows['replay']['stored']=='original'
    assert rows['replay']['retry']=='1' and wire['original']['id']!=wire['create']['id']
    assert rows['original']['body']==rows['create-denied']['body']==rows['create']['body']
    assert len(rows['original']['body'].encode()) < 65536
    original = wire['original-list']['data']
    assert len(original)==3 and len(original[1]['content'])==175
    base = '/v1/conversations'
    path = base + '/' + wire['original']['id'] + '/items'
    target = path + '/' + original[0]['id']
    routes = {'create':base,'append':path,'remove':target,'compact':path}
    for k,r in rows.items():
        if k in ('foreign','absent'):
            assert r['status']==404 and 'error' in wire[k]
        elif k.endswith('-denied'):
            name=k[:-7]
            assert r['status']==503 and wire[k]['error']['code']==DENIAL
            assert not {'id','data','metadata','commit_unknown'}.intersection(wire[k])
            assert r['path']==routes[name]
            if name=='remove':
                assert r['method']=='DELETE' and r['body'] is None
            else:
                assert r['method']=='POST' and r['headers']['x-should-retry']=='false'
                assert r['stored']=='guard-'+name
        else:
            assert r['status']==200
    assert json.loads(rows['compact-denied']['body'])['items'][-1]==dict(type='compaction_trigger')
    assert rows['foreign']['path']==path and rows['absent']['path'].startswith(path+'/')
    assert wire['tiny-write']==wire['tiny-read']
    assert rows['tiny-read']['path']==base+'/'+wire['small']['id']+'/items'
    assert wire['tiny-write']['data'][0]['content']==[dict(type='input_text',text='small')]
    assert wire['original-list']==wire['unchanged']
    for name in ('create','append','remove'):
        a, z = rows[name+'-denied'],rows[name]
        for field in ('body','method','path','stored','tenant'):
            assert a[field]==z[field]
    assert rows['again']['stored']==rows['append']['stored'] and rows['again']['retry']=='1'
    assert wire['again']==wire['append'] and len(wire['append']['data'])==1
    assert wire['final']['data']==original[1:]+wire['append']['data']
    assert len({r['id'] for r in original+wire['append']['data']})==4
    assert not wire['final']['has_more']


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    live=data['after']['business']
    business(live)
    changes=['create-denied','append-denied','remove-denied','compact-denied',
             'foreign','absent','replay','tiny-read','unchanged','again','remove','final']
    for name in changes:
        bad=deepcopy(live)
        bad['wire'][name]=live['wire']['online']
        try:
            business(bad)
        except (AssertionError,KeyError):
            continue
        raise AssertionError('Accepted corrupted response '+name)
    print('PASS 39 native tests, prior regression reproduced, 4 pressure refusals, '
          '20 TLS requests, 2 generations, 12 negative checks.')


if __name__=='__main__':
    main()
