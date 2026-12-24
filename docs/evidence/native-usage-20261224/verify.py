"""Verify native quota continuity and redacted device receipts."""
import json
from pathlib import Path


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def lease(row):
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['released'] and row['compute_backend'] == 'nvml'
    assert row['lease_inherited_by_child'] and not row['performance_acceptance']
    session = row['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped']
    assert session['completed_queries'] > 0 and session['worker_returncode'] == 0


def main():
    checks = read('checks.json')
    assert len(checks['native']) == 30
    assert 'PASS lost policy quarantined on first controller recovery' in checks['native']
    assert 'PASS faulted model releases controller without stop escalation' in checks['native']
    for name in ('exact windows, online and batch across three generations',
                 'reboot preserves totals only',
                 'stale, future, changed and damaged usage rejected',
                 'busy seal bounded, successor fenced and stoppable',
                 'v2 conservative window before model exec',
                 'wrong client policy quarantined without restart'):
        assert f'PASS {name}' in checks['native']
    assert checks['guards'][-1] == '2 tests, 2 passed, 0 failed, 0 skipped'
    for name in ('engine', 'guardian'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    registered = checks['registration']
    assert registered['unchanged'] and registered['state'] == 'STOPPED'
    assert registered['revision'] == 796
    assert registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    lease(read('lease.json'))
    row = read('business.json')
    assert row['passed'] and 0 < row['elapsed_to_denial'] < 60
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('owner', 200), ('initial-rpm', 429),
        ('restarted-rpm', 429), ('ready-2', 200), ('config-2', 200),
        ('independent', 200), ('anonymous', 401)]
    assert row['denials'] == {'anonymous': 'client_authentication_failed',
                              'initial-rpm': 'client_rpm_exhausted',
                              'restarted-rpm': 'client_rpm_exhausted'}
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 2 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['completion_tokens'] > 0
        for a in row['answers'])
    tokens = [a['prompt_tokens'] + a['completion_tokens'] for a in row['answers']]
    assert not any(row['python_mapped'].values())
    assert len(row['generations']) == 2
    assert row['generations'][1]['conservative_wait_observed']
    assert row['customers'][0]['requests_per_minute'] == 1
    for i, g in enumerate(row['generations'], 1):
        assert g['generation'] == i and g['quota_wait_ms'] == 0
        assert g['generations'] == dict(model=i, controller=i)
        assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
        assert g['stop_durable'] and g['cleanup_confirmed']
        assert g['state'] == g['desired'] == 'STOPPED'
        assert g['roles_exited'] and g['exit'] == 0 and g['port_closed']
        assert not any(g['quota'].values()) and len(g['seal_sha256']) == 64
        reserve = g['reservation']
        assert reserve['status'] == 'PASS' and reserve['count'] > 0
        assert reserve['count'] == reserve['allocated'] == reserve['freed']
        assert reserve['count'] == reserve['consumed']
        a, b, c = g['usage']
        assert a == dict(requests=1, admitted=1, tokens=tokens[0],
                         settled_tokens=tokens[0], rpm_rejected=i)
        assert b == dict(requests=i-1, admitted=i-1, tokens=tokens[1]*(i-1),
                         settled_tokens=tokens[1]*(i-1), rpm_rejected=0)
        assert not any(c.values())
    final = read('recovery.json')
    lease(final['lease'])
    assert registered['after_injection_unchanged']
    assert final['passed'] and final['policy_removed'] and final['no_seal']
    assert final['controller_exit_injected'] and 0 < final['isolated_in'] < 35
    assert final['protocol'] == row['protocol']
    assert final['shared_server_library'] == row['shared_server_library']
    assert len(bytes.fromhex(row['shared_server_library'])) == 32
    assert final['binary'] != row['binary'] and final['guardian'] != row['guardian']
    assert final['answers'] == row['answers'][:1]
    assert final['question'] == row['question']
    assert [(r['name'], r['code']) for r in final['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('owner', 200)]
    g, = final['generations']
    assert g['generations'] == dict(model=1, controller=2)
    assert g['quarantine'] == 'identity_invalid'
    assert g['stop_durable'] and g['cleanup_confirmed']
    assert g['state'] == g['desired'] == 'STOPPED'
    assert g['roles_exited'] and g['exit'] == 0 and g['port_closed']
    assert not any(g['quota'].values()) and not any(final['python_mapped'].values())
    reserve = g['reservation']
    assert reserve['status'] == 'PASS' and reserve['count'] > 0
    assert reserve['count'] == reserve['allocated'] == reserve['freed']
    assert reserve['count'] == reserve['consumed']
    print('PASS native usage handoff, rate protection, isolation and cleanup')


if __name__ == '__main__':
    main()
