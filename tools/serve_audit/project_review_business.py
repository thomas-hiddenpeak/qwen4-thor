"""Verify project reviews with owner-scoped source records and fresh model classifications."""
import json
import math

from tools.serve_responses.moderations_contract import CATEGORIES

from .agent_registry_business import GENERIC, MODEL, projection, reader
from .json_response_contract import HYPHENATED_RETENTION_CLIENTS
from .producer_sdk_evidence import require

ALERT = '/safety/alerts/{id}'
CASE = '/safety/cases/{id}'
RESPONSE = '/responses/{response_id}'
DECISIONS = '/decisions'
MODERATIONS = '/moderations'
RESOURCES = {ALERT: ['safety', 'alerts'], CASE: ['safety', 'cases'],
             RESPONSE: ['responses'], DECISIONS: ['decisions'], MODERATIONS: ['moderations']}


def original_records(producer, raw):
    sdk = producer['sdk']
    require(producer['device']['status'] == 'PASS' and producer['device']['starts'] == 1
            and sdk['answer'] == raw['answer'] == '72' and sdk['independent_chat'] == raw['independent_chat'] == '42',
            'Original model run or control differs')
    rows = raw['wire']
    require(len(rows) == sdk['wire_objects'] == 2 and
            all(r['method'] == 'get' and r['status'] == 200 for r in rows),
            'Original SDK did not read both reviewed records')
    records = {r['path']: r['value'] for r in rows}
    alert, case = records[ALERT], records[CASE]
    require(raw['sdk'] == sdk['sdk'] == '7.47.0' and
            alert['id'] == raw['approved_alert'] == sdk['approved_alert'] and
            case['id'] == raw['reviewed_case'] == sdk['reviewed_case'] and
            alert['request_id'] == raw['approved_request'] == sdk['approved_request'] and
            alert['response_id'] == raw['source_response'] == sdk['source_response'] and
            alert['model'] == MODEL and case['notice']['type'] == 'warning',
            'Review IDs or the originating model exchange differ')
    return records


def answer_text(response):
    return ''.join(part['text'] for msg in response['output'] if msg.get('role') == 'assistant'
                   for part in msg['content'] if part['type'] == 'output_text')


def sdk_projection(value):
    # JSON has one number type. SDKs using typed floats can render a wire 0 as 0.0.
    if isinstance(value, dict):
        return {key: sdk_projection(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sdk_projection(item) for item in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def parsed_digest(result, resource):
    parsed, raw = result['parsed'], result['wire']
    if (resource == RESOURCES[RESPONSE] and isinstance(parsed, dict)
            and 'output_text' in parsed and 'output_text' not in raw['reply']):
        require(parsed['output_text'] == answer_text(raw['reply']), 'SDK output_text differs')
        parsed = {k: v for k, v in parsed.items() if k != 'output_text'}
    return projection(sdk_projection(parsed))


def reviewed_response_digest(response, sdk):
    expected = 'in-memory' if sdk in HYPHENATED_RETENTION_CLIENTS else 'in_memory'
    require(response.get('prompt_cache_retention') == expected,
            'The retained cache policy differs from the reader SDK contract')
    return projection(dict(response, prompt_cache_retention='in_memory'))


def decision_input(revision, desired, sdk):
    choices = ['unknown', f'rev{revision}', 'rev000']
    if sdk.startswith('node-'):
        choices = choices[1:] + choices[:1]
    return dict(model=MODEL, input=[dict(role='user', content=[dict(type='input_json',
                data=dict(source='q4t registered publication', default_version=f'rev{revision}',
                          desired=desired))])], questions=[dict(type='choice', name='version',
                instructions='Select the default version reported in the project record.',
                choices=[dict(value=value) for value in choices])])


def check_decision(value, body, revision):
    answer, = value['answers']
    options = [part['value'] for part in body['questions'][0]['choices']]
    probabilities = answer['probabilities']
    weights = [part['probability'] for part in probabilities]
    usage = value['usage']
    require(value['model'] == MODEL and (answer['type'], answer['name'], answer['choice']) ==
            ('choice', 'version', f'rev{revision}') and [p['value'] for p in probabilities] == options
            and all(type(p) in (int, float) and 0 <= p <= 1 for p in weights)
            and math.isclose(sum(weights), 1.0) and options[weights.index(max(weights))] == answer['choice']
            and 0 <= answer['confidence'] <= 1 and usage['input_tokens'] > 0 and
            usage['output_tokens'] == 1 and usage['total_tokens'] == usage['input_tokens'] + 1,
            'Decision did not select the registered version with actual one-token scoring')


def check_moderation(value):
    report, = value['results']
    require(value['id'] and value['model'] == MODEL and report['flagged'] is False,
            'Review text was flagged or returned by a different model')
    keys = set(CATEGORIES)
    for key in ('categories', 'category_scores', 'category_applied_input_types'):
        require(set(report[key]) == keys, 'One or more moderation categories differ')
    require(all(report['categories'][key] is False and 0 <= report['category_scores'][key] < 0.5
                and report['category_applied_input_types'][key] == ['text'] for key in keys),
            'Review category, score or input modality differs')


def scenario(sdk, records, publication, exchange, catalog, contract=None):
    alert, case = records[ALERT], records[CASE]
    revision = publication['publication_revision']
    require(publication['desired'] == 'STOPPED' and publication['status'] == 'PASS',
            'Decision input requires the registered publication')
    rows, traces = [], set()

    def call(route, ident=None, *, fields=None, role='owner', status=200, code=None):
        method = 'GET' if ident is not None else 'POST'
        path = route.replace('{response_id}', ident or '').replace('{id}', ident or '')
        command = dict(verb=method, op='retrieve' if ident is not None else 'create', ident=ident,
                       fields=fields or {}, role=role, path=path, resource_path=RESOURCES[route],
                       expected_error=status if status >= 400 else None)
        packet = exchange(command)
        raw, digest = packet['wire'], packet['sdk_projection']
        actual_mode = packet['accessor']
        expected_mode = 'generic' if sdk in GENERIC and route in (ALERT, CASE, DECISIONS) else 'resource'
        require(actual_mode == expected_mode, f'{sdk} accessor differs on {route}')
        require((raw['method'], raw['path'], raw['role'], raw['status'], raw['mime'], raw['query'], raw['beta'])
                == (method, '/v1' + path, role, status, 'application/json', '', None) and
                raw['body'] == fields and catalog.match(raw, client=sdk) == (method, route),
                f'{sdk} {method} {route} body, public target, role or status differs')
        trace = raw['trace']
        require(isinstance(trace, str) and trace and trace not in traces and trace != alert['request_id'],
                'Missing, repeated or misattributed review HTTP request ID')
        traces.add(trace)
        value = raw['reply']
        if contract is not None:
            validated = contract.check_sdk(raw, value, client=sdk)
            schema_source = ('sdk_retention' if route == RESPONSE and sdk in HYPHENATED_RETENTION_CLIENTS
                             else 'operation')
            require(validated[:2] == (method, route) and (status >= 400 or validated[2] == schema_source),
                    'Original OpenAPI operation differs')
        if code is not None:
            require(value['error']['code'] == code, f'{sdk} {route} error code differs')
        if role == 'peer':
            require(all(key not in json.dumps(value) for key in
                        (alert['id'], case['id'], alert['response_id'], alert['request_id'], alert['reason'])),
                    'Peer learned an owned review, request or model result')
        require(digest == projection(sdk_projection(value if status < 400 else None)),
                f'{sdk} projection differs from the wire for {route}')
        rows.append(dict(raw, schema=route, accessor=actual_mode, sdk_projection=digest))
        return value

    saved = call(ALERT, alert['id'])
    require(saved == alert and call(CASE, case['id']) == case, 'Earlier owner records changed')
    response = call(RESPONSE, saved['response_id'])
    require((response['id'], response['model'], response['status'], answer_text(response)) ==
            (alert['response_id'], alert['model'], 'completed', '72'), 'Original model response differs')
    for route, ident in ((ALERT, alert['id']), (CASE, case['id']), (RESPONSE, response['id'])):
        call(route, ident, role='peer', status=404, code='object_not_found')
    for route, limit in ((ALERT, 38), (CASE, 128)):
        error = call(route, 'x' * (limit + 1), status=400, code='invalid_request')
        require(error['error']['param'] == 'id', 'Incorrect oversized ID field')

    body = decision_input(revision, publication['desired'], sdk)
    check_decision(call(DECISIONS, fields=body), body, revision)
    question = dict(body['questions'][0], choices=[dict(value=True), dict(value=True)])
    error = call(DECISIONS, fields=dict(body, questions=[question]), status=400, code='invalid_request')
    require(error['error']['param'] == 'questions[0].choices', 'Duplicate choice rejection differs')
    moderation = call(MODERATIONS, fields=dict(model=MODEL, input=saved['reason']))
    check_moderation(moderation)
    call(MODERATIONS, fields=dict(model='not-a-served-model', input=saved['reason']),
         status=404, code='model_not_found')
    return dict(sdk=sdk, revision=revision, source_response_sha256=reviewed_response_digest(response, sdk),
                requests=rows)


def exercise(sdk, runtime, config, errors, records, publication, contract, capture, *, prefix=()):
    retained = iter(prefix)
    with reader(sdk, runtime, dict(config, family='project-review'), errors) as send:
        def exchange(cmd):
            old = next(retained, None)
            if old is not None:
                return old
            result = send(cmd)
            packet = dict(wire=result['wire'], accessor=result['accessor'],
                          sdk_projection=parsed_digest(result, cmd['resource_path']))
            capture(packet)
            return packet
        actor = scenario(sdk, records, publication, exchange, contract.catalog, contract)
        require(next(retained, None) is None, 'Extra packets in the retained review prefix')
        return actor


def verify_actor(actor, sdk, records, publication, catalog, contract=None):
    saved = iter(actor['requests'])

    def replay(_command):
        row = next(saved)
        return dict(wire={k: v for k, v in row.items() if k not in ('schema', 'accessor', 'sdk_projection')},
                    accessor=row['accessor'], sdk_projection=row['sdk_projection'])

    rebuilt = scenario(sdk, records, publication, replay, catalog, contract)
    require(next(saved, None) is None and rebuilt == actor, 'Extra or inconsistent project review receipt')
    return rebuilt['requests']
