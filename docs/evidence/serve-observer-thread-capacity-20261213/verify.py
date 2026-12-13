"""Replay the kernel, service, wire and resource-bound preparation receipts."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def raw(name):
    data = (HERE / name).read_bytes()
    return gzip.decompress(data) if name.endswith('.gz') else data


def load(name):
    return json.loads(raw(name))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_sources_and_host():
    sources = load('identities.json')
    issued = json.loads((HERE.parent / 'serve-tools-stream-release-20261213/issued.json').read_bytes())['publication']
    assert sources['version'] == issued['publication_revision'] == 778
    assert sources['registered_manifest'] == issued['primary'] != sources['candidate_manifest']
    assert sources['roles']['engine']['programs']['q4t'] == sources['engine_sha256'] == issued['engine']
    assert sources['roles']['outer']['source'] == sources['modules']
    for k, digest in sources['modules'].items():
        assert sha((ROOT / k).read_bytes()) == digest != sources['registered_source'][k]
    assert sources['roles']['engine']['source'] == {
        k: v for k, v in sources['modules'].items() if k.startswith('tools/serve_service/')}
    assert sha((ROOT / sources['host_gate']).read_bytes()) == sources['host_gate_sha256']
    evidence = load('registered-resource.json')
    assert evidence['model_actions'] == 0 and evidence['empty_domain_removed'] and evidence['protected_files'] == 13
    old, updated = evidence['issued'], evidence['updated']
    assert not old['prepared'] and updated['prepared'] and 'retained resource adapter' in old['refusal']
    assert set(old['roles']) == set(updated['roles']) == {'primary', 'fallback'}
    workers = set()
    for role, new in updated['roles'].items():
        assert new['manifest'] == old['roles'][role]['manifest'] == issued[role]
        assert not old['roles'][role]['aware'] and new['aware'] and new['version'] == 6
        workers.add(new['worker'])
    assert len(workers) == 1
    return sources


def check_kernel():
    data = load('kernel.json')
    before = data['before']
    for role in ('thread', 'native_capture', 'standalone_capture', 'watchdog_start'):
        assert before[role] == {'type': 'RuntimeError', 'message': "can't start new thread"}
    assert 'before it is started' in before['watchdog_cleanup']['message']
    assert before['post_limit_thread'] == {'status': 'ok'}
    old, new = data['high_fd_before'], data['after']['high_fd']
    assert min(old['descriptor'], new['descriptor']) >= 1024
    assert old['input_bytes'] == new['input_bytes'] == new['captured_bytes'] == 2048
    assert old['input_sha256'] == new['input_sha256'] == new['captured_sha256']
    assert (old['captured_bytes'], old['failed'], new['failed']) == (0, 1, 0)
    pressure = data['after']['pressure']
    assert pressure['soft_limit'] == 1 and pressure['limit_restored'] and pressure['peer_progress']
    assert pressure['owner']['pid'] != pressure['peer']['pid'] and pressure['target_rc'] == -15
    floor = pressure['floor_bytes']
    assert floor > pressure['admitted']['total_bytes'] >= pressure['admitted']['available_bytes'] > 0
    first, *low, last = pressure['observations']
    assert first['reason'] == 'memory_observation_unavailable' and not first['signal_sent']
    assert low and all(row['state'] == 'LOW' and 0 < row['available_bytes'] < floor and
                       not row['signal_sent'] for row in low)
    stamps = [row['sampled_monotonic'] for row in [*low, last]]
    assert all(0 < b-a <= 2*pressure['memory_poll_seconds'] for a, b in zip(stamps, stamps[1:]))
    assert stamps[-1] - stamps[0] >= pressure['low_seconds']
    assert last['reason'] == 'critical_memory_pressure' and last['signal_sent']


def check_wire(rows):
    assert [row['label'] for row in rows] == ['degraded-json', 'rearmed-sse']
    data, stream = [raw(row['label'] + '.wire.gz') for row in rows]
    assert all(row['http'] == 200 and row['answer'] == '42' and row['sha256'] == sha(wire)
               for row, wire in zip(rows, (data, stream)))
    choice, = json.loads(data)['choices']
    assert choice['message']['content'] == '42' and choice['finish_reason'] == 'stop'
    frames = [line[6:] for line in stream.splitlines() if line.startswith(b'data: ')]
    assert frames[-1] == b'[DONE]'
    chunks = [json.loads(frame) for frame in frames[:-1]]
    assert len({chunk['id'] for chunk in chunks}) == 1
    choices = [item for chunk in chunks for item in chunk['choices']]
    assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']
    assert ''.join(c['delta'].get('content') or '' for c in choices) == '42'


def check_device(sources):
    result = load('business.json')
    previous = load('previous.json.gz')
    assert previous['lease']['status'] == 'COMMAND_FAILED' and "assert result['output_sinks']" in previous['failure']
    assert previous['business']['exit'] == 0 and previous['business']['protected_unchanged']
    assert previous['ledger']['model'] == 1 and not previous['business']['answers']
    assert previous['business']['output_sinks'][1].startswith('socket:[')
    assert result['status'] == 'PASS' and result['exit'] == 0
    assert result['protected_unchanged'] and len(result['protected']) == 13 and result['ports_free']
    assert result['protected'] == previous['business']['protected']
    roles = result['roles']
    assert len({pid for pid, _ in roles.values()}) == len(roles) == 4
    for phase in result['phases'].values():
        assert phase['model_ready'] and phase['business_ready'] and phase['model_generation'] == 1
        assert phase['state'] == 'READY_DEGRADED' and phase['controller_health']['reason'] == 'auxiliary_io_unavailable'
        assert all(phase[key] == pid and birth > 0 for key, (pid, birth) in roles.items())
    obs = load('observations.json')
    assert obs[0]['candidate'] == sources['candidate_manifest']
    refused = [v for v in obs if v['kind'] == 'kernel_refused']
    assert {v['name'] for v in refused} == {'q4t-memory-watchdog', 'q4t-observation-drain'}
    assert all(v['pid'] == roles['controller_pid'][0] and v['limit'] == 1 and
               v['error'] == "can't start new thread" for v in refused)
    samples = [v for v in obs if v['kind'] == 'valid_memory']
    assert [v['mode'] for v in samples] == ['owner_loop', 'thread']
    rearmed, = [v for v in obs if v['kind'] == 'rearmed']
    assert samples[0]['monotonic'] < rearmed['monotonic'] <= samples[1]['monotonic']
    assert rearmed['thread_id'] > 0 and all(v['available'] > 0 and v['state'] == 'OPEN' for v in samples)
    sinks = result['output_sinks']
    assert sinks['stdout'] == '/dev/null' and 1 in sinks['writable_null_fds']
    assert 2 in sinks['writable_null_fds'] or (sinks['stderr'].startswith('socket:[') and
            sinks['nonblocking'] and any(fd > 2 for fd in sinks['writable_null_fds']))
    check_wire(result['answers'])
    assert result['ready_after']['ready'] and result['drain']['kernel_echild']
    ledger = result['ledger']
    assert ledger['desired'] == 'STOPPED' and not any(ledger['active'].values())
    assert set(ledger['generations'].values()) == {1} and not any(ledger['attempts'].values()) and ledger['quarantine'] is None
    samples = load('nvml.json.gz')
    verify_lease_samples(load('lease.json'), samples)
    model, _ = roles['model_pid']
    assert model in {pid for s in samples for pid in s['pids']}
    events = load('events.json.gz')
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED'
    assert all(not e['conflicts'] and e['unreadable_processes'] == 0 for e in events if 'conflicts' in e)
    return len(samples)


def check_tests():
    distinct = set()
    for name, count in (('cpu.log.gz', 91), ('standalone.log.gz', 65), ('host.log', 24)):
        log = raw(name).decode()
        assert re.search(rf'^Ran {count} tests in .*?\n\s*OK\s*\Z', log, re.M)
        cases = set(re.findall(r'^test_\w+ \(([^)]+)\) .*? ok$', log, re.M))
        assert len(cases) == count
        distinct.update(cases)
    assert len(distinct) == 133
    return len(distinct)


if __name__ == '__main__':
    sources = check_sources_and_host()
    check_kernel()
    samples = check_device(sources)
    print(f'{check_tests()} distinct tests, two real replies on one generation, {samples} NVML samples')
