"""Check the captured native Run, sampler, durable readback and client evidence."""
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = '718389d43b97973b8687134f17e5d4c502660538cb8207bf0617288f20819057'
FIELDS = {'temperature': 2, 'top_p': 1}
CASES = {'default', 'null_default', 'inherit', 'inherit_null', 'inherit_zero',
         'override_temperature', 'override_top_p', 'maxima', 'rounded_inside',
         'temperature_string', 'top_p_boolean', 'temperature_negative',
         'top_p_negative', 'temperature_above', 'top_p_above',
         'temperature_rounded_outside', 'top_p_rounded_outside'}


def load(name):
    return json.loads((HERE / name).read_bytes(), parse_float=Decimal)


def rows(name):
    return [json.loads(line, parse_float=Decimal)
            for line in (HERE / name).read_bytes().splitlines()]


def main(schema=None):
    checks = Counter()
    validators = {}
    if schema:
        from jsonschema import Draft202012Validator
        data = schema.read_bytes()
        assert sha256(data).hexdigest() == PIN
        components = json.loads(data)['components']

    def contract(name, body, valid=True):
        if schema:
            if name not in validators:
                validators[name] = Draft202012Validator({
                    '$ref': '#/components/schemas/' + name, 'components': components})
            assert validators[name].is_valid(body) == valid, (name, body)
            checks[name] += 1

    source = load('host.json')
    assert source['arch'] == 'aarch64' and 'Thor' in source['model']
    assert source['model_starts'] == source['device_registrations'] == 0
    assert source['revision'] == 772 and source['desired'] == 'STOPPED'
    before, fixed = [(HERE / f).read_text() for f in ('before.txt', 'focused.txt')]
    assert '10 tests, 8 passed, 2 failed, 0 skipped' in before
    assert '[FAIL] assistant_sampling_rejects_out_of_range_defaults_before_saving' in before
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in fixed
    assert set(source['tests']) == {s[7:] for s in fixed.splitlines() if s.startswith('[PASS] ')}

    for name, status in [('before-writes.jsonl', 200), ('assistant-writes.jsonl', 400)]:
        attempts = rows(name)
        assert len(attempts) == 2 and {x['field'] for x in attempts} == FIELDS.keys()
        for attempt in attempts:
            field, body = attempt['field'], attempt['request']
            assert body[field] > FIELDS[field] and float(body[field]) == FIELDS[field]
            contract('CreateAssistantRequest', body, False)
            contract('ModifyAssistantRequest', {field: body[field]}, False)
            for op in ('create', 'update'):
                assert attempt[op + '_status'] == status
                if status == 400:
                    assert attempt[op] == {'param': field}
                else:
                    assert attempt[op][field] == body[field]

    old_threads = {r['raw']: r for r in rows('before-thread-bodies.jsonl')}
    threads = rows('thread-bodies.jsonl')
    assert len(threads) == len(old_threads) == 12
    expected_bodies = {'', '{}', '{"metadata":null}', 'null', '  null\n', '[]', 'false',
                       '42', '""', '  ', '{', '{"messages":{}}'}
    assert old_threads.keys() == {r['raw'] for r in threads} == expected_bodies
    for row in threads:
        raw = row['raw']
        if raw == '':
            if schema:
                op = json.loads(data)['paths']['/threads']['post']['requestBody']
                assert not op.get('required', False)
            valid = True
        else:
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                valid = False
            else:
                valid = isinstance(body, dict) and 'messages' not in body
                contract('CreateThreadRequest', body, valid)
        assert row['status'] == (200 if valid else 400)
        assert row['after'] - row['before'] == int(valid)
        if valid:
            contract('ThreadObject', row['reply'])
        else:
            assert row['reply']['param'] == ('messages' if 'messages' in raw else 'body')
        if raw.strip() == 'null':
            assert old_threads[raw]['status'] == 200
            assert old_threads[raw]['after'] - old_threads[raw]['before'] == 1
    empty_sdk = load('default-thread-clients.json')
    assert {r['sdk'] for r in empty_sdk} == {'2.8.1', '2.33.0', '3.42.1', '3.55.1', '6.34.0', '7.47.0'}
    assert all(r['body'] == '{}' and r['content_type'] == 'application/json' for r in empty_sdk)

    cases = rows('run-sampling.jsonl')
    assert len(cases) == len(CASES) * 2
    assert {(r['entry'], r['case']) for r in cases} == {
        (entry, case) for case in CASES for entry in ('combined', 'existing')}
    for row in cases:
        body, stored = row['request'], row['assistant']
        combined = row['entry'] == 'combined'
        assert (row['path'] == '/v1/threads/runs' if combined else
                row['path'].startswith('/v1/threads/thread_') and row['path'].endswith('/runs'))
        errors = [f for f, maximum in FIELDS.items() if body.get(f) is not None
                  and (type(body[f]) not in (int, Decimal) or not 0 <= body[f] <= maximum)]
        contract('CreateAssistantRequest', stored)
        contract('CreateThreadAndRunRequest' if combined else 'CreateRunRequest',
                 body, not errors)
        if errors:
            assert row['status'] == 400 and row['result']['error']['param'] == errors[0]
            assert row['calls'] == 0 and 'read' not in row
            continue
        assert row['status'] == 200 and row['calls'] == 1
        first, last = row['result'], row['read']
        contract('RunObject', first)
        contract('RunObject', last)
        assert first['status'] == 'queued' and last['status'] == 'completed'
        assert first['id'] == last['id'] and first['thread_id'] == last['thread_id']
        assert first['assistant_id'] == last['assistant_id'] == body['assistant_id']
        for f in FIELDS:
            chosen = next((obj[f] for obj in (body, stored) if obj.get(f) is not None), 1)
            assert first[f] == last[f] == chosen
            assert float(row['worker_' + f]) == float(chosen)

    tool = load('tool-sampling.jsonl')
    assert tool['assistant_edit']['temperature'] == 2 and tool['assistant_edit']['top_p'] == 0
    contract('AssistantObject', tool['assistant_edit'])
    for stage, state in [('queued', 'queued'), ('action', 'requires_action'),
                         ('submitted', 'queued'), ('read', 'completed')]:
        run = tool[stage]
        contract('RunObject', run)
        assert run['status'] == state and run['id'] == tool['queued']['id']
        assert run['temperature'] == 0 and run['top_p'] == Decimal('0.75')
    call, = tool['action']['required_action']['submit_tool_outputs']['tool_calls']
    assert call['id'] == 'call_sampling' and call['function']['name'] == 'project_record'
    clients = load('clients.json')
    assert (clients['python'], clients['node']) == ('3.55.1', '7.47.0')
    assert clients['requests_per_sdk'] == 13 and clients['rejected_per_sdk'] == 2
    assert Counter(clients['operations']) == {'thread': 1, 'existing': 5, 'combined': 5, 'submit': 1, 'retrieve': 1}
    print('34 native create requests, 18 completed Runs, 4 registry rejections, '
          'legacy repair, tool submission, 12 thread bodies and 26 SDK replay requests verified.')
    if schema:
        print('Official snapshot validation:', dict(checks))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema', type=Path)
    main(parser.parse_args().schema)
