"""Recheck the synthetic wire observations and the isolated Thor stage offline."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELD = 'input_transformations'


def read(name):
    return json.loads((ROOT / (name + '.json')).read_bytes())


def check_lease(info, failed=False):
    assert info['compute_backend'] == 'nvml'
    assert info['status'] == ('COMMAND_FAILED' if failed else 'COMPLETED')
    assert info['child_returncode'] == int(failed)
    worker = info['nvml_session']
    assert worker['status'] == 'OK' and worker['worker_reaped'] is True
    assert worker['completed_queries'] == worker['queries'] > 0
    assert worker['worker_returncode'] == 0

def tests():
    rows = read('tests')
    for tag in ('red', 'prefix', 'green', 'replay-red', 'sdk'):
        check_lease(rows['stages'][tag], tag in ('prefix', 'replay-red'))
    assert FIELD in rows['schema_reproduction']
    assert sum(x.endswith(' ... ok') for x in rows['contracts']) == 13
    assert rows['contracts'][-1] == 'OK'
    assert rows['projections'] == ['original 13 response', 'beta 31 agent_response',
                                   'follow 31 response', 'retain 13 agent_response']
    output = rows['output']
    assert output['native'][-1] == '40 tests, 40 passed, 0 failed, 0 skipped'
    passed = {x[7:] for x in output['native'] if x.startswith('[PASS] ')}
    assert len(passed) == 40
    for tag, case in [('before', 'background_turn_receipt_follows_model_and_queue'),
                      ('prefix', 'turn_receipt_omits_private_restored_prefix'),
                      ('replay-red', 'replay_binds_turn_receipt_before_cursor')]:
        assert '[FAIL] responses_' + case in output[tag]
        assert 'responses_' + case in passed
    assert 'responses_background_turn_receipt_recovery_checks_provenance' in passed
    assert 'responses_background_turn_receipt_only_for_actual_removals' in passed


def check_device():
    first, final = read('first'), read('lease')
    for key in ('source', 'base'):
        assert first[key] == final[key] and re.fullmatch('[a-f0-9]{40}', first[key])
    for key in ('binary_sha256', 'protocol'):
        assert first['summary'][key] == final['summary'][key]
        assert re.fullmatch('[a-f0-9]{64}', first['summary'][key])
    assert first['summary']['invalid'] == [[400, FIELD]] and first['failure']
    assert final['summary']['ready'] and final['limits']['creates'] == 1
    for row, initial in ((first, True), (final, False)):
        check_lease(row, initial)
        assert row['inherited'] and row['arch'] == 'aarch64' and 'Thor' in row['model']
        run = row['summary']
        assert run['starts'] == 1 and run['seconds'] < 600
        assert run['exit'] == 0 and run['ports_released']
        admission = row['admission']['admission']
        assert admission['state'] == 'admitted' and admission['headroom_bytes'] == 2**31
        assert admission['estimate_bytes'] + admission['headroom_bytes'] == admission['required_bytes']
        assert admission['observed_available_bytes'] >= admission['required_bytes']
        clean = row['cleanup']
        assert clean['event'] == 'server_destroyed' and not clean['poisoned']
        assert 0 < clean['peak_bytes'] <= clean['limit_bytes']
        assert not any(clean[k] for k in ('charged_bytes', 'live_bytes', 'pending_bytes',
                                          'unknown_bytes', 'entries', 'contract_failures'))
    return first['admitted'], final['admitted']


def resource(value, stored, expected):
    assert stored['id'] == value['id'] and value['object'] == 'response'
    if expected:
        assert value[FIELD] == expected
    else:
        assert FIELD not in value
    assert 'private synthetic' not in json.dumps(value)
    if value['status'] == 'completed':
        assert value['output'] == stored['output']


def stream(events, stored, expected):
    assert [e['sequence_number'] for e in events] == list(range(10))
    resources = [e for e in events if 'response' in e]
    assert [e['type'] for e in resources] == [
        'response.created', 'response.in_progress', 'response.completed']
    for event in resources:
        resource(event['response'], stored, expected)
    assert events[-1]['response']['status'] == 'completed'


def projections():
    first, last = check_device()
    results = read('http')
    assert results['invalid']['error']['param'] == FIELD
    rows = results['cases']
    original = rows['original']
    follow = rows['follow']
    assert follow['request']['previous_response_id'] == original['stored']['id']
    assert results['first_follow'] == follow['stored']
    assert results['first_items'] == follow['inputs']
    inputs = follow['inputs']['data']
    assert len(inputs) == 8 and inputs[2:] == original['inputs']['data']
    assert inputs[1] == original['stored']['output'][0]
    assert inputs[0]['content'][0]['text'] == follow['request']['input']
    assert len(first) == 3 and len(last) == 1
    ids = set()
    for name, beta, live, answer in [('original', False, False, 42), ('beta', True, True, 18),
                                     ('follow', False, True, 29), ('retain', True, False, 34)]:
        row = rows[name]
        saved, request = row['stored'], row['request']
        assert request['stream'] == live and row['beta'] == beta and FIELD not in request
        assert row['route'] == '/v1/responses' + ('?beta=true' if beta else '')
        assert saved['status'] == 'completed' and saved['usage']['output_tokens'] > 0
        assert saved['output'][0]['content'][0]['text'].strip() == str(answer)
        ids.add(saved['id'])
        admissions = last if name == 'retain' else first
        assert sum(' id=' + saved['id'] + ' ' in line for line in admissions) == 1
        mode = 'all_turns' if name == 'retain' else 'current_turn'
        assert request['reasoning']['context'] == mode
        source = original if name == 'follow' else row
        history = source['request']['input']
        assert len(source['inputs']['data']) == len(history) == 6
        sources = [x['id'] for x in history if x.get('type') == 'reasoning'
                   and (x.get('content') or x.get('summary'))]
        assert sources == ['rs_' + ('original' if name == 'follow' else name) + c for c in 'za']
        expected = [] if mode == 'all_turns' else [
            dict(id=i, action='removed', reason='turn_boundary', type='reasoning') for i in sources]
        assert expected == row['expected']
        resource(saved, saved, expected)
        stream(row['replay'], saved, expected)
        if live:
            stream(row['events'], saved, expected)
            stream(row['lookup'], saved, expected)
        else:
            resource(row['json'], saved, expected)
            resource(row['lookup'], saved, expected)
    assert len(ids) == 4


def sdk():
    modes = {'python-3.55.1': 'InputTransformation', 'node-6.34.0': 'object',
             'node-7.47.0': 'object', **{'python-' + v: 'dict' for v in ('2.8.1', '2.33.0', '3.42.1')}}
    data = read('wire')
    assert len(data) == len(modes) and {r['sdk'] for r in data} == set(modes)
    for row in data:
        mode = modes[row['sdk']]
        assert row['observed'] == [[name, 'absent' if name == 'retain' else mode, 10, 3]
                                   for name in ('original', 'beta', 'follow', 'retain')]


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    tests()
    projections()
    sdk()
    print('Verified turn receipts, recovery, four Thor results and six SDK readers')
