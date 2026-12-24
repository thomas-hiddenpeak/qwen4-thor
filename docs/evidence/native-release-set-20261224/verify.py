"""Verify native gateway release selection and the isolated Thor rollback."""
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
    assert len(checks['native']) == 30 and len(checks['gateway']) == 20
    assert checks['first_failure'] == 'incompatible native service selections'
    for name in (
        'missing, aliased, unsafe, mixed and unpinned triplets rejected',
        'lost gateway rollback restores profile and preserves both revocations and usage',
        'second managed switch requires gateway and intact rollback target',
        'planned stop seals a published but unanswered update',
        'paired v2 upgrade and rollback retain both revocations',
        'gateway replacement preserves healthy model and durable stop',
    ):
        assert 'PASS ' + name in checks['gateway']
    for name in ('engine', 'guardian', 'ingress'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    assert checks['review'] == dict(separate_filesystems=True, identical_groups=20,
                                    input_inode_links_ctime_unchanged=True)
    registered = checks['registration']
    assert registered['unchanged'] and registered['state'] == 'STOPPED'
    assert registered['revision'] == 796
    assert registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    lease(read('lease.json'))
    row = read('business.json')
    assert row['passed'] and 0 < row['elapsed_to_denial'] < 60
    assert row['tls_openssl'] and row['live_rollback_refused']
    prior = {'q4t': row['binary'], 'q4t-guardian': row['guardian'],
             'q4t-ingress': row['ingress']}
    accepted = row['release']
    assert set(prior) == set(accepted)
    for name, old in prior.items():
        assert len(bytes.fromhex(old)) == len(bytes.fromhex(accepted[name])) == 32
        assert old != accepted[name]
    for role in ('guardian', 'ingress'):
        assert checks['pins'][role] == accepted['q4t-' + role]
    assert row['switch'] == dict(refused_wrong_digest=True, prior_files_unchanged=True,
                                 stopped=True, previous_gateway='configuration',
                                 active_gateway='release')
    assert row['rollback'] == dict(refused_stale=True, restored_original_bytes=True,
                                   fresh_selection=True, stopped=True, preserved=[
                                       'native-access.json', 'native-ledger.json',
                                       'native-limits.json', 'native-usage.json'])
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('owner', 200), ('initial-rpm', 429),
        ('revoked', 401), ('new-rpm', 429), ('ready-2', 200), ('config-2', 200),
        ('revoked-after', 401), ('restarted-rpm', 429), ('independent', 200), ('tpm', 429)]
    for r in row['requests']:
        assert len(bytes.fromhex(r['body_sha256'])) == 32
        if r['code'] == 401:
            assert row['denials'][r['name']] == 'gateway_unauthorized'
        if r['code'] == 429:
            assert row['denials'][r['name']] == (
                'client_tpm_exhausted' if r['name'] == 'tpm' else 'client_rpm_exhausted')
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 2 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['completion_tokens'] > 0
        for a in row['answers'])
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
        assert g['active_programs'] == (accepted if n == 1 else prior)
        assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
        assert g['initial_limits'] == (7 if n == 1 else 8)
        assert g['final_limits'] == 8 and g['access_revision'] == 1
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
        a, b, c = g['usage']
        assert not any(c.values())
        for client, admitted, costs, rejected in [
                (a, 1, tokens[0], 1 + n),
                (b, n - 1, tokens[1] * (n - 1), 0)]:
            assert client == dict(requests=admitted, admitted=admitted,
                                  tokens=costs, settled_tokens=costs,
                                  rpm_rejected=rejected)


if __name__ == '__main__':
    main()
    print("Native release selection and rollback verified.")
