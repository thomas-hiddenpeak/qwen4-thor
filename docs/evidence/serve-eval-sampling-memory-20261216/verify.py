"""Replay the scoped admission, isolation and cleanup checks without a GPU."""
from hashlib import sha256
from pathlib import Path
import gzip
import json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
EVAL = 'evals_sampling_claim_admission_precedes_parent_and_child_commit'
TREE = 'responses_jobs_recovered_chatkit_tree_counts_without_thread_write'


def read(name):
    p = HERE / name
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix == '.gz' else raw)


def digest(raw):
    return sha256(raw).hexdigest()


def builds(native, thor, unit):
    sources = read('sources.json.gz')
    manifests = {k: json.loads(v) for k, v in sources.items()}
    packages = read(BASE / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        pkg, observed = packages[role], thor['roles'][role]
        prev = read(BASE / (role + '-incremental.json'))
        assert pkg['manifest_sha256'] == observed['manifest']
        assert pkg['binary'] == observed['engine'] == prev['engine']
        assert pkg['protocol'] == observed['protocol'] == prev['after']
        assert digest(sources[role].encode()) == observed['sources'] == prev['source_manifest']
        for k, (old, new) in native['changed'].items():
            assert manifests[role][k] == old != new == digest((ROOT / k).read_bytes())
    primary = manifests['primary']
    assert native['prior'] == packages['primary']['binary'] != native['engine']
    assert native['protocol'] != packages['primary']['protocol'] == native['prior_protocol']
    assert len(primary) == native['sources'] == 1152 and len(native['changed']) == 3
    assert digest(sources['candidate'].encode()) == native['source_manifest']
    assert manifests['candidate'] == primary | {k: v[1] for k, v in native['changed'].items()}
    old = unit['builds']['provisional/native.json']
    assert digest(sources['intermediate'].encode()) == old['source_manifest']
    assert old['engine'] != native['engine'] and old['protocol'] != native['protocol']
    assert {k for k in primary if manifests['intermediate'][k] != manifests['candidate'][k]} == {
        'src/server/responses_execution.cpp'}
    deps = read('dependencies.json')
    assert deps['checked'] == 631 and len(native['objects']) == 102
    assert deps['depfiles'] == deps['source'] == sorted(native['objects'])
    assert set(old['objects']) == set(native['objects'])
    libs = read(BASE / 'primary-linked.json')['libraries']
    inc = read(BASE / 'primary-incremental.json')
    pins = inc['built'] | inc['retained'] | libs
    assert len(native['retained']) == 18
    assert all(pins[k] == v for k, v in native['retained'].items())
    assert native['prior_server'] == libs['libq4t_server.a'] != native['server']


def contracts(native, unit):
    logs, records = unit['logs'], unit['builds']
    original, final = records['before-build.json'], records['queue-build.json']
    bad = records['provisional/tree-build.json']
    assert original['linked']['libq4t_server.a'] == native['prior_server']
    assert bad['linked']['libq4t_server.a'] == records['provisional/native.json']['server']
    assert final['linked']['libq4t_server.a'] == native['server']
    assert final['changed'] == {k: v[1] for k, v in native['changed'].items()}
    for name, start in [('server_evals_test.cpp', original), ('server_responses_jobs_test.cpp', bad)]:
        h = digest((ROOT / 'tests' / name).read_bytes())
        assert h == start['test_sources'][name] == final['test_sources'][name]
    assert '[FAIL] ' + EVAL in logs['before-unit.log'] and 'eval_sample_too_large' in logs['before-unit.log']
    assert '[FAIL] ' + TREE in logs['provisional/tree-unit.log']
    checks = logs['selected'].splitlines()
    assert {TREE, EVAL} <= set(checks) and len(set(checks)) == len(checks) == 22
    results = logs['queue.log'].splitlines()
    assert results[-1] == '22 tests, 22 passed, 0 failed, 0 skipped'
    assert sorted(r for r in results[:-1] if not r.startswith('[q4t][http] ')) == sorted('[PASS] ' + name for name in checks)
    audit = json.loads(logs['inventory.log'])
    assert audit['inventory_current'] and audit['mutation_checks'] == 41 and not audit['errors']
    assert "KeyError: 'output_text'" in logs['lease.log']
    assert 'closed 1' in logs['final-business.log'] and 'closed 1' in logs['retry.log']


def sample_ok(row):
    sample = row['sample']
    return (row['status'] == 'pass' and row['results'][0]['passed'] is True
            and sample['finish_reason'] == 'stop'
            and sample['output'] == [{'role': 'assistant', 'content': '157'}])


def business(name, build, thor):
    cap = read(name + '-capture.json')
    lease = read(name + '-lease.json')
    lim = read('short.json' if name == 'first' else name + '.json')
    raw = read(name + '-wire.json.gz')
    wires = {k: json.loads(v) for k, v in raw.items()}
    assert cap['engine'] == build['engine'] and cap['protocol'] == build['protocol']
    assert cap['registered'] == thor['roles']['primary']['manifest']
    assert cap['starts'] == lim['model_starts'] == 1 and cap['elapsed'] < lim['runtime_alarm_s']
    assert cap['flags'][cap['flags'].index('--background-max-input-mib') + 1] == '1'
    assert cap['registered_unchanged'] and cap['protected_before'] == 13 and cap['exit'] == 0
    cleanup = thor['cleanup'][name]
    assert cap['pid'] == cleanup['pid'] and all(cleanup.values())
    assert lease['compute_backend'] == 'nvml'
    monitor = lease['nvml_session']
    assert monitor['worker_reaped'] and monitor['status'] == 'OK'
    assert monitor['queries'] == monitor['completed_queries'] > 0
    if name == 'first':
        assert lease['status'] == 'COMMAND_FAILED' and lease['child_returncode'] == 1
        assert cap['phase'] == 'cases' and 'ready_after' not in cap
    else:
        assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
        assert cap['phase'] == 'captured' and cap['ready_after'] and not cap['failures']
        end = cap['observations'][-1]
        assert end['label'] == 'finished' and end['eval_errors'] == cap['start_errors'] == 0
        for k in ('owned', 'running', 'queued', 'uncertain', 'input_bytes', 'input_reserved_bytes'):
            assert end[k] == cap['start_jobs'][k] == 0
    assert len(cap['requests']) == (12 if name == 'retry' else 13) <= lim['max_business_http']
    assert {k for k in raw if k.endswith('.wire')} == {r['name'] for r in cap['requests']}
    for item in cap['requests']:
        k = item['name']
        assert item['status'] == (404 if 'foreign' in k else 201 if 'create' in k or k == 'definition.wire' else 200)
        assert item['sha256'] == digest(raw[k].encode()) and item['bytes'] == len(raw[k].encode())
    for label, size, last in [('oversize', 600, 1), ('normal', 96, 2)]:
        run = wires[f'{label}-{last}.wire']
        body = wires[label + '-create-request.json']['data_source']
        item = body['source']['content'][0]['item']
        assert item == dict(count=157, note='x' * (size * 1024))
        assert run['data_source']['source']['content'][0]['item'] == item
        assert 'note' not in str(body['input_messages']) and body['sampling_params']['temperature'] == 0
        assert run['eval_id'] == wires['definition.wire']['id']
        assert run['id'] == wires[label + '-create.wire']['id']
        assert wires[label + '-foreign.wire']['error']['code'] == 'object_not_found'
        rows = wires[label + '-items.wire']['data']
        if label == 'oversize':
            assert run['status'] == 'failed' and run['error']['code'] == 'eval_sample_too_large'
            assert not rows and not run.get('per_model_usage') and not any(run['result_counts'].values())
        else:
            assert run['status'] == 'completed' and not run.get('error')
            assert run['result_counts'] == dict(total=1, passed=1, failed=0, errored=0)
            assert len(run['per_model_usage']) == 1 and run['per_model_usage'][0]['invocation_count'] == 1
            assert len(rows) == 1 and rows[0]['run_id'] == run['id'] and sample_ok(rows[0])
            rows[0]['sample']['output'][0]['content'] = '158'
            assert not sample_ok(rows[0])
    if name != 'retry':
        choice = wires['beta-chat.wire']['choices'][0]
        assert choice['finish_reason'] == 'stop' and choice['message']['content'] == '42'
    else:
        assert 'beta-chat.wire' not in raw


if __name__ == '__main__':
    native, thor, unit = read('native.json'), read('thor.json'), read('unit.json')
    assert thor['exclusive_released'] and 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    builds(native, thor, unit)
    contracts(native, unit)
    for name in ('first', 'retry', 'final'):
        business(name, native if name == 'final' else unit['builds']['provisional/native.json'], thor)
    print('L2 Eval admission and restored ChatKit history: 22 CPU contracts, 13 final HTTP replies, no installation.')
