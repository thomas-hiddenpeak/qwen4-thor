"""Validate the actual live event, intermediate GET, cancel, reconnect, next turn and explicit retry."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def events(raw):
    return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith('data: {')]


def only(response, kind):
    item, = (row for row in response['output'] if row['type'] == kind)
    return item


def main():
    run = read('execution.json')
    source = read('source.json')
    assert run['status'] == 'PASSED' and run['starts'] == 1 and run['exit_code'] == 0 and run['ports_free']
    assert run['before'] == run['after'] and run['after']['desired'] == 'STOPPED'
    assert run['after']['publication'] == 768 and len(run['after']['hashes']) == 6
    assert run['protocol_sources'] == 1148 and run['engine'] == source['engine'] and run['protocol'] == source['protocol']
    assert source['baseline_binary'] != run['engine'] and source['first_attempt']['starts'] == 0
    assert source['first_attempt']['requests'] == 0 and source['first_attempt']['lease_state'] == 'COMMAND_FAILED'
    lease = read('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child']
    assert lease['nvml_session']['worker_reaped'] and 0 < source['lease']['seconds'] < 480
    old = (HERE / 'initial-regression.txt').read_text()
    assert 'CHECK failed: observed_running' in old and '0 passed, 1 failed' in old
    cases = (HERE / 'cpu.txt').read_text().splitlines()
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in cases and sum(c.startswith('[PASS]') for c in cases) == 10
    biz = run['business']
    times = biz['observed_us']
    assert 0 < times['interpreting'] < times['running_read'] < times['cancelled']
    wire = json.loads(gzip.decompress((HERE / 'wire.json.gz').read_bytes()))
    expected = {'live', 'running', 'cancel', 'replay', 'empty', 'foreign', 'next', 'retry', 'committed', 'content', 'original'}
    assert set(wire) == expected == {r['name'] for r in biz['requests']} and len(biz['requests']) == len(expected)
    for r in biz['requests']:
        assert r['status'] == (404 if r['name'] == 'foreign' else 200)
        assert hashlib.sha256(wire[r['name']].encode()).hexdigest() == r['sha256']
    decoded = {k: json.loads(wire[k]) for k in expected - {'live', 'replay', 'content'}}
    live = events(wire['live'])
    assert [ev['sequence_number'] for ev in live] == list(range(biz['frames']))
    assert live[0]['response']['id'] == biz['response']
    cursor = biz['cursor']
    interpreting, = (ev for ev in live if ev['type'] == 'response.code_interpreter_call.interpreting')
    assert interpreting['sequence_number'] == cursor + 1 and interpreting['item_id'] == biz['child']
    assert not any(ev['type'] == 'response.code_interpreter_call.completed' for ev in live)
    assert events(wire['replay']) == live[cursor + 1:]
    for name, parent_status, child_status in [('running', 'in_progress', 'interpreting'),
                                              ('cancel', 'cancelled', 'incomplete'), ('original', 'cancelled', 'incomplete')]:
        response = decoded[name]
        child = only(response, 'code_interpreter_call')
        assert response['id'] == biz['response'] and response['status'] == parent_status
        assert child['id'] == biz['child'] and child['container_id'] == biz['container']
        assert child['status'] == child_status and child['outputs'] is None
        assert child['code'] == only(decoded['retry'], 'code_interpreter_call')['code']
    assert decoded['cancel'] == decoded['original'] and decoded['empty']['data'] == []
    next_turn = decoded['next']
    assert next_turn['previous_response_id'] == biz['response'] and next_turn['status'] == 'completed'
    assert all(v['type'] in {'reasoning', 'message'} for v in next_turn['output'])
    assert only(next_turn, 'message')['content'][0]['text'].strip() == '42'
    retry = decoded['retry']
    child = only(retry, 'code_interpreter_call')
    assert retry['id'] == biz['retry'] != biz['response'] and retry['status'] == 'completed'
    assert (child['id'], child['container_id'], child['status']) == (biz['child'], biz['container'], 'completed')
    assert child['outputs'][0]['logs'].strip() == only(retry, 'program_output')['result'] == wire['content'] == 'X'
    file, = decoded['committed']['data']
    assert file['path'] == '/mnt/data/runs.txt'
    sdks = read('sdk.json')
    assert set(sdks) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for key, sdk in sdks.items():
        assert key.endswith('-' + sdk['version']) and sdk['response'] == biz['response'] and sdk['child'] == biz['child']
        assert sdk['cursor'] == cursor and sdk['replay_frames'] == len(live) - cursor - 1
    print('Verified live progress, cancellation, frozen response, explicit retry, next turn and six SDK readers.')


if __name__ == '__main__':
    main()
