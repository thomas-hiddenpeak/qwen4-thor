"""Recheck the exact error-code deltas and the six SDK transport observations."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from planner_cases import PREVIOUS, encode, extra, prior


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def build(data):
    previous = json.loads((PREVIOUS/'recheck-build.json').read_bytes())
    src = 'src/server/responses_mcp_binding.cpp'
    for phase in ('build', 'wire-build'):
        record = data[phase]
        assert record['changed'].keys() == {src}
        old, new = record['changed'][src]
        assert new != old and new == sha(ROOT/src)
        assert record['inputs'] == previous['inputs'] == 1156
        assert record['source_manifest'] == previous['source_manifest']
        assert record['linked'] == previous['linked'] and len(record['linked']) == 14
        for path, digest in record['sources'].items():
            assert sha(ROOT/path) == digest
    assert data['build']['objects']['responses_mcp_binding.cpp.o'] == (
        data['wire-build']['objects']['responses_mcp_binding.cpp.o'])
    for name in ('unit','trial','wire'):
        phase = 'wire-build' if name == 'wire' else 'build'
        assert name+' '+data[phase][name] in data['logs'][phase+'.log']
    assert data['build']['trial'] != previous['sha256']


def decisions(data):
    inputs = dict(extra())
    assert inputs.keys() == data['before'].keys() and len(inputs) == 26
    original = dict(data['before'])
    for name, (request, result) in prior().items():
        inputs[name], original[name] = request, result
    assert inputs.keys() == data['trial'].keys() and len(inputs) == 30
    changed = Counter()
    for name, row in inputs.items():
        first, second = original[name], data['trial'][name]
        assert first['sha'] == second['sha'] == sha256(encode(row).encode()).hexdigest()
        before, after = first['native'], second['native']
        assert dict(before, code=after['code']) == after
        kind = name.split('-', 1)[1]
        if kind in ('no-tools','null-tools','bad-array','no-mode','bad-mode','required-empty',
                    'name-allowed-empty','selector-whitelist-empty'):
            assert before['code'] == 'invalid_mcp_binding'
            assert (after['status'], after['code'], after['param']) == (400, 'invalid_request', 'tool_choice')
        elif kind == 'oversize':
            assert before['code'] == 'mcp_binding_capacity'
            assert (after['status'], after['code'], after['param']) == (
                503, 'tool_resource_exhausted', 'tool_choice.tools')
        else:
            assert before == after
            if kind in ('unknown-server','mixed-unknown'):
                assert after['code'] == 'invalid_mcp_binding'
                assert after['param'] == ('tool_choice' if kind == 'unknown-server' else 'tool_choice.tools[1]')
            if kind in ('selected','all'):
                assert after['accepted']
        if before != after:
            changed[after['code']] += 1
    assert changed == {'invalid_request': 16, 'tool_resource_exhausted': 2}
    return inputs


def sdk(data, inputs):
    failures = {k:v['native'] for k,v in data['trial'].items() if not v['native']['accepted']}
    assert len(failures) == 26 and data['wire'].keys() == failures.keys()
    for k,message in data['wire'].items():
        head,body = message.split('\r\n\r\n')
        assert 'Content-Length: '+str(len(body.encode())) in head.split('\r\n')
        assert 'Content-Type: application/json' in head
        result = failures[k]
        assert int(head.split()[1]) == result['status']
        expected = {t:result[t] for t in ('message','param','code')}
        expected['type'] = ('invalid_request_error' if result['status'] == 400 else 'service_unavailable_error')
        assert json.loads(body) == dict(error=expected)
    assert set(data['sdk']) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                                'node-6.34.0','node-7.47.0'}
    for version, rows in data['sdk'].items():
        assert version == rows['version'] and rows['cases'].keys() == failures.keys()
        for k, case in rows['cases'].items():
            assert case == dict(body=inputs[k]['body'], **{t:failures[k][t] for t in ('status','code','param')})


def tests(data):
    logs = data['logs']
    passed = [line[7:] for line in logs['unit.log'].splitlines() if line.startswith('[PASS] ')]
    assert passed == data['tests'] and len(set(passed)) == 22
    assert 'responses_allowlist_errors_distinguish_request_from_mcp' in passed
    assert 'realtime_allowlist_error_keeps_context_and_request_intact' in passed
    assert '22 tests, 22 passed, 0 failed, 0 skipped' in logs['unit.log']
    checks = data['suites']['exits']
    assert len(checks) == 7 and not any(checks.values())
    unit = [logs['suite-'+k+'.log'] for k in checks if k.startswith('test_')]
    assert all(log.rstrip().endswith('OK') for log in unit)
    assert sum(int(re.search(r'Ran (\d+) tests', log)[1]) for log in unit) == 73
    audit = json.loads(logs['self.log'])
    assert not audit['errors'] and audit['mutation_checks'] == 41 and audit['inventory_current']
    assert json.loads(logs['check-app.log'])['bytes'] == (ROOT/'docs/serve-application-v1.schema.json').stat().st_size


if __name__ == '__main__':
    device = json.loads((HERE/'thor.json').read_bytes())
    path = HERE/'results.json.gz'
    assert sha(path) == device['artifacts_sha256']
    assert device['model_starts'] == device['gpu_probes'] == device['actual_network_requests'] == 0
    results = json.loads(gzip.decompress(path.read_bytes()))
    build(results)
    sdk(results, decisions(results))
    tests(results)
    print('PASS: Thor CPU, 30 cases, 18 corrections, 26 HTTP bodies, 156 SDK calls, 22 native and 73 Python tests')
