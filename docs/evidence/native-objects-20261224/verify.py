"""Check the sanitized L2 receipts for the native object profile."""
import json
from pathlib import Path


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def main():
    checks = read('checks.json')
    assert checks['base'] == '7c68c577dd9fba3a82c2bb2fd014cebece7bdf5b'
    assert len(checks['native']) == 30 and len(checks['gateway']) == 21
    assert checks['objects'] == [
        'PASS budgets, generation, clock and durable intent',
        'PASS object limits, path, recordings and typed profile validation',
        'PASS explicit isolated object policy and observed drift',
        'PASS 16 KiB valid profile, oversize and symlink refusal',
        'PASS application profile survives source removal and restart without opening storage',
        'PASS 16 KiB valid profile, oversize and symlink refusal',
        'PASS application mismatch quarantined before admission',
    ]
    assert len(checks['worker']) == 39
    assert checks['worker'][-1] == '38 tests, 38 passed, 0 failed, 0 skipped'
    assert '[PASS] object_store_io_failure_recovers_without_replaying_write' in checks['worker']
    assert '[PASS] object_store_refuses_symlink_and_shared_directory' in checks['worker']
    for name in ('engine', 'guardian', 'ingress'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    registration = checks['registration']
    assert registration['state'] == 'STOPPED' and registration['unchanged']
    assert registration['revision'] == 796
    assert registration['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    lease = read('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['released']
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    session = lease['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped']
    assert session['worker_returncode'] == 0 and session['completed_queries'] > 0
    r = read('business.json')
    assert r['passed'] and r['tls_openssl'] and r['config_removed']
    for name in ('binary', 'guardian', 'ingress', 'protocol', 'pin', 'id_digest'):
        assert len(bytes.fromhex(r[name])) == 32
    assert r['application'] == dict(
        profile='q4t-objects-v1', live_recordings=False, directory_source='explicit',
        directory_redacted=True, isolated_io=True, core_readiness_dependency=False,
        max_object_mib=4, max_client_mib=12, max_total_mib=33,
        max_client_objects=14, max_total_objects=42, io_timeout_ms=1750)
    assert [(q['name'], q['code']) for q in r['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('owner', 200),
        ('self-1', 200), ('other-1', 404), ('ready-2', 200),
        ('config-2', 200), ('self-2', 200), ('other-2', 404), ('independent', 200)]
    assert r['denials'] == {f'other-{n}': 'object_not_found' for n in (1, 2)}
    assert r['question'] == 'What is 19 + 23? Return only the number.'
    assert len(r['answers']) == len(r['generations']) == 2
    assert all(a['text'] == '42' and a['finish'] == 'stop' for a in r['answers'])
    assert r['switch'] == dict(two_installations=True, same_build=True,
                               stopped=True, profile_unchanged=True)
    rb = r['rollback']
    assert rb['stopped'] and rb['restored_original_bytes'] and rb['refused_live']
    assert rb['stored_files_unchanged'] > 0
    assert rb['preserved'] == ['native-access.json', 'native-ledger.json',
                               'native-limits.json', 'native-usage.json']
    for n, g in enumerate(r['generations'], 1):
        for phase in (f'ready{n}', f'end{n}'):
            assert not r['python_mapped'][phase]
            assert not any(r['icu_mapped'][phase].values())
            assert r['ple'][phase]['sidecar_open'] and r['ple'][phase]['kernel_rings']
        assert g['private_directory_bound'] and g['no_default_store']
        assert g['effective'] == r['application'] and g['own_match'] and g['other_denied']
        assert g['generations'] == dict(model=n, controller=n, gateway=n)
        assert g['continuity'] == ('conservative_new_window' if n == 1 else 'same_boot_exact')
        assert g['stable_processes'] and g['stop_durable'] and g['cleanup_confirmed']
        assert g['state'] == g['desired'] == 'STOPPED'
        assert g['roles_exited'] and g['exit'] == 0 and g['ports_closed']
        assert not any(g['quota'].values()) and len(g['seal_sha256']) == 64
        reserve = g['reservation']
        assert reserve['event'] == 'finalized' and reserve['status'] == 'PASS'
        assert reserve['count'] == reserve['allocated'] == reserve['freed'] > 0
        assert [c['admitted'] for c in g['usage']] == [1, n - 1, 0]


if __name__ == '__main__':
    main()
    print('Verified native application profile and rollback receipts.')
