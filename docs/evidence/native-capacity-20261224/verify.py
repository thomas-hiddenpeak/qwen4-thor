"""Check the published capacity receipts offline. No model or device access."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_bytes())


def check_host(run):
    receipt = read('checks.json')
    assert receipt['source'] == 'f52343d1ef587c345f58c45f0d16e01dda84a435'
    assert receipt['registered'] == dict(revision=796, desired='STOPPED', unchanged=True,
        binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    assert receipt['initial_mismatch'] == 'state timeout'
    assert receipt['first_rollback_assertion'] == 'assert end==orig and digest()==before'
    assert receipt['no_build_python']
    assert set(receipt['strict']) == {
        f'-- Native {role} direct ELF dependency check passed' for role in ('guardian', 'engine')}
    lines = receipt['host']
    assert receipt['pre_review_pair'] == [run['binary'], run['guardian']]
    assert 'PASS missing backend rejected before selection' in lines
    assert 'PASS legacy switch without structured backend' in lines
    assert len(lines) == 20 and all(line.startswith('PASS ') for line in lines)
    assert lines.count('PASS native version switch, pins, stale replay and rollback') == 2
    assert 'PASS clipped capacity quarantined without model replacement' in lines
    assert 'PASS capacity source removal, interrupted response and restart' in lines
    offline = receipt['offline']
    assert len(offline['valid']) == 6 and len(offline['invalid']) == 8
    assert offline['old_refused_new_format']
    for kind in ['legacy', 'explicit']:
        pair = offline['real_pairs'][kind]
        assert pair['target'] == run['binary'] and pair['guardian'] == run['guardian']
        assert (pair['prior'] == pair['target']) == (kind == 'explicit')
        assert len(pair['before']) == 2 and pair['after'] == pair['before']
        assert pair['selection_rotated'] and pair['stale_refused']
        assert pair['profile_restored'] and pair['stopped']


def check_business(run):
    c = run['normalized']
    assert c == dict(run['profile'], require_cuda_mps=False)
    assert c['version'] == 2 and c['max_seq'] == 2 and c['max_len'] == 12288
    assert run['policy'] == 'uniform_context_clip' and run['auto_bytes'] > 0
    assert run['observed'] == dict(
        max_sequences=c['max_seq'], max_context_tokens=c['max_len'],
        slots=[c['max_len']] * c['max_seq'], prefill_chunk_tokens=c['max_prefill'],
        default_output_tokens=c['max_tokens'], max_inflight_requests=c['max_inflight_requests'],
        max_queued_requests=c['max_queued_requests'], request_deadline_ms=c['request_deadline_ms'],
        mtp_enabled=c['mtp_enabled'], mtp_k=c['mtp_k'], media_enabled=c['allow_media'],
        structured_backend=True, memory_budget_enabled=True,
        min_available_memory_mib=c['min_available_memory_mib'],
        memory_recovery_margin_mib=c['memory_recovery_margin_mib'],
        recovery=c['min_available_memory_mib'] + c['memory_recovery_margin_mib'],
        startup_memory_headroom_mib=c['startup_memory_headroom_mib'],
        cuda_allocation_limit_mib=c['cuda_allocation_limit_mib'],
        cuda_async_pool_limit_mib=c['cuda_async_pool_limit_mib'])
    assert run['config_removed'] and run['duplicate_refused']
    assert sorted((r['name'], r['code']) for r in run['requests']) == [
        (name, 200) for name in ['config', 'first', 'ready', 'second']]
    assert len({a['id_sha256'] for a in run['answers']}) == 2
    assert [a['input'] for a in run['answers']] == [
        f'What is {p}? Return only the number.' for p in ('19 + 23', '35 + 7')]
    assert all(a['finish'] == 'stop' and a['text'] == '42' and a['tokens'] > 0
               for a in run['answers'])
    for moment in ('ready', 'after'):
        assert not run['python_mapped'][moment]
        assert run['icu_mapped'][moment] == dict.fromkeys(
            ('controller', 'model', 'guardian', 'journal'), False)
        assert run['ple'][moment]['sidecar_open'] and run['ple'][moment]['kernel_rings'] > 0
        assert not run['ple'][moment]['liburing_mapped']
    assert run['passed'] and run['generations'] == dict(controller=1, model=1)
    assert run['state'] == run['desired'] == 'STOPPED'
    assert run['stop_durable'] and run['cleanup_confirmed'] and run['exit_code'] == 0
    assert run['roles_exited'] and run['port_closed']
    reservation = run['reservation']
    assert reservation['status'] == 'PASS'
    assert reservation['freed'] == reservation['allocated'] == reservation['consumed'] > 0
    assert run['quota'] == dict(charged_bytes=0, live_bytes=0, pending_bytes=0, unknown_bytes=0)


def check_lease():
    lease = read('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['released'] and lease['lease_inherited_by_child']
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    worker = lease['nvml_session']
    assert worker['worker_returncode'] == 0 and worker['worker_reaped']
    assert worker['status'] == 'OK' and worker['queries'] == worker['completed_queries'] > 0


if __name__ == '__main__':
    business = read('business.json')
    check_host(business)
    check_business(business)
    check_lease()
    print('PASS native capacities, rollback, Thor business and cleanup receipts')
