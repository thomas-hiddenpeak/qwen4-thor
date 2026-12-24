"""Verify managed access recovery and redacted device receipts."""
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
    assert 'PASS 128 receipt boundary and expired proposal rejection' in checks['gateway']
    assert 'PASS paired v2 upgrade and rollback retain both revocations' in checks['gateway']
    assert len(checks['gateway']) == 11 and len(set(checks['legacy'])) == 5
    assert checks['access'][-1] == '8 tests, 8 passed, 0 failed, 0 skipped'
    assert 'PASS busy reader preserves active access and converges after release' in checks['gateway']
    assert 'PASS full 4096-key history beyond control frame and overflow refusal' in checks['gateway']
    assert 'PASS fixed-state compatibility and missing or corrupt access fail closed' in checks['gateway']
    assert 'PASS overlapping rotation, revocation without backend file and permanent ownership' in checks['gateway']
    assert checks['interoperability'] == [
        'PASS recovered Thor credential policy interoperates with packaged policy reader',
        'PASS 18 key-count and revocation cases for 1, 8 and 64 clients']
    for name in ('engine', 'guardian', 'ingress'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    assert set(checks['ingress_needed']) == {
        'libstdc++.so.6', 'libgcc_s.so.1', 'libc.so.6', 'ld-linux-aarch64.so.1'}
    registered = checks['registration']
    assert registered['unchanged'] and registered['state'] == 'STOPPED'
    assert registered['revision'] == 796
    assert registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    lease(read('lease.json'))
    row = read('business.json')
    assert row['passed'] and 0 < row['elapsed_to_denial'] < 60
    assert row['tls_openssl'] and row['same_model_and_controller']
    for name in ('binary', 'guardian', 'ingress', 'protocol', 'pin'):
        assert len(bytes.fromhex(row[name])) == 32
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('initial-new', 401), ('owner', 200),
        ('overlap-old', 429), ('overlap-new', 429), ('revoked', 401),
        ('rotated-rpm', 429), ('still-revoked', 401), ('restarted-rpm', 429),
        ('independent', 200), ('revoked-account', 401)]
    for r in row['requests']:
        assert len(bytes.fromhex(r['body_sha256'])) == 32
        if r['code'] == 401:
            assert row['denials'][r['name']] == 'gateway_unauthorized'
        if r['code'] == 429:
            assert row['denials'][r['name']] == 'client_rpm_exhausted'
    assert len(row['publications']) == 2
    for revision, p in enumerate(row['publications'], 1):
        assert p['revision'] == revision and p['gateway_generation'] == 1
        assert p['active_keys'] == 4 - revision and p['revoked_clients'] == 1
        assert p['history_keys'] == 4 and p['credential_values_redacted']
        assert p['durable'] and p['live_applied'] and p['replayed'] and not p['model_actions']
    assert row['recovered_access_revision'] == row['stopped_access_revision'] == 2
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 2 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['completion_tokens'] > 0
        for a in row['answers'])
    tokens = [a['prompt_tokens'] + a['completion_tokens'] for a in row['answers']]
    assert set(row['python_mapped']) == {'ready1', 'ready2'}
    assert not any(row['python_mapped'].values())
    for phase in row['python_mapped']:
        assert not any(row['icu_mapped'][phase].values())
        assert 'gateway' in row['icu_mapped'][phase]
        assert row['ple'][phase]['sidecar_open'] and row['ple'][phase]['kernel_rings']
    assert row['customers'][0]['requests_per_minute'] == 1
    g, = row['generations']
    assert g['generations'] == dict(model=1, controller=1, gateway=2)
    assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
    assert g['stop_durable'] and g['cleanup_confirmed']
    assert g['state'] == g['desired'] == 'STOPPED'
    assert g['roles_exited'] and g['exit'] == 0 and g['ports_closed']
    assert 0 < g['gateway_recovery_seconds'] <= row['elapsed_to_denial']
    assert not any(g['quota'].values()) and len(g['seal_sha256']) == 64
    reserve = g['reservation']
    assert reserve['status'] == 'PASS' and reserve['count'] > 0
    assert reserve['count'] == reserve['allocated'] == reserve['freed']
    assert reserve['count'] == reserve['consumed']
    a, b, c = g['usage']
    assert a == dict(requests=1, admitted=1, tokens=tokens[0],
                     settled_tokens=tokens[0], rpm_rejected=4)
    assert b == dict(requests=1, admitted=1, tokens=tokens[1],
                     settled_tokens=tokens[1], rpm_rejected=0)
    assert not any(c.values())


if __name__ == '__main__':
    main()
    print("Native managed access receipts verified.")
