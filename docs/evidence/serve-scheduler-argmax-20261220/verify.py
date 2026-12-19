"""Recheck the recorded allocation and TLS controls without using a GPU or network."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent / 'serve-history-attachments-20261220'


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def check_links(old):
    before, after = old['native'], read(HERE / 'native.json')
    assert [after['prior' + k] for k in ('', '_server', '_protocol')] == [
        before[k] for k in ('engine', 'server', 'protocol')]
    assert digest(old['sources'].encode()) == before['source_manifest']
    raw = gzip.decompress((HERE / 'sources.json.gz').read_bytes())
    assert digest(raw) == after['source_manifest']
    a, b = json.loads(old['sources']), json.loads(raw)
    assert a.keys() == b.keys() and len(b) == after['sources'] == 1157
    assert {k: [a[k], v] for k, v in b.items() if a[k] != v} == after['changed']
    assert set(after['changed']) == {'src/model/model_head.cu', 'include/q4t/model/model_head.h',
                                     'src/server/chat_scheduler.cpp'}
    for k, (prev, now) in after['changed'].items():
        assert now == digest((ROOT / k).read_bytes()) and prev != now
    entry = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert len(after['objects']) == 68
    assert after['retained'] == {**before['retained'], **after['libraries'], entry: after['objects'][entry]}
    assert after['server'] == after['libraries']['libq4t_server.a']
    assert after['engine'] != before['engine'] and after['protocol'] != before['protocol']
    for name, build in [('prior', before), ('candidate', after), ('units', after)]:
        link = read(HERE / (name + '-link.json'))
        assert link['engine'] == build['engine'] and link['manifest'] == build['source_manifest']
        for key, value in link['inputs'].items():
            assert digest(((ROOT if '/' in key else HERE) / key).read_bytes()) == value
        for key in after['libraries']:
            expected = build['server'] if key == 'libq4t_server.a' else build['retained'][key]
            assert link['linked'][key] == expected
    for key, text in read(HERE / 'drivers.json.gz').items():
        compile(text, key, 'exec')
    return after


def check_probes(obs):
    for mode, name in [('bounds', 'workspace_bounds'), ('device', 'borrowed_workspace')]:
        assert obs[mode].splitlines() == ['[PASS] model_head_argmax_' + name,
                                         '1 tests, 1 passed, 0 failed, 0 skipped']
    audit = obs['audit']
    assert audit['inventory_current'] and not audit['errors']
    assert (audit['reviewed_source_anchors'], audit['mutation_checks']) == (1460, 41)
    assert len(obs['probes']) == 6
    for reject in range(3):
        prior = obs['probes']['prior-' + str(reject)]
        new = obs['probes']['candidate-' + str(reject)]
        alloc = [r for r in prior if 'allocation' in r]
        assert alloc == [dict(allocation=i, bytes=size, denied=i == reject)
                         for i, size in enumerate([993280] * (2 + reject) + [997160] * 2, 1)]
        steps = [r for r in prior if 'step' in r]
        assert len(prior) == len(steps) + len(alloc) + 1 and len(steps) == 4
        first = [(2, 0, 1986560), (1, 0, 0), (2, 0, 993280)][reject]
        retry = (2 + reject, int(reject == 2), 1986560)
        grown = (4 + reject, retry[1] + 2, 1994320)
        for i, n in enumerate([1, 1, 257, 1]):
            attempts, frees, live = [first, retry, grown, grown][i]
            assert steps[i] == dict(step=i+1, rows=n, success=i != 0 or reject == 0,
                                    attempts=attempts, frees=frees, live=live)
            assert new[i] == dict(step=i+1, rows=n, success=True, attempts=0, frees=0, live=0)
        assert prior[-1] == {'probe_cleanup': True}
        assert new[4:] == [{'graph_replays': 2}, {'probe_cleanup': True}]


def ledger(lines):
    row, = [json.loads(s[s.index('{'):]) for s in lines if 'server_destroyed' in s]
    assert row['enabled'] and not row['poisoned'] and row['peak_bytes'] > 0
    assert row['scope'] == 'process_requested_cuda_bytes' and not row['physical_ram_limit']
    assert not any(row[k] for k in ('unknown_bytes', 'pending_bytes', 'byte_rejections',
                                    'entry_rejections', 'stream_rejections', 'contract_failures',
                                    'backend_failures'))
    return row['entries'], row['live_bytes'], row['charged_bytes']


def answer(name, row):
    usage = row['usage']
    if name == 'chat-user':
        choice, = row['choices']
        assert choice['finish_reason'] == 'stop'
        return [choice['message']['content'], usage['prompt_tokens'], usage['completion_tokens']]
    assert row['status'] == 'completed'
    text = ''.join(p['text'] for item in row['output'] if item['type'] == 'message'
                   for p in item['content'] if p['type'] == 'output_text')
    return [text, usage['input_tokens'], usage['output_tokens']]


def check_http(obs, build):
    r = obs['result']
    ref = read(PREV / 'device.json.gz')
    earlier = read(PREV / 'review.json.gz')['device']
    assert r['engine'] == build['engine'] and r['protocol'] == build['protocol']
    assert r['ingress'] == ref['ingress']['binary'] and len(ref['ingress']['objects']) == 22
    assert r['runtime'] == dict(mtp_enabled=False, media_enabled=True)
    assert r['registered_revision'] == 794 and r['starts'] == 1 and r['model_exit'] == 0
    assert r['ports_free'] and r['protected_unchanged'] and len(r['protected']) == 13
    business = r['business']
    assert r['pid'] == business['model_pid'] and r['private_records'] > 0
    assert r['status'] == business['status'] == 'PASS' and not business['errors']
    assert len(business['requests']) == len(obs['messages']) == 4
    ends = [s for s in obs['model'] if 'event=end ' in s]
    assert len(ends) == 3 and any('shutdown complete (0 in-flight remaining)' in s for s in obs['model'])
    assert ledger(obs['model']) == (0, 0, 0)
    for prior in (earlier, ref['verified']):
        assert ledger(prior['model']) == (2, 1986560, 1986560)
    saved = None
    for i, call in enumerate(business['requests']):
        name = call['name']
        assert name == ['original', 'swap-user', 'chat-user', 'read-back'][i]
        assert call['actual'] == call['expected'] == 200
        assert call['owner'] == ('beta' if i == 2 else 'alpha')
        request, raw = obs['messages'][name]
        assert digest(request.encode()) == call['request'] and digest(raw.encode()) == call['reply']
        result = json.loads(raw)
        if i == 3:
            assert not request and call['method'] == 'GET'
            assert call['path'] == '/v1/responses/' + saved['id']
            assert result['id'] == saved['id'] and result['output'] == saved['output']
            continue
        assert call['method'] == 'POST'
        assert call['path'] == ('/v1/chat/completions' if i == 2 else '/v1/responses')
        src = (earlier if not i else ref['verified'])['messages'][name]
        assert json.loads(request) == json.loads(src[0]) and json.loads(request)['temperature'] == 0
        actual = answer(name, result)
        assert actual == answer(name, json.loads(src[1])) == business['answers'][name]
        assert actual == [['Green', 276, 2], ['Blue', 265, 2], ['Green', 256, 2]][i]
        assert 'id=' + result['id'] + ' ' in ends[i] and 'released=1 outcome=success' in ends[i]
        assert int(re.search(r'scheduler_waits=(\d+)', ends[i])[1]) > 0
        if not i:
            saved = result


def check_lease(obs):
    lease = read(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    session = lease['nvml_session']
    assert session['status'] == session['shutdown']['status'] == 'OK' and session['worker_reaped']
    queries = obs['queries']
    assert session['queries'] == session['completed_queries'] == len(queries) == 37
    assert all(q['status'] == 'OK' and q['worker_pid'] == session['worker_pid'] for q in queries)
    assert any(obs['result']['pid'] in q['pids'] for q in queries) and queries[-1]['pids'] == []
    events = obs['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 300
    checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(checks) == 37 and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    data = read(HERE / 'observations.json.gz')
    candidate = check_links(read(PREV / 'expansion.json.gz'))
    check_probes(data)
    check_http(data, candidate)
    check_lease(data)
    print('PASS Thor argmax workspace, 6 allocation probes, 6 graph replays, 3 answers and readback, zero residuals')
