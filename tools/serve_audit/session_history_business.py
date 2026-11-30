"""Read real, previously completed Agent turns through an installed OpenAI SDK."""
import json
import re
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, projection, reader
from .producer_sdk_evidence import require

SESSION = '/agents/sessions/{session_id}'
TRACES = SESSION + '/traces'
ROOT_TURN = SESSION + '/turns/{turn_id}'
CHILDREN = SESSION + '/subagents'
CHILD = CHILDREN + '/{subagent_id}'
ITEMS = CHILD + '/items'
TURNS = CHILD + '/turns'
TURN = TURNS + '/{turn_id}'
TURN_ITEMS = TURN + '/items'
METHODS = (TRACES, ROOT_TURN, CHILDREN, CHILD, ITEMS, TURNS, TURN, TURN_ITEMS)


def page(result, *, more=False):
    data = result['data']
    ids = [item['id'] for item in data]
    require(result['object'] == 'list' and ids and len(ids) == len(set(ids)) and
            result['first_id'] == ids[0] and result['last_id'] == ids[-1] and
            result['has_more'] is more, 'History page returned inconsistent items or cursors')
    return data


def check_trace(trace, turn):
    require((trace['id'], trace['session_id'], trace['object'], trace['created_at']) ==
            (turn['id'], turn['session_id'], 'agent.session.trace', turn['created_at']),
            'Trace belongs to another session or turn')
    resource, = trace['otlp']['resourceSpans']
    require({'key': 'service.name', 'value': {'stringValue': 'q4t'}} in
            resource['resource']['attributes'], 'Missing q4t trace service')
    scope, = resource['scopeSpans']
    spans = scope['spans']
    root, = (s for s in spans if s['name'] == 'q4t.agent.turn')
    steps = [s for s in spans if s['name'] == 'q4t.agent.step']
    require(scope['scope']['name'] == 'q4t.serve' and len(spans) == 1 + len(steps) and steps and
            'parentSpanId' not in root and len({s['spanId'] for s in spans}) == len(spans) and
            all(re.fullmatch(r'[0-9a-f]{16}', s['spanId']) for s in spans) and
            re.fullmatch(r'[0-9a-f]{32}', root['traceId']), 'Invalid trace span topology')
    begin = turn['created_at'] * 10**9
    end = turn['completed_at'] * 10**9
    require((int(root['startTimeUnixNano']), int(root['endTimeUnixNano'])) == (begin, end) and
            all(s['traceId'] == root['traceId'] and s['parentSpanId'] == root['spanId'] and
                begin <= int(s['startTimeUnixNano']) <= int(s['endTimeUnixNano']) <= end
                for s in steps), 'Trace times or parent-child links differ from the stored turn')
    return root['traceId']


def scenario(sdk, witness, exchange, catalog, contract=None):
    rows, request_ids = [], set()
    session, child = witness['session'], witness['child']
    turns, events = witness['turns'], witness['child_sse']
    require(len(turns) == len(events) == 2 and len({t[k] for t in turns for k in ('root', 'child')}) == 4,
            'Expected two distinct parent turns and two child turns')
    ids = dict(session_id=session, subagent_id=child)
    private_ids = {session, child, *(t[k] for t in turns for k in ('root', 'child')),
                   *(e['item'] for e in events)}

    def call(route, *, turn=None, fields=None, role='owner', missing=False):
        segments = route.removeprefix(SESSION).strip('/').split('/')
        params = re.findall(r'\{(\w+)\}', route)
        data = dict(ids, turn_id=turn)
        fields = fields or {}
        op = 'retrieve' if segments[-1].startswith('{') else 'list'
        cmd = dict(op=op, verb='GET', resource_path=[p for p in segments if not p.startswith('{')],
                   parents={p: data[p] for p in params[:-1]}, ident=data[params[-1]],
                   fields=fields, role=role, path=route.format_map(data))
        answer = exchange(cmd)
        raw, digest = answer['wire'], answer['projection']
        status = 404 if missing else 200
        require((raw['method'], raw['path'], raw['status'], raw['mime'], raw['role'], raw['beta']) ==
                ('GET', '/v1' + cmd['path'], status, 'application/json', role, 'agents=v1'),
                f'{sdk} returned a different method, route, tenant or status for {route}')
        require(isinstance(raw['trace'], str) and raw['trace'] and raw['trace'] not in request_ids,
                'Missing or reused HTTP request ID')
        request_ids.add(raw['trace'])
        require(raw['body'] is None and sorted(parse_qsl(raw['query'], strict_parsing=True,
                keep_blank_values=True)) == sorted((k, str(v)) for k, v in fields.items()),
                'History query or cursor differs on the wire')
        require(catalog.match(raw, client=sdk) == ('GET', route), 'Unexpected public operation')
        value = raw['reply']
        if contract is not None:
            require(contract.check(raw, value, client=sdk) == ('GET', route, 'operation'),
                    'Unexpected history response schema')
        if missing:
            require(value['error']['code'] == 'object_not_found', 'Resource existence was disclosed')
            if role == 'peer':
                require(not any(ident in json.dumps(value) for ident in private_ids),
                        'The peer error contained an owned history ID')
        require(digest == projection(None if missing else value), 'SDK did not return the HTTP value')
        rows.append(dict(raw, schema=route, sdk_projection=digest))
        return value

    asc = dict(order='asc', limit=1)
    child_row, = page(call(CHILDREN, fields=asc))
    require(child_row == call(CHILD) and child_row['id'] == child and child_row['session_id'] == session
            and child_row['name'] == 'reader' and child_row['status'] == 'active'
            and child_row['closed_at'] is None, 'Child list and lookup differ from the original reader')

    trace_ids, all_items = [], []
    for idx, expected in enumerate(turns):
        root, delegated = expected['root'], expected['child']
        root_page = dict(asc, after=turns[idx-1]['root']) if idx else asc
        child_page = dict(asc, after=turns[idx-1]['child']) if idx else asc
        trace, = page(call(TRACES, fields=root_page), more=idx == 0)
        listed, = page(call(TURNS, fields=child_page), more=idx == 0)
        detail = call(TURN, turn=delegated)
        parent = call(ROOT_TURN, turn=root)
        require(listed == detail and (detail['agent_id'], detail['subagent_id']) == (child, child) and
                parent['subagent_id'] is None and parent['agent_id'] == child_row['parent_agent_id'],
                'Parent and child turn identities differ')
        for record, ident in ((parent, root), (detail, delegated)):
            require(record['object'] == 'agent.session.turn' and record['status'] == 'completed' and
                    (record['session_id'], record['id']) == (session, ident) and
                    record['created_at'] <= record['started_at'] <= record['completed_at'] and
                    record['prompt_cache_options'] == {'ttl': expected['ttl']},
                    'Turn state, lifetime or original cache settings changed')
        trace_ids.append(check_trace(trace, parent))
        items = page(call(TURN_ITEMS, turn=delegated, fields={'order': 'asc'}))
        require(all(i['turn_id'] == delegated and i['status'] == 'completed' for i in items) and
                [i['role'] for i in items] == ['user', 'assistant'] and
                items[-1]['id'] == events[idx]['item'] and
                ''.join(p['text'] for p in items[-1]['content'] if p['type'] == 'output_text').strip()
                == [witness['first_answer'], witness['followup_answer']][idx],
                'Returned messages differ from the original model answers and item IDs')
        all_items.extend(items)
    require(len(set(trace_ids)) == 2 and page(call(ITEMS, fields={'order': 'asc'})) == all_items,
            'Unrelated turns share a trace or the child item list lost part of a turn')
    require(page(call(ITEMS, fields={'order': 'desc'})) == list(reversed(all_items)),
            'Descending child history differs from ascending history')
    for route in METHODS:
        turn = turns[0]['root'] if route == ROOT_TURN else turns[0]['child']
        call(route, turn=turn, role='peer', missing=True)
    call(TURN, turn=turns[0]['root'], missing=True)
    call(ROOT_TURN, turn=turns[0]['child'], missing=True)
    return dict(sdk=sdk, mode='generic' if sdk in GENERIC else 'resource', requests=rows)


def exercise_actor(sdk, runtime, config, errors, witness, contract, capture=None):
    with reader(sdk, runtime, dict(config, family='session-history'), errors) as send:
        def exchange(command):
            result = send(command)
            observed = dict(wire=result['wire'], projection=projection(result['parsed']))
            if capture is not None:
                capture(observed)
            return observed
        return scenario(sdk, witness, exchange, contract.catalog, contract)


def verify_actor(actor, sdk, witness, catalog, contract=None):
    saved = iter(actor['requests'])

    def replay(_):
        row = next(saved)
        return dict(wire={k: v for k, v in row.items() if k not in ('schema', 'sdk_projection')},
                    projection=row['sdk_projection'])

    rebuilt = scenario(sdk, witness, replay, catalog, contract)
    require(next(saved, None) is None and rebuilt == actor, 'Extra or inconsistent SDK history exchange')
    return rebuilt['requests']


def verify_matrix(actors, sdks, witness, catalog, contract=None):
    require(set(actors) == set(sdks) and len(actors) == 6, 'Expected all six installed clients')
    request_ids = set()
    first = None
    for sdk in sdks:
        rows = verify_actor(actors[sdk], sdk, witness, catalog, contract)
        traces = {r['trace'] for r in rows}
        require(not request_ids.intersection(traces), 'Request ID reused between SDKs')
        request_ids.update(traces)
        comparable = [(r['schema'], r['role'], r['status'], r['reply']) for r in rows]
        if first is None:
            first = comparable
        require(comparable == first, 'SDKs returned different histories for the same source records')
