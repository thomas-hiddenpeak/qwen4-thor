"""Check Evals write receipts, source identity, TLS lookup, SDK replay and cleanup."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-eval-view-memory-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] == new['retained']
    ingress = read('ingress.json.gz')
    previous = read('ingress.json.gz', HERE.parent/'serve-dense-json-admission-20261217')
    assert live['ingress'] == ingress['binary'] != previous['binary']
    inputs = {k: v for obj in ingress['objects'].values() for k, v in obj['inputs'].items()}
    assert len(ingress['objects']) == 22 and len(inputs) == 91
    changed = {'src/service/ingress_main.cpp', 'src/server/http_request.cpp'}
    assert {k for k, obj in ingress['objects'].items() if obj != previous['objects'][k]} == {
        'CMakeFiles/q4t_ingress.dir/' + k + '.o' for k in changed}
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == inputs[k] for k in changed)
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    sources = {'src/server/eval_runs.h','src/server/eval_runs.cpp','src/server/evals.cpp',
               'src/server/chat_http.cpp','include/q4t/server/evals.h','src/server/http_request.cpp',
               'src/server/chat_capabilities.cpp','src/server/eval_stored_inputs.cpp'}
    assert len(after) == 1156 and before.keys() == after.keys()
    assert {k for k in before if before[k] != after[k]} == sources
    assert new['changed'] == {name:[before[name],after[name]] for name in sources}
    assert len(new['objects']) == 73
    assert 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in sources:
        assert sha256((ROOT/name).read_bytes()).hexdigest() == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    for name, row in read('reflow.json', PRIOR).items():
        assert row['original'] == before[name]
        assert row['object'] == old['objects']['CMakeFiles/q4t_server.dir/'+name+'.o']
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = read('unit.json.gz', PRIOR)['candidate-link']['linked']
    for mode,pins,log in [('before',old,'prior-build.log'),('candidate',new,'unit-build.log')]:
        link = unit[mode+'-link']
        assert link['engine'] == pins['engine'] and link['source_manifest'] == pins['source_manifest']
        assert link['linked'] == linked | {'libq4t_server.a':pins['server']}
        assert 'probe '+link['probe_sha256'] in logs[log]
    assert unit['before-link']['probe_source'] == sha256((HERE/'probe.cpp').read_bytes()).hexdigest()
    link = unit['candidate-link']
    assert link['sources'][str((HERE/'probe.cpp').relative_to(ROOT))] == unit['before-link']['probe_source']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in link['sources'].items())
    assert len(set(unit['tests'])) == 22 and '22 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert not logs['semantics.log'].strip()
    assert 'ingress 22 '+ingress['binary'] in logs['ingress.log']
    assert 'ready '+new['engine'] in logs['compile.log']
    assert 'warning:' not in logs['compile.log'] + logs['unit-build.log'] + logs['ingress.log']
    inventory = json.loads(logs['self.log'])
    assert not inventory['errors'] and inventory['inventory_current'] and inventory['mutation_checks'] == 41
    for name,source in read('drivers.json.gz').items():
        compile(source,name,'exec')

    previous, current = unit['before'], unit['candidate']
    assert len(previous) == len(current) == 13
    assert previous[-1] == dict(definitions=3, runs=4, name='first')
    assert current[-1] == dict(definitions=1, runs=1, name='second')
    assert [r['case'] for r in current[:-1]] == [r['case'] for r in previous[:-1]]
    assert [r['status'] for r in previous[:-1]] == [201,201,400,201,200,200,200,201,201,400,201,201]
    assert [r['status'] for r in current[:-1]] == [201,200,200,409,200,200,200,201,200,200,409,409]
    for i, r in enumerate(current[:-1]):
        assert not previous[i]['key_parsed'] and r['key_parsed'] == (i not in (3, 11))
        if r['status'] < 400:
            assert r['id'] == current[0 if i < 7 else 7]['id']
        else:
            assert r['code'] == ('idempotency_key_conflict' if i == 10 else 'stored_write_outcome_unknown')


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-storage-guard-release-20261216')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==792
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==39
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released'] and record['cleanup']['after']['removed']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==3
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    for r in live['business']['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def business(live):
    wire = read('wire.json.gz')

    def get(name, ext='.wire'):
        return json.loads(wire[name+ext])

    data = live['business']
    assert data['status'] == 'PASS' and data['model_pid'] == live['pid']
    assert data['answers'] == dict(stored='42', sample='42', other='42')
    calls = {r['name']: r for r in data['requests']}
    assert len(calls) == len(data['requests']) == 28
    errors = {'missing-key': (400, 'invalid_request'), 'foreign': (404, 'object_not_found'),
              'deleted': (409, 'stored_result_unavailable')}
    for name in ('different', 'different-target'):
        errors[name] = 409, 'idempotency_key_conflict'
    for name in ('no-receipt', 'no-key-retry', 'new-key-retry', 'foreign-lookup'):
        errors[name] = 409, 'stored_write_outcome_unknown'
    assert set(errors) <= calls.keys()
    for name, row in calls.items():
        assert row['tenant'] == ('beta' if name in ('foreign', 'foreign-lookup', 'independent') else 'alpha')
        assert row['bytes'] == len(wire.get(name+'.request', '').encode())
        assert row['method'] == ('DELETE' if name == 'delete' else 'POST' if row['bytes'] else 'GET')
        assert row['body_consumed'] == bool(wire[name+'.wire']) == (name not in ('create', 'edit', 'run'))
        if name in errors:
            status, code = errors[name]
            assert row['status'] == status and get(name)['error']['code'] == code
            if status == 409:
                assert row['should_retry'] == 'false'
        else:
            assert row['status'] == (201 if name in ('create', 'run') else 200)
    info = get('capabilities')['evals']['write_receipts']
    assert info['retention_seconds'] == 86400 and info['header'] == 'Idempotency-Key'
    assert info['lookup_value'] is True and info['lookup_field'] == 'q4t_replay_only'
    assert info['post_paths'] == ['/v1/evals', '/v1/evals/{eval_id}', '/v1/evals/{eval_id}/runs']
    for name in ('create', 'edit', 'run'):
        original = get(name, '.request')
        for suffix in (['-lookup'] if name == 'edit' else ['-lookup', '-retry']):
            repeat = name + suffix
            assert calls[repeat]['path'] == calls[name]['path']
            assert calls[repeat]['test_key'] == calls[name]['test_key'] == name
            if suffix == '-retry':
                assert calls[repeat]['retry'] == 1 and original == get(repeat, '.request')
            else:
                assert get(repeat, '.request') == dict(original, q4t_replay_only=True)
    assert all(calls[k]['retry'] == 1 for k in ('no-key-retry', 'new-key-retry'))
    assert not calls['no-key-retry']['test_key'] and calls['new-key-retry']['test_key'] == 'other'
    assert get('latest') == get('edit-lookup') == get('create-retry')
    assert get('definitions')['data'] == [get('latest')] and get('latest')['name'] == 'second'
    assert get('edit', '.request') == dict(name='first')
    assert get('create-lookup')['id'] == get('latest')['id'] == get('run-lookup')['eval_id']
    finished = get('poll1')
    assert get('run-lookup')['status'] == 'in_progress' and finished['status'] == 'completed'
    assert get('run-lookup')['id'] == finished['id'] == get('delete')['run_id']
    assert finished == get('run-final') == get('run-retry') and get('listed')['data'] == [finished]
    assert finished['result_counts'] == dict(total=1, passed=1, failed=0, errored=0)
    assert finished['per_model_usage'][0]['invocation_count'] == 1 and get('delete')['deleted']
    item, = get('outputs')['data']
    assert item['run_id'] == finished['id'] and item['datasource_item']['id'] == get('record')['id']
    assert item['datasource_item']['output_text'].strip() == item['sample']['output'][0]['content'].strip() == '42'
    assert get('independent')['choices'][0]['message']['content'].strip() == '42'
    first, graded, replayed, last = data['observations']
    for metric in ('prompt', 'generated'):
        assert first[metric] == 0 < graded[metric] == replayed[metric] < last[metric]
    assert all(r['optional'] == first['optional'] and r['limit'] == 20480 << 20 for r in data['observations'])


def readers():
    import runpy
    python = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
    node = {'node-6.34.0', 'node-7.47.0'}
    bundle = read('standalone.json')
    files = {name: sha256((ROOT/name).read_bytes()).hexdigest() for name in bundle['files']}
    assert len(files) == 5 and 'LICENSE' in files and files == bundle['files']
    assert (HERE/'client-files.sha256').read_text() == ''.join(
        f'{files[name]}  {name}\n' for name in sorted(files) if name != 'LICENSE')
    previous = HERE.parent/'serve-eval-page-identity-20261217'
    replay = read('archive-sdk.json.gz')
    assert replay['results'] == read('archive-sdk.json.gz', previous)['results']
    assert set(replay['results']) == python | node and len(replay['expected']) == 38
    assert all(r['accepted'] == replay['expected'] for r in replay['results'].values())
    for name, pin in replay['clients'].items():
        assert files['tools/serve_responses/'+name] == pin
    types = read('typescript.json')
    assert set(types) == node
    for check in types.values():
        assert check['exit'] == 0 and not check['output'] and check['version'] == 'Version 5.9.3'
        assert {'--strict', '--noEmit', 'test_eval_types.mts'} <= set(check['flags'])
    suites = read('reader-suites.json')
    assert len(suites) == 8 and all(not r['exit'] for r in suites.values())
    for key in python:
        log = suites[key]['output']
        assert 'Ran 12 tests' in log and log.strip().endswith('OK')
    for key in node:
        pages = json.loads(suites[key+'-test_eval_pages.mjs']['output'])
        assert pages['write_lookups'] == 7 and pages['identity_scenarios'] == 20
        assert json.loads(suites[key+'-test_eval_required_fields.mjs']['output'])['distinct_bodies'] == 99
    results = read('recovered.json')
    rows = runpy.run_path(str(HERE/'receipts.py'))['cases']()['rows']
    assert len(rows) == 7 and set(results) == python | node
    for key, record in results.items():
        count = 2 if key in python else 1
        assert record['calls'] == count*len(rows) and record['version'] == key.split('-')[1]
        assert record['results'] == {r['name']: [r['reply']['id'] if r['status'] == 200 else
                                               r['reply']['error']['code']] * count for r in rows}


if __name__ == '__main__':
    evidence = read('observation.json.gz')
    build(evidence['after'])
    service(evidence)
    business(evidence['after'])
    readers()
    print('Evals receipts checked across 12 paired writes, 22 native tests, 28 TLS calls and 70 SDK lookups')
