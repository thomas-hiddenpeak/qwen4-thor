"""Check the package proof and the captured HTTP results without a model or GPU."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def main():
    qualified = read('qualification.json')
    staged = read('staged-package.json')
    run = read('execution.json')
    binding = qualified['binding']
    assert staged['binding'] == binding
    for observation in (qualified, staged):
        assert observation['fixture'] is True and observation['arch'] == 'aarch64'
        assert 'Thor' in observation['model'] and observation['repacked'] is True
        assert observation['initial'] == 'verified' and observation['lost_module'] == 'unavailable'
        assert observation['migration'] == 'explicit_extension_only'
        assert observation['observed_protocol'] == run['protocol']
        assert observation['binary'] == binding['engine_sha256'] == run['engine']
    assert set(qualified['negative']) == {
        'missing_result', 'enabled_network', 'local_runs_server', 'missing_call',
        'local_package_with_asset', 'notice_changed', 'notice_symlink', 'notice_fifo',
        'different_engine_pin', 'repack_missing_runtime', 'changed_sealed_binding'}
    assert 'pin in this engine' in qualified['negative']['different_engine_pin']
    files = binding['files']
    assert set(files) == {'shell.js', 'manifest.json', 'licenses/NOTICE', 'licenses/just-bash',
                          'licenses/re2js', 'licenses/sprintf-js', 'licenses/sprintf-js-CONTRIBUTORS.md'}
    material = ''.join(f'{files[name]}  {name}\n' for name in sorted(files)).encode()
    assert hashlib.sha256(material).hexdigest() == binding['distribution_sha256']
    assert binding['distribution_sha256'] == 'bef3e0d9bb9ab97801eab49d47dbc09d22151567b8da473e0e657fe474965ecf'
    assert (HERE.parents[2] / 'src/server/contracts/shell_workspace.sha256').read_text().strip() == files['shell.js']
    assert files == json.loads((HERE.parent / 'serve-hosted-shell-output-20261212/asset.json').read_bytes())['runtime']
    assert run['business']['asset_sha256'] == files['shell.js']
    assert run['business']['fixture_manifest'] == staged['package_manifest']
    assert run['starts'] == 1 and run['status'] == 'PASSED' and run['ports_free'] and run['exit_code'] == 0
    assert run['pid'] == run['business']['pid'] and run['business']['start_ticks'] > 0
    assert run['before'] == run['after'] and run['after']['desired'] == 'STOPPED'
    assert run['after']['publication'] == 764 and len(run['after']['hashes']) == 6
    assert run['protocol_sources'] == 1137
    lease = read('gpu-lease.json')
    nvml = lease['nvml_session']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
    assert nvml['worker_reaped'] and nvml['status'] == 'OK'
    assert nvml['queries'] == nvml['completed_queries'] > 0
    attempts = read('prior-attempts.json')
    assert [a['attempt'] for a in attempts] == [1, 2, 3]
    for failed in attempts:
        assert failed['lease']['status'] == 'COMMAND_FAILED' and not failed['wire_captured']
        assert failed['lease']['nvml_session']['worker_reaped']
        previous = failed['execution']
        if failed['attempt'] == 3:
            assert previous is None
            continue
        assert previous['status'] == 'INCOMPLETE' and 'business' not in previous
        assert previous['before'] == previous['after'] == run['before']
        assert previous['starts'] == 1 and previous['ports_free'] and previous['exit_code'] == 0

    wire = json.loads(gzip.decompress((HERE / 'wire.json.gz').read_bytes()))
    assert set(wire) == {'before', 'missing', 'restored', 'ready_without_shell', 'chat_without_shell',
                         'shell_without_asset', 'restored_execution'}
    assert len(wire) == run['business']['case_count']
    for name, row in wire.items():
        assert row['status'] == (503 if name == 'shell_without_asset' else 200)
    body = {name: json.loads(row['body']) for name, row in wire.items()}
    assert body['restored'] == body['before']
    before, missing = body['before'], body['missing']
    assert {k for k in before if before[k] != missing.get(k)} == {'responses'}
    live, degraded = before['responses'], missing['responses']
    assert live.keys() == degraded.keys() and before.keys() == missing.keys()
    assert {k for k in live if live[k] != degraded[k]} == {'shell', 'output_items'}
    assert live['shell']['environments'] == ['local', 'container_auto', 'container_reference']
    assert live['shell']['hosted']['network'] == 'disabled'
    assert degraded['shell'] == dict(executor='client', environments=['local'],
                                     automatic_execution=False, result_item='shell_call_output')
    assert 'shell_call_output' in live['output_items']
    assert [t for t in live['output_items'] if t != 'shell_call_output'] == degraded['output_items']
    assert body['ready_without_shell'] == dict(status='ready', live=True, ready=True)
    assert body['chat_without_shell']['choices'][0]['message']['content'].strip() == '42'
    error = body['shell_without_asset']['error']
    assert error['code'] == 'responses_input_resolution_required' and error['param'] == 'tools[0].environment'
    response = body['restored_execution']
    assert response['status'] == 'completed'
    call, result, message = response['output']
    assert [x['type'] for x in (call, result, message)] == ['shell_call', 'shell_call_output', 'message']
    assert call['action']['commands'] == ['printf RESTORED'] and call['call_id'] == result['call_id']
    assert result['output'] == [dict(stdout='RESTORED', stderr='', outcome=dict(type='exit', exit_code=0))]
    assert message['content'][0]['text'].strip() == 'RESTORED'
    assert 'Ran 8 tests' in (HERE / 'contracts.txt').read_text()
    assert (HERE / 'contracts.txt').read_text().rstrip().endswith('OK')
    lifecycle = (HERE / 'lifecycle-clean.txt').read_text()
    assert 'Built target q4t_service_cli_fixture' in lifecycle and 'Ran 21 tests' in lifecycle
    assert lifecycle.rstrip().endswith('OK')
    for name in ('test_selected_workers_execute_only_the_qualified_image',
                 'test_live_transport_rejects_invalid_options_offline',
                 'test_packaged_native_entry_prepares_new_target_and_round_trips_without_state_reset'):
        assert any(line.startswith(name) and line.endswith(' ... ok') for line in lifecycle.splitlines())
    print('Thor package and repack, 11 rejected inputs, 8 regressions and 21 portable lifecycle tests, '
          '7 HTTP observations, 2 real generations, same model process, rev764 preserved.')


if __name__ == '__main__':
    main()
