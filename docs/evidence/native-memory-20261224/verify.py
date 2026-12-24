"""Verify scoped native memory and recovery receipts."""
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
    assert len(checks['native']) == 30 and len(checks['gateway']) == 21
    assert 'PASS running device fault cleanup without replacement' in checks['native']
    assert 'PASS pressure keeps ingress closed and alive until operator stop' in checks['gateway']
    assert checks['memory'] == [
        'PASS budgets, generation, clock and durable intent',
        'PASS v2 post-window low and unknown wait on one grant before exec',
        'PASS missing sample and 4 GiB launch boundary before spending a grant',
        'PASS critical equality, interrupted lows and missing telemetry retain generation',
        'PASS confirmed critical pressure drains once and recovers through normal budgets',
        'PASS stalled reader isolation, bounded recovery and durable stop while blocked',
    ]
    assert checks['legacy'][-1] == '13 tests, 13 passed, 0 failed, 0 skipped'
    assert len(checks['legacy']) == 14
    for name in ('engine', 'guardian', 'ingress'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    registered = checks['registration']
    assert registered['unchanged'] and registered['state'] == 'STOPPED'
    assert registered['revision'] == 796
    assert registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    for prefix in ('initial-', ''):
        lease(read(prefix + 'lease.json'))
        business(read(prefix + 'business.json'))
    initial = read('initial-business.json')
    final = read('business.json')
    for name in ('binary', 'guardian'):
        assert initial[name] != final[name]
    assert initial['ingress'] == final['ingress']


def business(row):
    assert row['passed'] and row['tls_openssl']
    for name in ('binary', 'guardian', 'ingress', 'protocol', 'pin'):
        assert len(bytes.fromhex(row[name])) == 32
    assert [(r['name'], r['code']) for r in row['requests']] == [
        ('ready-1', 200), ('config-1', 200), ('owner', 200),
        ('owner-rpm', 429), ('independent', 200)]
    assert row['denials']['owner-rpm'] == 'client_rpm_exhausted'
    assert row['question'] == 'What is 19 + 23? Return only the number.'
    assert len(row['answers']) == 2 and all(
        a['text'] == '42' and a['finish'] == 'stop' and a['completion_tokens'] > 0
        for a in row['answers'])
    assert set(row['observations']) == {'ready', 'served'}
    for sample in row['observations'].values():
        assert sample == dict(guardian_memory='OPEN', model_launch_memory='OPEN',
                              last_pressure_generation=0, business_ready=True,
                              journal_threads=2)
    assert set(row['python_mapped']) == {'ready1', 'end1'}
    assert not any(row['python_mapped'].values())
    for phase in row['python_mapped']:
        assert not any(row['icu_mapped'][phase].values())
        assert 'gateway' in row['icu_mapped'][phase]
        assert row['ple'][phase]['sidecar_open'] and row['ple'][phase]['kernel_rings']
    g, = row['generations']
    assert g['generations'] == dict(model=1, controller=1, gateway=1)
    assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
    assert g['initial_limits'] == 7 and g['continuity'] == 'conservative_new_window'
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
    for client, answer, rejected in [(a, row['answers'][0], 1),
                                     (b, row['answers'][1], 0)]:
        cost = answer['prompt_tokens'] + answer['completion_tokens']
        assert client == dict(requests=1, admitted=1, tokens=cost,
                              settled_tokens=cost, rpm_rejected=rejected)


if __name__ == '__main__':
    main()
    print("Native memory protection receipts verified.")
