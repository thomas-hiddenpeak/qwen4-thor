"""Validate the digested native service policy and isolated device receipts."""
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
    assert len(checks['native']) == 23
    assert 'PASS pinned clients, private input, restart and stop' in checks['native']
    assert 'PASS wrong client policy quarantined without restart' in checks['native']
    assert checks['native'].count(
        'PASS native version switch, pins, stale replay and rollback') == 3
    assert checks['engine'][-1] == '38 tests, 38 passed, 0 failed, 0 skipped'
    for name in ('engine', 'guardian'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    registered = checks['registration']
    assert registered['unchanged'] and registered['state'] == 'STOPPED'
    assert registered['revision'] == 796
    assert registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')

    lease(read('lease.json'))
    row = read('business.json')
    bad = row['negative']
    lease(bad['lease'])
    assert bad['engine'] == row['binary'] and bad['status'] != 0
    assert bad['denied'] == 'client policy identity changed'
    assert (bad['before'], bad['after']) == (7, 8)
    assert bad['port_closed'] and bad['no_reservation_log'] and not bad['secret_in_output']
    assert row['policy']['sha256'] == row['pin']
    assert row['policy']['enabled'] and row['policy']['revision'] == 7
    assert row['policy']['clients'] == 3 and row['policy']['credential_values_redacted']
    assert row['governance']['policy_version'] == 4 and row['governance']['fair_queue']
    assert row['governance']['restart'] == 'reset'
    assert row['generations'] == {'controller': 1, 'model': 1}
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready', 200), ('config', 200), ('anonymous', 401), ('token-limit', 429),
        ('owner', 200), ('request-limit', 429), ('own', 200), ('other', 404),
        ('independent', 200), ('live-policy', 200), ('anonymous-after', 401)]
    assert row['denials'] == {'anonymous': 'client_authentication_failed',
                              'token-limit': 'client_tpm_exhausted',
                              'request-limit': 'client_rpm_exhausted',
                              'other': 'object_not_found',
                              'anonymous-after': 'client_authentication_failed'}
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 2 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['tokens'] > 0
        for a in row['answers'])
    assert row['stored_matches'] and row['policy_removed'] and row['refused_check']
    assert row['passed'] and row['stop_durable'] and row['cleanup_confirmed']
    assert row['state'] == row['desired'] == 'STOPPED'
    assert row['roles_exited'] and row['exit_code'] == 0 and row['port_closed']
    assert not any(row['quota'].values()) and not any(row['python_mapped'].values())
    reservation = row['reservation']
    assert reservation['status'] == 'PASS' and reservation['count'] > 0
    assert reservation['count'] == reservation['allocated'] == reservation['freed']
    print('PASS native policy launch, exact file binding, isolation, quotas and cleanup')


if __name__ == '__main__':
    main()
