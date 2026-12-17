"""Check Files pagination, source identity, actual low-headroom HTTP and cleanup."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-file-recovery-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==794
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==38
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released'] and record['cleanup']['after']['removed']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==1
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    for r in live['business']['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def build(live):
    previous = read('build.json.gz', PRIOR)
    old, new = previous['native'], read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] | {'libq4t_server.a': old['server']} == new['retained']
    assert live['ingress'] == previous['ingress']['binary']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    changed = {'include/q4t/server/files.h', 'include/q4t/server/files_http.h',
               'src/server/chat_http.cpp', 'src/server/files.cpp', 'src/server/files_http.cpp'}
    assert len(after) == 1157 and before.keys() == after.keys()
    assert {k for k in before if before[k] != after[k]} == changed
    assert new['changed'] == {name: [before[name], after[name]] for name in changed}
    assert len(new['objects']) == 27 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest() == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = previous['links']['units']['linked']
    for mode, pins, log in [('baseline', old, 'relink'), ('candidate', new, 'link'),
                            ('units', new, 'link-units')]:
        link = unit[mode+'-link']
        assert link['engine'] == pins['engine'] and link['manifest'] == pins['source_manifest']
        assert link['linked'] == linked | {'libq4t_server.a': pins['server']}
        assert mode+' '+link['binary'] in logs[log+'.log']
        for name, pin in link['inputs'].items():
            assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest() == pin
    assert unit['baseline-link']['inputs'] == unit['candidate-link']['inputs']
    assert len(set(unit['tests'])) == 41 and '41 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert 'files_http_list_charges_selected_metadata_until_response_finishes' in unit['tests']
    assert 'AssertionError' in logs['compile.log'] and 'ready '+new['engine'] in logs['compile2.log']
    assert 'warning:' not in logs['compile2.log'] + logs['link-units.log'] + logs['fixture.log']
    assert sha256((ROOT/'tests/files_api_fixture.cpp').read_bytes()).hexdigest() in logs['fixture.log']
    inventory = json.loads(logs['inventory2.log'])
    assert not inventory['errors'] and inventory['inventory_current'] and inventory['mutation_checks'] == 41
    assert not logs['semantics2.log']
    for name, source in read('drivers.json.gz').items():
        compile(source, name, 'exec')
    return unit


def projection(unit):
    def rows(side):
        assert len(unit[side]) == 30
        return {(r['mode'], r['case']): r for r in unit[side]}
    prior, now = rows('before'), rows('candidate')
    expected = {'full': 270, 'first': 1, 'later': 3, 'filtered': 1, 'all_hidden': 0,
                'many': 160, 'peer': 0, 'wrong_owner': 0, 'invalid': 0, 'small_again': 2}
    assert now.keys() == prior.keys() == {(m, k) for m in ('normal', 'local', 'pressure') for k in expected}
    for key, row in now.items():
        mode, name = key
        old = prior[key]
        assert old['released'] and row['released']
        assert old['initial'] == 32 << 20 and row['initial'] == 65536
        if mode != 'normal':
            assert old['status'] == 503 and old['code'] == 'body_capacity_exhausted'
        else:
            assert old['held'] == old['shared'] == old['initial']
        if name in ('full', 'many'):
            if mode != 'normal':
                assert row['code'] == 'file_list_memory_exhausted' and row['status'] == 503
                assert not row['rows'] and not row['more'] and not row['first'] and not row['last']
                if mode == 'pressure':
                    assert row['held'] == 65536 and row['shared'] == 0
                else:
                    assert 65536 < row['held'] <= row['shared'] == 128 << 10
                continue
            assert 65536 < row['held'] < row['shared'] == 1 << 20
        else:
            assert row['held'] == 65536 and row['shared'] == 0
        assert row['status'] == {'wrong_owner': 404, 'invalid': 400}.get(name, 200)
        assert row['rows'] == expected[name]
        for field in ('status', 'code', 'rows', 'first', 'last', 'more'):
            assert row[field] == prior['normal', name][field]
    assert now['pressure', 'filtered']['checks'] > 0
    assert now['pressure', 'filtered']['first'] == 'file_5'
    assert now['pressure', 'later']['last'] == 'file_263'
    assert now['normal', 'full']['held'] > now['normal', 'many']['held']


def business(live):
    data = live['business']
    assert data['status'] == 'PASS' and data['model_pid'] == live['pid'] and data['no_kernel_pressure']
    wire = read('wire.json.gz')
    def get(name):
        return json.loads(wire[name+'.wire'])
    requests = {r['name']: r for r in data['requests']}
    assert len(requests) == len(data['requests']) == 50
    assert len(wire) == 91
    ids = {}
    for name, r in requests.items():
        assert r['status'] == {'refused': 503, 'foreign': 404}.get(name, 200)
        assert r['tenant'] == ('beta' if name in ('foreign', 'peer', 'online') else 'alpha')
        if name.startswith('create-'):
            item = get(name)
            assert r['path'] == '/v1/files' and r['method'] == 'POST'
            assert item['bytes'] == 1 and item['filename'] in wire[name+'.request']
            assert item['purpose'] == ('evals' if name == 'create-3' else 'user_data')
            ids[item['id']] = item
        elif name != 'online':
            assert r['method'] == 'GET'
    original = get('original')
    items = original['data']
    assert len(items) == len(ids) == 40 and {x['id']: x for x in items} == ids
    assert requests['original']['path'] == requests['refused']['path'] == requests['recovered']['path'] == '/v1/files'
    assert wire['original.wire'] == wire['recovered.wire'] and not original['has_more']
    assert set(get('refused')) == {'error'} and get('refused')['error']['code'] == 'file_list_memory_exhausted'
    assert get('first')['data'] == items[:1] and get('first')['has_more']
    assert requests['later']['path'] == requests['foreign']['path'] == '/v1/files?limit=2&after='+items[0]['id']
    assert get('later')['data'] == items[1:3] and get('later')['has_more']
    assert get('item') == items[0] and get('foreign')['error']['code'] == 'object_not_found'
    assert get('filtered')['data'] == [get('create-3')] and not get('filtered')['has_more']
    assert get('peer')['data'] == [] and not get('peer')['has_more']
    assert requests['online']['path'] == '/v1/chat/completions'
    choice = get('online')['choices'][0]
    assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
    assert data['answers'] == {'online': '42'}
    base, saved, low, guarded, online, end = data['observations']
    assert [r['label'] for r in data['observations']] == ['baseline','saved','limited','guarded','online','complete']
    assert base['limit'] == end['limit'] == 20 << 30
    for r in data['observations']:
        assert r['hard'] == 24 << 30 and r['optional'] == base['optional']
        assert not any(r['objects'][k] for k in ('workers_reaped', 'controller_failures', 'controller_recoveries'))
    assert low['limit'] == guarded['limit'] == online['limit'] < base['limit']
    for r in (low, guarded, online):
        assert 0 < r['headroom'] == r['limit'] - r['current'] < r['optional']
    assert saved['generated'] == guarded['generated'] == 0
    assert online['generated'] == end['generated'] == get('online')['usage']['completion_tokens'] > 0


if __name__ == '__main__':
    data = read('observation.json.gz')
    service(data)
    projection(build(data['after']))
    business(data['after'])
    print('Files: 30 paired observations, 41 tests, 50 TLS requests, 1 model start, rev794 unchanged')
