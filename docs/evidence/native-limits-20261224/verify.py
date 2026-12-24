"""Verify managed limits and redacted device receipts."""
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
    assert len(checks['gateway']) == 17 and len(set(checks['legacy'])) == 5
    assert checks['access'][-1] == '8 tests, 8 passed, 0 failed, 0 skipped'
    assert 'PASS busy reader preserves active access and converges after release' in checks['gateway']
    assert 'PASS full 4096-key history beyond control frame and overflow refusal' in checks['gateway']
    assert 'PASS fixed-state compatibility and missing or corrupt access fail closed' in checks['gateway']
    assert 'PASS overlapping rotation, revocation without backend file and permanent ownership' in checks['gateway']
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
    assert row['tls_openssl']
    for name in ('binary', 'guardian', 'ingress', 'protocol', 'pin'):
        assert len(bytes.fromhex(row[name])) == 32
    assert 'PASS prior receipt handoff and unknown policy fallback' in checks['gateway']
    assert "PASS limits receipt expiry closes exact recovery at 129" in checks["gateway"]
    assert "PASS planned stop seals a published but unanswered update" in checks["gateway"]
    review = checks["review"]
    assert review["host_only"] and review["delay_ms"] == 600
    assert review["regression"] == "lost seal after delayed publication reply"
    assert set(review["updated"]) == {"q4t", "q4t-ingress", "q4t-guardian"}
    assert all(len(bytes.fromhex(v)) == 32 for v in review["updated"].values())
    assert 'PASS approved v4 to v3 path before admission and usage restore' in checks['gateway']
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('unassigned', 401), ('owner', 200),
        ('initial-rpm', 429), ('after-raise', 200), ('no-reset', 429),
        ('added', 200), ('lower-rpm', 429), ('tpm', 429),
        ('ready-2', 200), ('config-2', 200), ('restarted-rpm', 429),
        ('independent', 200), ('added-after', 200), ('added-rpm', 429)]
    for r in row['requests']:
        assert len(bytes.fromhex(r['body_sha256'])) == 32
        if r['code'] == 401:
            assert row['denials'][r['name']] == 'gateway_unauthorized'
        if r['code'] == 429:
            assert row['denials'][r['name']] == (
                'client_tpm_exhausted' if r['name'] == 'tpm' else 'client_rpm_exhausted')
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 5 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['completion_tokens'] > 0
        for a in row['answers'])
    assert row['stale_rejected'] and row['unassigned_rejected']
    assert row['customers'][0]['requests_per_minute'] == 1
    for rev, action in enumerate(('increase', 'decrease'), 8):
        receipt = row['updates'][action]
        assert receipt['revision'] == rev and receipt['clients'] == 4
        assert receipt['confirmed'] and receipt['replayed']
        assert len(bytes.fromhex(receipt['digest'])) == 32
    assert set(row['python_mapped']) == {'ready1', 'end1', 'ready2', 'end2'}
    assert not any(row['python_mapped'].values())
    for phase in row['python_mapped']:
        assert not any(row['icu_mapped'][phase].values())
        assert 'gateway' in row['icu_mapped'][phase]
        assert row['ple'][phase]['sidecar_open'] and row['ple'][phase]['kernel_rings']
    assert len(row['generations']) == 2
    tokens = [a['prompt_tokens'] + a['completion_tokens'] for a in row['answers']]
    for n, g in enumerate(row['generations'], 1):
        assert g['generations'] == dict(model=n, controller=n, gateway=n)
        assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
        assert g['initial_limits'] == (7 if n == 1 else 9)
        assert g['continuity'] == (
            'conservative_new_window' if n == 1 else 'same_boot_exact')
        assert g['stable_processes'] and g['stop_durable'] and g['cleanup_confirmed']
        assert g['state'] == g['desired'] == 'STOPPED'
        assert g['roles_exited'] and g['exit'] == 0 and g['ports_closed']
        assert not any(g['quota'].values()) and len(g['seal_sha256']) == 64
        reserve = g['reservation']
        assert reserve['status'] == 'PASS' and reserve['count'] > 0
        assert reserve['count'] == reserve['allocated'] == reserve['freed']
        assert reserve['count'] == reserve['consumed']
        a, b, c, d = g['usage']
        assert not any(c.values())
        for client, admitted, costs, rejected in [
                (a, 2, sum(tokens[:2]), 2 + n),
                (b, n - 1, tokens[3] * (n - 1), 0),
                (d, n, tokens[2] + tokens[4] * (n - 1), n - 1)]:
            assert client == dict(requests=admitted, admitted=admitted,
                                  tokens=costs, settled_tokens=costs,
                                  rpm_rejected=rejected)


if __name__ == '__main__':
    main()
    print("Native managed limits receipts verified.")
