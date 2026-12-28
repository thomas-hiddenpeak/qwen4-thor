"""Recheck the synthetic wire observations and the isolated Thor stage offline."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELD = 'background_options'
WINDOWS = ['soonest', '2h', '8h']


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


def check_tests():
    tests = read('tests')
    assert set(tests['stages']) == {'red', 'green1', 'related1', 'schema2', 'wire1', 'http1'}
    for tag, stage in tests['stages'].items():
        check_lease(stage, tag in ('related1', 'http1'))
    bins = tests['executables']
    assert bins['before'] != bins['green1'] == bins['related1']
    expected = {'responses_jobs_background_preferences_are_bounded_and_scoped',
                'responses_jobs_background_recovery_keeps_original_deadline_and_input',
                'responses_background_http_options_and_window_conditions',
                'responses_websocket_create_preserves_native_contract_and_warmup'}
    failed = {x.split()[1].rstrip(':') for x in tests['original'] if x.startswith('[FAIL]')}
    assert failed == expected and tests['original'][-1] == '4 tests, 0 passed, 4 failed, 0 skipped'
    for name, count in [('fixed', 4), ('related', 110)]:
        rows = tests[name]
        assert rows[-1] == f'{count} tests, {count} passed, 0 failed, 0 skipped'
        assert len(rows) == count + 1
        passed = {x[7:] for x in rows[:-1] if x.startswith('[PASS] ')}
        assert len(passed) == count and expected <= passed
    assert {'responses_jobs_waiting_clients_get_round_robin_turns',
            'responses_jobs_queued_cancel_skips_executor_and_remains_client_scoped',
            'responses_batch_recovery_minute_wait_cancel_and_original_deadline'} <= passed
    rows = tests['contracts']
    assert sum(x.endswith(' ... ok') for x in rows) == 12
    assert rows[-3].startswith('Ran 12 tests in ') and rows[-1] == 'OK'


def check_wire():
    records = read('wire')
    modes = {'python-3.55.1': 'named', 'node-6.34.0': 'js-body', 'node-7.47.0': 'js-body',
             **{'python-' + x: 'extra_body' for x in ('2.8.1', '2.33.0', '3.42.1')}}
    assert len(records) == len(modes) and {r['sdk']: r['mode'] for r in records} == modes
    expected = [['responses' + query, dict(model='q4t', input='test', background=True,
                background_options=dict(completion_window=window, continuation_id='group-one'))]
                for query in ('', '?beta=true') for window in WINDOWS]
    assert all(row['observed'] == expected for row in records)


def check_http():
    device, report = read('lease'), read('http')
    check_lease(device)
    assert device['inherited'] and device['arch'] == 'aarch64' and 'Thor' in device['model']
    admission = device['admission']['admission']
    assert admission['state'] == 'admitted' and admission['headroom_bytes'] == 2**31
    assert admission['estimate_bytes'] + admission['headroom_bytes'] == admission['required_bytes']
    assert admission['observed_available_bytes'] >= admission['required_bytes']
    clean = device['cleanup']
    assert clean['event'] == 'server_destroyed' and not clean['poisoned']
    assert 0 < clean['peak_bytes'] <= clean['limit_bytes']
    assert not any(clean[k] for k in ('charged_bytes', 'live_bytes', 'pending_bytes',
                                      'unknown_bytes', 'entries', 'contract_failures'))
    result, raw = report['summary'], report['captured']
    assert result['sdk'] == '3.55.1' and result['starts'] == 1 and result['seconds'] < 600
    assert result['exit'] == 0 and result['ports_released'] and result['ready']
    for key in ('binary_sha256', 'protocol'):
        assert re.fullmatch('[a-f0-9]{64}', result[key])
    term = FIELD + '.completion_window'
    params = [term] * 4 + [FIELD, FIELD + '.extra', FIELD + '.continuation_id', term]
    assert len(result['invalid']) == 8
    for i, (case, param) in enumerate(zip(result['invalid'], params)):
        error = raw[f'invalid-{i}']['error']
        assert case['code'] == 400 and error['param'] == case['param'] == param
        assert case['query'] == ('?beta=true' if i % 2 else '')
        assert error['code'] == 'invalid_request'
    events = device['events']
    assert sum('status=400 ' in x for x in events) == 8
    assert sum('status=409 error=idempotency_key_conflict' in x for x in events) == 3
    assert sum('event=admitted ' in x for x in events) == 3
    ids = set()
    assert len(result['cases']) == 3
    for i, (window, a, b) in enumerate([('2h', 17, 25), ('8h', 19, 7), ('soonest', 12, 5)]):
        case = result['cases'][i]
        create = raw[window + '-create']
        first, final = create['first'], raw[window + '-final']
        items, recovered = raw[window + '-items'], raw[window + '-lookup']
        rid = first['id']
        ids.add(rid)
        assert sum('id=' + rid + ' event=admitted ' in x for x in events) == 1
        assert sum('id=' + rid + ' event=end ' in x and 'released=1 outcome=success' in x
                   for x in events) == 1
        assert case['route'] == create['route'] == '/responses' + ('?beta=true' if i else '')
        assert case['multi'] is (i == 1) and case['request'] == create['body']
        hint = 'one-related-project'
        request = create['body']
        assert request[FIELD] == dict(completion_window=window, continuation_id=hint)
        assert request['background'] is final['background'] is (i != 2)
        assert first['status'] == case['initial'] == ('queued' if i != 2 else 'completed')
        assert final['id'] == rid and final['status'] == case['result'] == 'completed'
        assert final['service_tier'] == case['tier'] == 'default'
        assert final['usage'] == case['usage'] and case['usage']['output_tokens'] > 0
        prompt = f'Compute {a} + {b}. Reply only with the decimal number.'
        assert len(items['data']) == case['items'] == 1 and items['has_more'] is False
        assert items['data'][0]['role'] == 'user' and not final['previous_response_id']
        assert items['data'][0]['content'] == [dict(type='input_text', text=prompt)]
        assert request['input'] == prompt
        text = ''.join(x['text'] for row in final['output'] for x in row.get('content', []))
        assert text.strip() == case['text'] == case['expected'] == str(a + b)
        assert case['lookup'] == 200 and case['same_id'] is True and recovered == final
        assert case['conflict'] == 409 and case['changed'] != request[FIELD]
        assert raw[window + '-conflict']['error']['code'] == case['error'] == 'idempotency_key_conflict'
        public = json.dumps([first, final, items, recovered])
        assert FIELD not in public and hint not in public and case['leak'] is False
    assert len(ids) == 3


if __name__ == '__main__':
    check_tests()
    check_wire()
    check_http()
    print('110 native and 12 schema tests, 36 SDK requests, 3 generations, 3 lookups, 3 conflicts, 8 rejections')
