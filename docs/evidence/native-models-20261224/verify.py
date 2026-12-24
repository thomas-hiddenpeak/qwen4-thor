"""Check the sanitized native model and memory refusal receipts."""
import json
from pathlib import Path


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def lease(row, failed=False):
    assert row['status'] == ('COMMAND_FAILED' if failed else 'COMPLETED')
    assert row['child_returncode'] == int(failed)
    assert row['released'] and row['compute_backend'] == 'nvml'
    assert row['lease_inherited_by_child'] and not row['performance_acceptance']
    session = row['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped']
    assert session['worker_returncode'] == 0
    assert session['queries'] == session['completed_queries'] > 0


def cleaned(row, failed=False):
    assert row['state'] == row['desired'] == 'STOPPED'
    assert row['cleanup_confirmed'] and row['stop_durable'] and row['exit'] == 0
    assert row['ports_closed'] and row['no_active'] and row['quarantine'] is None
    assert row['roles_exited'] is (not failed)
    assert row['generations'] == dict(controller=1, model=2 if failed else 1, gateway=1)
    assert row['last_failure'] == (1 if failed else None)
    admission = row['admission']
    assert admission['headroom_bytes'] == 3072 * 2**20
    assert admission['required_bytes'] == (
        admission['estimate_bytes'] + admission['headroom_bytes'])


def main():
    checks = read('checks.json')
    assert checks['base'] == '51d9b3b0709ef0e98a60f9dbb5fa82cf2a7add50'
    for suite, count in dict(models=10, native=30, gateway=21, objects=7, memory=6).items():
        assert len(checks[suite]) == count
        assert all(line.startswith('PASS ') for line in checks[suite])
    for mode in ('valid', 'truncated', 'stale'):
        assert f'PASS startup memory {mode} report and budget' in checks['models']
    for program in ('engine', 'guardian', 'ingress'):
        assert f'-- Native {program} direct ELF dependency check passed' in checks['strict']
    registered = checks['registration']
    assert registered['state'] == 'STOPPED' and registered['unchanged']
    assert registered['revision'] == 796 and registered['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    diff = read('comparison.json')
    assert diff['masks'] == 512 and diff['valid_combinations'] == 92
    assert diff['primary_pairs'] == 30 and diff['primary_observed']
    assert len(set(diff['profiles'])) == 9
    pressure = read('pressure.json')
    for name in ('initial', 'fixed'):
        attempt = pressure[name]
        lease(attempt['lease'], name == 'initial')
        cleaned(attempt['outcome'], name == 'initial')
        admission = attempt['outcome']['admission']
        assert admission['state'] == 'startup_memory_insufficient'
        assert admission['observed_available_bytes'] < admission['required_bytes'] == 121078807836
    busy = pressure['transition']
    lease(busy['lease'], failed=True)
    assert busy['desired'] == 'STOPPED' and busy['last_failure'] is None
    assert busy['no_active'] and busy['generations'] == dict(controller=0, model=0, gateway=0)
    shortfall = pressure['shortfall']
    lease(shortfall['lease'], failed=True)
    cleaned(shortfall['outcome'])
    refused = shortfall['outcome']['admission']
    assert refused['state'] == 'startup_memory_insufficient'
    assert refused['observed_available_bytes'] < refused['required_bytes'] == 121078807836
    assert 'PASS seven engine workspace boundaries and CLI names' in checks['models']
    fixed = pressure['fixed']['outcome']
    assert fixed['durable_wait'] and fixed['waiting'] > 5
    assert fixed['reason'] == 'startup_memory_floor'
    assert fixed['floor_mib'] == (fixed['admission']['required_bytes'] + 2**20 - 1) // 2**20
    lease(read('lease.json'))
    results = read('business.json')
    full, absent = results['configured'], results['missing']
    for record in (full, absent):
        missing = record is absent
        assert record['passed'] and record['tls_openssl'] and record['config_removed']
        for name in ('binary', 'guardian', 'ingress', 'protocol', 'pin'):
            assert len(bytes.fromhex(record[name])) == 32
            if name != 'pin':
                assert record[name] == full[name]
        for name in ('binary', 'guardian'):
            assert record[name] == pressure['fixed'][name]
        assert record['directories_bound'] == (1 if missing else 9)
        profile = record['model_profile']
        assert 'directory' not in json.dumps(profile)
        assert profile['model_names']['name'] == diff['explicit_default']
        assert profile['model_names']['aliases'] == [record['chat_model']] == ['thor-managed']
        assert record['answers'][0]['text'] == '42' and record['answers'][0]['finish'] == 'stop'
        assert len(record['answers']) == len(record['generations']) == 1
        assert not record['normalized']['require_cuda_mps']
        assert record['normalized']['startup_memory_headroom_mib'] == 3072
        middle = [('missing', 503)] if missing else [
            ('tpm', 429), ('vector', 200), ('transcription', 200), ('speech', 200)]
        assert [(q['name'], q['code']) for q in record['requests']] == [
            ('ready-1', 200), ('config-1', 200), *middle, ('independent', 200),
            ('config-end', 200), ('ready-end', 200)]
        for stage in ('before', 'after'):
            assert len(record[stage]) == 10
            assert not any(x['core_readiness_dependency'] for x in record[stage].values())
        for moment in ('ready1', 'end1'):
            assert not record['python_mapped'][moment]
            assert not any(record['icu_mapped'][moment].values())
            ple = record['ple'][moment]
            assert not ple['liburing_mapped'] and ple['kernel_rings'] and ple['sidecar_open']
        g = record['generations'][0]
        cleaned(g)
        assert g['admission']['state'] == 'admitted' and g['stable_processes']
        assert g['admission']['observed_available_bytes'] >= g['admission']['required_bytes']
        assert g['managed_handoff'] == 'v3_plus_sealed_same_boot_restore'
        assert g['usage'][1]['admitted'] >= 1 and g['usage'][2]['admitted'] == 0
        reservation = g['reservation']
        assert reservation['status'] == 'PASS'
        assert reservation['allocated'] == reservation['consumed'] == reservation['freed'] > 0
        assert not any(g['quota'].values())
    assert full['generations'][0]['admission']['required_bytes'] == fixed['admission']['required_bytes']
    assert full['denials'] == {'tpm': 'client_tpm_exhausted'}
    assert full['embedding']['dimensions'] == 32 and abs(full['embedding']['norm'] - 1) < 1e-4
    words = full['transcription']
    assert words['words'] == 13 and words['text_matches'] and words['timings_match']
    assert words['clip_sha256'] == '46dbc998c9d1d48111267c40741dd3200f2e5bcf4075f8c4c97f4451160dce50'
    speech = full['speech']
    assert speech['rate'] == 24000 and speech['channels'] == 1 and speech['width'] == 2
    assert speech['count'] > 4800 and speech['peak'] > 80
    assert absent['denials'] == {'missing': 'embedding_assets_invalid'}
    assert absent['after']['embedding']['state'] == 'degraded'
    assert absent['after']['embedding']['reason'] == 'embedding_assets_invalid'
    print('PASS native model selection, refusal, optional backend isolation and cleanup')


if __name__ == '__main__':
    main()
