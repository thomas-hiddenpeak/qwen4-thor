"""Check terminal ordering, public snapshots and SDK callbacks against captured HTTP."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = {
    'run_failed': ('failed', 'run_failed', 'failed'),
    'run_cancelled': ('cancelled', 'run_cancelled', 'cancelled'),
    'content_filter': ('incomplete', 'content_filter', 'cancelled'),
    'completed': ('completed', None, 'completed'),
    'max_tokens': ('incomplete', 'max_tokens', 'cancelled'),
    'cancelled': ('cancelled', None, None),
    'device_cancelled': ('cancelled', 'run_cancelled', 'cancelled'),
}
FAILURES = {
    'server_error': 'server_error', 'rate_limit_exceeded': 'rate_limit_exceeded',
    'client_rpm_exhausted': 'rate_limit_exceeded', 'client_tpm_exhausted': 'rate_limit_exceeded',
    'context_length_exceeded': 'invalid_prompt', 'invalid_prompt': 'invalid_prompt',
    'storage_unavailable': 'server_error',
}


def read(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def events(wire):
    blocks = wire.replace('\r\n', '\n').strip().split('\n\n')
    assert blocks.pop().splitlines() == ['event: done', 'data: [DONE]']
    result = []
    for block in blocks:
        if block.startswith(':'):
            continue
        kind, data = block.splitlines()
        assert kind.startswith('event: ') and data.startswith('data: ')
        result.append((kind[7:], json.loads(data[6:])))
    return result


def captures(name):
    result = {}
    for line in gzip.decompress((HERE / name).read_bytes()).splitlines():
        row = json.loads(line)
        records = [m for m in row['messages']['data'] if m['role'] == 'assistant']
        result.setdefault(row['case'], dict(
            sse=row['wire'].split('\r\n\r\n', 1)[1], run=row['run'],
            message=records[0] if records else None))
    return result


def check_case(name, row):
    run = row['run']
    message = row['message']
    frames = events(row['sse'])
    names = [kind for kind, _ in frames]
    state, reason, step_state = CASES.get(name, CASES['run_failed'])
    assert run['status'] == state and frames[-1] == ('thread.run.' + state, run)
    if state == 'incomplete':
        assert run['incomplete_details'] == ({} if reason == 'content_filter' else
                                             {'reason': 'max_completion_tokens'})
    else:
        assert run['incomplete_details'] is None
    if not step_state:
        assert message is None and not any(n.startswith('thread.message.') for n in names)
        return len(frames)
    status = 'incomplete' if reason else 'completed'
    end = 'thread.message.' + status
    assert names[-3:] == [end, 'thread.run.step.' + step_state, 'thread.run.' + state]
    assert names.count(end) == names.count('thread.message.created') == names.count('thread.message.in_progress') == 1
    assert 'thread.message.delta' in names and frames[-3][1] == message
    assert frames[-2][1]['step_details']['message_creation']['message_id'] == message['id']
    assert message['status'] == status and message['run_id'] == run['id'] and message['thread_id'] == run['thread_id']
    assert message['incomplete_details'] == ({'reason': reason} if reason else None)
    assert message['incomplete_at' if reason else 'completed_at'] > 0
    if 'step' in row:
        run_code = FAILURES[name.removeprefix('error_')]
        step_code = 'rate_limit_exceeded' if run_code == 'rate_limit_exceeded' else 'server_error'
        assert row['step'] == frames[-2][1]
        assert run['last_error'] == {'code': run_code, 'message': 'Worker stopped'}
        assert row['step']['last_error'] == {'code': step_code, 'message': 'Worker stopped'}
        assert all(data['last_error'] is None for kind, data in frames
                   if kind in ('thread.run.step.created', 'thread.run.step.in_progress'))
    return len(frames)


def check(schema=None):
    before = captures('before.jsonl.gz')
    for name in ('run_failed', 'run_cancelled'):
        assert 'thread.message.incomplete' not in [n for n, _ in events(before[name]['sse'])]
    assert before['run_failed']['message']['incomplete_details'] == {'reason': 'max_tokens'}
    assert before['run_cancelled']['message']['status'] == 'in_progress'
    assert before['content_filter']['message']['incomplete_details'] == {'reason': 'max_tokens'}
    assert before['content_filter']['run']['incomplete_details'] == {'reason': 'max_completion_tokens'}
    assert '9 tests, 5 passed, 4 failed, 0 skipped' in (HERE / 'before.txt').read_text()
    assert '11 tests, 11 passed, 0 failed, 0 skipped' in (HERE / 'after.txt').read_text()
    assert '1 tests, 0 passed, 1 failed' in (HERE / 'step-before.txt').read_text()
    assert '12 tests, 12 passed, 0 failed, 0 skipped' in (HERE / 'qualified.txt').read_text()
    assert '2 tests, 2 passed, 0 failed, 0 skipped' in (HERE / 'responses.txt').read_text()
    assert read('step-before.json')['step']['last_error'] is None

    first, live = read('first-execution.json'), read('execution.json')
    assert first['status'] == 'INCOMPLETE' and read('first-lease.json')['status'] == 'COMMAND_FAILED'
    first_frames = events(gzip.decompress((HERE / 'first-live.sse.gz').read_bytes()).decode())
    assert first_frames[-1][0] == 'thread.run.completed'
    original_parts = [d['delta']['content'][0] for n, d in first_frames if n == 'thread.message.delta']
    assert original_parts and all(p['type'] == 'refusal' for p in original_parts)
    lease = read('lease.json')
    assert live['status'] == 'PASSED' and lease['status'] == 'COMPLETED'
    assert lease['child_returncode'] == 0 and lease['compute_backend'] == 'nvml'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries'] > 0
    final = read('qualified-host.json')
    assert final['arch'] == 'aarch64' and 'Thor' in final['model']
    assert final['gpu_tested_engine'] == live['engine'] != final['final_engine']
    assert len(final['native_contracts']) == 12 and len(final['responses_contracts']) == 2
    for execution in (first, live):
        assert execution['starts'] == 1 and execution['ports_free'] and execution['exit_code'] == 0
        assert execution['before'] == execution['after'] == live['before']
        assert execution['engine'] == live['engine'] != live['before']['hashes']['build/q4t']
    assert live['before']['desired'] == 'STOPPED' and live['before']['publication'] == 772
    wire = read('http.json.gz')
    biz = live['business']
    assert len(wire) == len(biz['requests']) == 9
    for label, raw in wire.items():
        assert hashlib.sha256(raw.encode()).hexdigest() == biz['requests'][label]['sha256']
        assert biz['requests'][label]['status'] == (404 if label == 'foreign' else 200)
    run, message, step = (json.loads(wire[key]) for key in ('run', 'message', 'step'))
    assert json.loads(wire['cancel']) == run and json.loads(wire['list'])['data'] == [message]
    assert run['id'] == biz['run'] and step['run_id'] == run['id'] and step == events(wire['live'])[-2][1]
    assert json.loads(wire['chat'])['choices'][0]['message']['content'].strip() == biz['answer'] == '42'
    cases = captures('after.jsonl.gz')
    cases['device_cancelled'] = dict(sse=wire['live'], run=run, message=message)
    assert set(cases) == set(CASES)
    errors = [json.loads(line) for line in gzip.decompress((HERE / 'step-errors.jsonl.gz').read_bytes()).splitlines()]
    assert len(errors) == len(FAILURES) and {r['native'] for r in errors} == set(FAILURES)
    for r in errors:
        sse = r['wire'].split('\r\n\r\n', 1)[1]
        cases['error_' + r['native']] = dict(sse=sse, run=r['run'], step=r['step'], message=events(sse)[-3][1])
    assert cases == read('sdk-inputs.json.gz')
    sizes = {name: check_case(name, row) for name, row in cases.items()}
    clients = read('clients.json')
    assert set(clients) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                            'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for client, result in clients.items():
        assert client.endswith('-' + result['version']) and set(result['cases']) == set(cases)
        for name, case in result['cases'].items():
            msg = cases[name]['message']
            status = None if not msg else 'in_progress' if client == 'node-6.34.0' else msg['status']
            expected = dict(frames=sizes[name], done=int(bool(msg)), snapshot=status)
            if 'step' in cases[name]:
                expected['step_code'] = cases[name]['step']['last_error']['code']
            assert case == expected
    release = read('release-inputs.json')['roles']
    assert release['primary']['changed'] == release['fallback']['changed']
    assert len(release['primary']['changed']) == 7 and release['primary']['other_differences'] == {}
    assert len(release['fallback']['other_differences']) == 3
    if schema:
        raw = schema.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == '718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057'
        defs = json.loads(raw)['components']['schemas']
        rd = defs['RunObject']['properties']['incomplete_details']
        assert 'reason' not in rd.get('required', []) and set(rd['properties']['reason']['enum']) == {
            'max_completion_tokens', 'max_prompt_tokens'}
        md = defs['MessageObject']['properties']['incomplete_details']['anyOf'][0]
        assert md['required'] == ['reason'] and set(md['properties']['reason']['enum']) == {
            'content_filter', 'max_tokens', 'run_failed', 'run_cancelled', 'run_expired'}
        assert set(defs['RunObject']['properties']['last_error']['properties']['code']['enum']) == {
            'server_error', 'rate_limit_exceeded', 'invalid_prompt'}
        assert set(defs['RunStepObject']['properties']['last_error']['anyOf'][0]['properties']['code']['enum']) == {
            'server_error', 'rate_limit_exceeded'}
    print('Verified prior failures, 12 focused contracts, recorded GPU cancellation and six SDK readers.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--schema', type=Path)
    check(parser.parse_args().schema)
