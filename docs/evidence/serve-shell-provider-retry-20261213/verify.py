"""Reconcile client receipt, origin GETs, tool dispatches and native contract results offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples


def compressed(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def verify_next_package(issued):
    stage = json.loads((HERE/'next-package-inputs.json').read_bytes())
    previous = HERE.parent/'serve-python-runtime-freeze-20261212'
    frozen = json.loads((previous/'scope.json').read_bytes())
    baseline = compressed(previous/'baseline-inputs.json.gz')
    packages = json.loads((HERE.parent/'serve-python-runtime-release-20261212/registration/packages.json').read_bytes())
    assert len(stage['inputs']) == 9 and set(stage['roles']) == {'primary', 'fallback'}
    assert set(stage['retained_role_differences']) == set(frozen['retained'])
    assert not stage['inputs'].keys() & frozen['retained'].keys()
    for index, role in enumerate(('primary', 'fallback')):
        registered = dict(baseline)
        registered.update({k:v[index] for k,v in frozen['retained'].items()})
        registered.update({k:v[1] for k,v in frozen['roles'][role]['changes'].items()})
        report = stage['roles'][role]
        actual = report['comparison']
        package = packages[role]
        assert len(registered) == report['input_count'] == 1148
        assert report['source'] == package['native_source']
        assert actual['manifest'] == issued[role] and actual['registered_engine'] == package['binary']
        assert actual['program_identity'] == 'changed' and actual['candidate_engine'] is None
        assert set(actual['registered_capacity_records']) == {'primary', 'light'}
        assert len(actual['schemas']) == 11 and all(
            row['candidate'] == row['registered'] and not row['changed'] for row in actual['schemas'].values())
        def identity(files):
            return hashlib.sha256(''.join(f'{k}:{v}\n' for k,v in sorted(files.items())).encode()).hexdigest()
        assert identity(registered) == package['protocol'] == actual['registered_protocol']
        for path, (old, new) in stage['inputs'].items():
            assert registered[path] == old != new
            assert hashlib.sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == new
            registered[path] = new
        assert identity(registered) == actual['candidate_protocol'] != actual['registered_protocol']


def main():
    prior = HERE.parent/'serve-public-project-provider-20261213'
    wire = compressed(prior/'http.json.gz')
    accepted = json.loads((prior/'result.json').read_bytes())
    business = accepted['business']
    issue = HERE.parent/'serve-python-runtime-release-20261212'
    issued = json.loads((issue/'issued.json').read_bytes())['publication']
    host = json.loads((HERE/'host.json').read_bytes())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['registered'] == issued['publication_revision'] == 770
    assert host['manifest'] == issued['primary'] and host['registered_engine'] == issued['engine']
    verify_next_package(issued)
    assert host['desired'] == 'STOPPED' and not any(host['active'].values())
    assert host['protected'] == accepted['protected'] and host['gpu_lock_available_after']
    scope = json.loads((issue/'scope.json').read_bytes())
    assert host['frozen_native_source'] == scope['native_and_client_commit']
    old_inputs = json.loads((prior/'change-validation.json').read_bytes())['inputs']
    for source in ['src/server/shell_resource.cpp', 'src/server/container_execution.cpp']:
        assert host['unchanged_baseline_sources'][source] == old_inputs[source]
    error = json.loads(wire['upstream-error'])['error']
    assert error['code'] == 'shell_resource_failed'
    error_sha = hashlib.sha256(wire['upstream-error'].encode()).hexdigest()
    ok_sha = hashlib.sha256(wire['stored'].encode()).hexdigest()
    clients = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
               'node-6.34.0', 'node-7.47.0'}
    cases = {'auth':401, 'busy':503, 'limited':429, 'forbidden':403}
    for phase, denied_count in [('before', 3), ('after', 1)]:
        data = compressed(HERE/(phase+'.json.gz'))
        assert data['model_starts'] == 0 and set(data['clients']) == clients
        tags = {name+'/'+case for name in clients for case in cases}
        assert set(data['provider']) == set(data['posts']) == tags
        for name, observations in data['clients'].items():
            assert set(observations) == cases.keys()
            for case, observation in observations.items():
                tag = name+'/'+case
                rejected = case == 'auth'
                count = denied_count if rejected else 2
                assert data['posts'][tag] == count
                assert data['provider'][tag] == ([401]*count if rejected else [cases[case], 200])
                first = dict(status=502, retry='false' if rejected and phase == 'after' else None,
                             sha256=error_sha)
                success = dict(status=200, retry=None, sha256=ok_sha)
                assert observation['responses'] == ([first]*count if rejected else [first, success])
                assert observation['outcome'] == (error['code'] if rejected else business['tree'])
        assert sum(data['posts'].values()) == (54 if phase == 'before' else 42)

    for prefix, timing in zip(('', 'dispatch-'), host['leases'], strict=True):
        lease = json.loads((HERE/(prefix+'lease.json')).read_bytes())
        samples = [json.loads(line) for line in gzip.decompress(
            (HERE/(prefix+'nvml.jsonl.gz')).read_bytes()).splitlines()]
        verify_lease_samples(lease, samples)
        assert lease['lease_inherited_by_child'] and all(row['pids'] == [] for row in samples)
        start = timing['acquired']
        assert start['event'] == 'lease_acquired' and start['pid'] == lease['finished']['pid']
        assert timing['seconds'] == round(lease['finished']['monotonic']-start['monotonic'], 3)
    dispatch = json.loads((HERE/'dispatch.json').read_bytes())
    assert dispatch['arch'] == 'aarch64' and dispatch['model_starts'] == 0
    assert dispatch['executor']['rejected'] == ['direct', 'program', 'resume']
    assert dispatch['provider_statuses'] == [401, 401, 401]
    assert dispatch['executor']['rolled_back_files']['data'] == []
    results = (HERE/'native-tests.txt').read_text().splitlines()
    assert results[-1] == '6 tests, 6 passed, 0 failed, 0 skipped'
    assert set(results[:-1]) == {'[PASS] '+name for name in (
        'server_http_parse_error_terminal', 'server_http_error_classification',
        'server_http_unknown_write_receipts_suppress_sdk_retries',
        'server_tool_error_retry_hint_keeps_public_error_and_parameter',
        'server_http_stream_error_is_single_terminal',
        'shell_resource_policy_intersects_exact_uri_domain_and_owner')}
    print('Six default SDKs, 96 matched POST/GET pairs, three tool dispatches and six native contracts verified.')


if __name__ == '__main__':
    main()
