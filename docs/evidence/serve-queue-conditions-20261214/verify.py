"""Verify explicit closure against both issued roles and retain the observed open conditions."""
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EARLY = HERE.parent / 'serve-tools-stream-release-20261213'
CURRENT = HERE.parent / 'serve-observer-mov-release-20261213'


def read(path):
    return json.loads(path.read_bytes())


def main():
    record = read(HERE / 'readback.json')
    assert record['model_starts'] == 0 and record['revisions'] == [778, 780]
    previous = read(EARLY / 'registration/source-reuse.json')
    heartbeat = read(HERE.parent / 'serve-response-idle-20261213/change-validation.json')
    cache = read(HERE.parent / 'serve-chat-audio-cache-20261214/native-build.json')
    expected = heartbeat['inputs']['src/server/http_response.cpp']
    managed = read(EARLY / 'registration/managed.json')
    counts = {r['role']: r['metrics']['heartbeats'] for r in managed['packages']}
    assert counts == record['rev778_heartbeats'] == {'primary': 27, 'fallback': 27}
    for stage in (EARLY, CURRENT):
        issued = read(stage / 'issued.json')['publication']
        roles = read(stage / 'registration/packages.json')
        assert set(roles) == {'primary','fallback'}
        for role, package in roles.items():
            result = record['packages'][stage.name][role]
            assert result['manifest'] == package['manifest_sha256'] == issued[role]
            assert result['native_heartbeat'] == expected and result['host_sources'] == previous['host_sources']
            if stage == EARLY:
                assert result['readers'] == previous['client_sources']
            else:
                assert result['native_audio_cache'] == cache['changed_inputs']['src/server/prompt_cache_policy.cpp'][0]
                assert result['python_history'] == 'invalid tool call list'
                assert result['node_history'] == 'null in request history'
                sdks = record['rev780_sdk'][role]
                assert set(sdks) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                                     'node-6.34.0','node-7.47.0'}
                for name, rows in sdks.items():
                    if name.startswith('python-'):
                        assert rows == dict(function='read', custom='read', invalid_nested_mode='literal_error',
                                            typed_patch_caller=True)
                    else:
                        assert rows == dict(consumer='accepted', negative_controls=4)
    queue = read(ROOT / 'docs/serve-master-goals-v2.json')['execution_queue']
    previously = queue['resolved_rev776_conditional_deployment_blockers']
    assert {r['source_qualified'].split('/')[1] for r in previously} == {
        'serve-response-idle-20261213','serve-program-tool-contract-20261213','serve-host-trigger-removal-20261213'}
    assert all(r['resolved_by'].endswith(EARLY.name + '/issued.json') and r['remaining'] for r in previously)
    installed = read(CURRENT / 'issued.json')['publication']
    checked = {k: installed[k] for k in ('primary','fallback')}
    relevant = [r for r in queue['conditional_deployment_blockers'] if
                r.get('readback') == str((HERE / 'readback.json').relative_to(ROOT / 'docs'))]
    assert len(relevant) == 2 and all(r['observed_on_revision'] == 780 and r['observed_packages'] == checked and
                                       r['package_status'] == 'observed_on_installed_pair' for r in relevant)
    print('PASS: three archived rev776 conditions, both roles of rev778 and rev780, two present package conditions')


if __name__ == '__main__':
    main()
