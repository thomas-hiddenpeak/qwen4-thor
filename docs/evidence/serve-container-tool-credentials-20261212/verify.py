"""Check retained native observations, raw HTTPS bodies, SDK reads and both source lineages."""
import base64
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    return json.loads((HERE / name).read_bytes())


def events(raw):
    decoded = []
    for block in raw.replace(b'\r\n', b'\n').split(b'\n\n'):
        if not block.strip() or block.startswith(b':'):
            continue
        name, data = block.splitlines()
        event = json.loads(data.removeprefix(b'data: '))
        assert name == ('event: ' + event['type']).encode()
        decoded.append(event)
    return decoded


def one(resource, kind):
    rows = [row for row in resource['output'] if row['type'] == kind]
    assert len(rows) == 1
    return rows[0]


r = read('execution.json')
lease = read('lease.json')
b = r['business']
assert r['status'] == 'PASSED' and r['starts'] == 1 and r['exit_code'] == 0 and r['ports_free']
assert r['before'] == r['after'] and r['before']['publication'] == 766 and r['before']['desired'] == 'STOPPED'
assert len(r['before']['hashes']) == 6 and b['object_files_scanned'] >= 1
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child']
nvml = lease['nvml_session']
assert nvml['status'] == 'OK' and nvml['queries'] == nvml['completed_queries'] > 0 and nvml['worker_reaped']
times = read('timing.json')
assert times['last']['monotonic'] - times['first']['monotonic'] == times['seconds'] < 500

raw = {k:base64.b64decode(v,validate=True) for k,v in json.loads(gzip.decompress((HERE / 'http.json.gz').read_bytes())).items()}
assert set(raw) == set(b['requests'])
for key, data in raw.items():
    assert hashlib.sha256(data).hexdigest() == b['requests'][key]['sha256']
    assert b'"domain_secrets"' not in data
    status = b['requests'][key]['status']
    if key in ('foreign','foreign-eval','foreign-container'):
        assert status == 404
    else:
        assert status == (201 if key in ('eval','eval-run') else 200)
stream = events(raw['python'])
assert len(stream) == b['frames'] and [e['sequence_number'] for e in stream] == list(range(len(stream)))
assert events(raw['suffix']) == stream[b['cursor'] + 1:]
response = json.loads(raw['stored'])
assert stream[-1]['type'] == 'response.completed' and stream[-1]['response'] == response
assert response['id'] == b['response'] and response['status'] == 'completed'
expected = {'type':'allowlist','allowed_domains':['127.0.0.1']}
assert response['tools'][0]['container']['network_policy'] == expected
assert response['tools'][0]['container']['file_ids'] == [json.loads(raw['file'])['id']]
python = one(response,'code_interpreter_call')
assert python['container_id'] == b['container'] == json.loads(raw['container'])['id']
assert python['outputs'][0]['logs'].strip() == one(response,'message')['content'][0]['text'].strip() == b['file_text']
assert not any('RELEASE_KEY' in json.dumps(item) for item in response['tools'])
assert json.loads(raw['container'])['network_policy'] == expected and b['file_text'] == 'project-' + b['receipt']
reference = json.loads(raw['authorized-reference'])
assert reference['id'] == b['shell'] and reference['tools'][0]['environment']['container_id'] == b['container']
assert one(reference,'shell_call_output')['output'][0]['stdout'] == one(reference,'message')['content'][0]['text'].strip() == b['receipt']
assert b['endpoint'] == [{'method':'GET','path':'/release','credential':'direct','valid':True}]

runs = [json.loads(raw['eval-run']), *json.loads(raw['eval-list'])['data'],
        *(json.loads(raw[name]) for name in raw if name.startswith('eval-read-'))]
assert all(run['id'] == b['eval_run'] and run['data_source']['sampling_params']['tools'][0]['container']['network_policy'] == expected for run in runs)
assert any(run['status'] == 'completed' and run['result_counts']['passed'] == 1 for run in runs)
output = json.loads(raw['eval-output'])['data'][0]
assert output['run_id'] == b['eval_run'] and output['status'] == 'pass'
assert output['sample']['output'][0]['content'] == b['file_text'] and 'input_tools' not in output['sample']
sdk = read('sdk.json')
assert sdk['sdk'] == '3.55.1' and (sdk['response'],sdk['run'],sdk['output']) == (b['response'],b['eval_run'],output['id'])
assert len(sdk['sdk_routes']) == 3 and sdk['answer'] == b['file_text'] and sdk['returned_private_grants'] == 0
assert sdk['strict_eval_type_limits'] == {'RunRetrieveResponse':['error','name'],'OutputItemRetrieveResponse':['sample.error']}

cases = set((HERE/'cases.txt').read_text().splitlines())
contracts = (HERE/'contracts.txt').read_text().splitlines()
assert {line.removeprefix('[PASS] ') for line in contracts if line.startswith('[PASS] ')} == cases
assert contracts[-1] == f'{len(cases)} tests, {len(cases)} passed, 0 failed, 0 skipped'
baseline = (HERE/'baseline.txt').read_text().splitlines()
assert len([v for v in baseline if v.startswith('[FAIL] ') and v[7:] in cases]) == 5
assert '10 passed, 1 failed' in (HERE/'fixture-failure.txt').read_text()
assert read('thor.json')['model_starts'] == 0 and read('inventory.json')['inventory_current']
scope,delta = read('release-scope.json'),read('source-delta.json')
assert r['protocol'] == delta['gpu_protocol'] == scope['business_tested_protocol']
assert scope['proposed_phase_protocol'] == delta['final_protocol'] != delta['gpu_protocol']
assert len(scope['retained_role_differences']) == 3 and set(delta['changed_after_gpu']) == {'src/server/eval_sampling.cpp','src/server/eval_runs.cpp'}
for k,v in delta['changed_after_gpu'].items():
    assert hashlib.sha256((ROOT/k).read_bytes()).hexdigest() == v['final_thor_contracts']
for role,v in scope['registered_role'].items():
    assert v['planned_inputs'] == r['protocol_sources'] == v['old_inputs'] + v['added']
    for k,change in v['changes'].items():
        if role=='primary' or k not in scope['retained_role_differences']:
            assert hashlib.sha256((ROOT/k).read_bytes()).hexdigest() == change['to']
print(f'{len(cases)} targeted Thor contracts, {len(raw)} native API requests, {len(stream)} SSE frames, one verified scoped read')
