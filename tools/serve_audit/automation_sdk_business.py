"""Verify scheduled and caller-triggered Agent work against each SDK's observed HTTP exchanges."""
import re
import time
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, MODEL, projection, reader
from .producer_sdk_evidence import require

AUTOMATIONS = '/agents/automations'
AUTOMATION = AUTOMATIONS + '/{automation_id}'
INVOCATIONS = AUTOMATION + '/invocations'
INVOCATION = INVOCATIONS + '/{invocation_id}'
SESSION = '/agents/sessions/{session_id}'
TURNS = SESSION + '/turns'
TURN_ITEMS = TURNS + '/{turn_id}/items'
VERBS = {'create': 'POST', 'list': 'GET', 'retrieve': 'GET', 'update': 'POST',
         'delete': 'DELETE', 'pause': 'POST', 'resume': 'POST'}
POLL_LIMIT = 24
MAX_REQUESTS = 52
FOLLOW_UP = 'Add one to the release revision in your previous answer and return only the integer.'


def identity(row, prefix):
    ident = row['id']
    require(isinstance(ident, str) and re.fullmatch(prefix + r'[a-zA-Z0-9_-]+', ident),
            f'Invalid {prefix} identifier')
    return ident


def page(row):
    data = row['data']
    require(row['object'] == 'list' and row['has_more'] is False
            and row['first_id'] == (data[0]['id'] if data else None)
            and row['last_id'] == (data[-1]['id'] if data else None),
            'Unexpected page boundary')
    return data


class AutomationClient:
    def __init__(self, sdk, exchange, catalog, contract, wait):
        self.sdk = sdk
        self.exchange = exchange
        self.catalog = catalog
        self.contract = contract
        self.wait = wait
        self.rows = []
        self.traces = set()

    def call(self, resource, op, template, *, ident=None, fields=None, role='owner',
             status=200, bodyless=False, **parents):
        fields = fields or {}
        verb = VERBS[op]
        path = template.format_map(parents)
        require(len(self.rows) < MAX_REQUESTS, 'Automation SDK request budget exhausted')
        result = self.exchange(dict(resource=resource, op=op, verb=verb, path=path, ident=ident,
                                    fields=fields, role=role, bodyless=bodyless, **parents))
        raw, digest = result['wire'], result['projection']
        require((raw['method'], raw['path'], raw['status'], raw['mime'], raw['role'], raw['beta'])
                == (verb, '/v1' + path, status, 'application/json', role, 'agents=v1'),
                f'{self.sdk} {op} {template} target, status, MIME, tenant or selector differs')
        require(isinstance(raw['trace'], str) and raw['trace'] and raw['trace'] not in self.traces,
                'Missing or reused request ID')
        self.traces.add(raw['trace'])
        query = sorted((k, str(v)) for k, v in fields.items()) if verb == 'GET' else []
        require(sorted(parse_qsl(raw['query'], keep_blank_values=True, strict_parsing=True)) == query,
                'Unexpected automation query')
        if bodyless:
            require(verb == 'POST' and raw['body'] in (None, {}), 'Unexpected automation action body')
        else:
            require(raw['body'] == (fields if verb == 'POST' else None), 'Unexpected automation body')
        require(self.catalog.match(raw, client=self.sdk) == (verb, template), 'Wrong catalogue operation')
        value = raw['reply']
        if self.contract:
            checked = self.contract.check(raw, value, client=self.sdk)
            require(checked == (verb, template, 'operation'), 'Unexpected automation response contract')
        if status == 404:
            require(value['error']['code'] == 'object_not_found', 'Expected scoped object lookup failure')
        require(digest == projection(None if status == 404 else value), 'SDK projection differs from HTTP')
        self.rows.append(dict(raw, schema=template, sdk_projection=digest))
        return value

    def until(self, fetch, ready):
        for attempt in range(POLL_LIMIT):
            value = fetch()
            if ready(value):
                return value
            if attempt + 1 < POLL_LIMIT:
                self.wait()
        raise ValueError('Automation did not settle within the bounded observations')

    def delivered(self, owner, invocation):
        def fetch():
            row = self.call('invocations', 'retrieve', INVOCATION, ident=invocation,
                            automation_id=owner, invocation_id=invocation)
            require(row['object'] == 'agent.automation.invocation' and row['id'] == invocation
                    and row['automation_id'] == owner and row['status'] in ('queued', 'completed'),
                    'Invocation parent, identity or delivery state differs')
            return row
        result = self.until(fetch, lambda row: row['status'] == 'completed')
        require(result['error'] is None and result['skip_reason'] is None
                and result['session_id'].startswith('agent_session_'), 'Missing successful delivery')
        return result

    def answer(self, session, previous_turns, prompt, expected):
        observed = None

        def current_turn():
            nonlocal observed
            rows = page(self.call('turns', 'list', TURNS, fields={'order': 'asc'}, session_id=session))
            count = len(previous_turns)
            require(len(rows) in (count, count + 1)
                    and [t['id'] for t in rows[:count]] == previous_turns
                    and all(t['session_id'] == session and t['error'] is None for t in rows)
                    and all(t['status'] == 'completed' for t in rows[:count]),
                    'Delivered work changed the session or its earlier turns')
            if len(rows) == count:
                require(observed is None, 'A visible turn disappeared')
                return None
            row = rows[-1]
            turn = identity(row, 'turn_')
            require(turn not in previous_turns and (observed is None or observed == turn)
                    and row['status'] in ('queued', 'in_progress', 'completed'),
                    'The delivered turn was replaced or failed')
            observed = turn
            return row

        done = self.until(current_turn, lambda row: row is not None and row['status'] == 'completed')
        turn = done['id']
        items = page(self.call('turn_items', 'list', TURN_ITEMS, fields={'order': 'asc'},
                               session_id=session, turn_id=turn))
        require(all(i['turn_id'] == turn and i['status'] == 'completed' for i in items),
                'Session returned items from another turn')
        user = [p['text'] for i in items if i.get('role') == 'user'
                for p in i.get('content', []) if p['type'] == 'input_text']
        answer = ''.join(p['text'] for i in items if i.get('role') == 'assistant'
                         for p in i.get('content', []) if p['type'] == 'output_text').strip()
        require(user == [prompt] and answer == str(expected), 'Model did not answer the submitted turn')
        return turn, answer


def scenario(client, release, schedule_at):
    call = client.call
    prompt = f'The project release ledger records revision {release}. Return only that revision number.'
    agent = call('agents', 'create', '/agents', status=201, fields=dict(name='Release reader', model=MODEL,
                 reasoning={'effort': 'none'}, instructions='Answer with the requested integer alone.'))
    aid = identity(agent, 'agent_')
    target = dict(type='new_session', environment={'type': 'none'}, agent_id=aid,
                  input=[{'role': 'user', 'content': [{'type': 'input_text', 'text': prompt}]}])
    params = dict(type='periodic', name='Read the release ledger', expression='0 0 1 1 *',
                  timezone='UTC', target=target)
    created = call('automations', 'create', AUTOMATIONS, fields=params, status=201)
    periodic = identity(created, 'automation_')
    def automation(op, id_, *, fields=None, role='owner', status=200):
        suffix = '/' + op if op in ('resume', 'pause') else ''
        return call('automations', op, AUTOMATION + suffix, ident=id_, automation_id=id_,
                    fields=fields, role=role, status=status, bodyless=bool(suffix))

    require(created['status'] == 'active' and created['type'] == 'periodic' and
            created['target']['agent_id'] == aid and created['expression'] == params['expression']
            and created['timezone'] == 'UTC' and automation('retrieve', periodic) == created,
            'Scheduled configuration read-back differs')
    paused = automation('pause', periodic)
    require(paused == dict(created, status='paused') and automation('pause', periodic) == paused,
            'Pause failed to preserve the recurring schedule')
    meta = {'版本': str(release), 'client': client.sdk}
    updated = automation('update', periodic, fields={'metadata': meta})
    require(updated == dict(paused, metadata=meta), 'Update changed the paused schedule')
    automation('retrieve', periodic, role='peer', status=404)
    manual = call('invocations', 'create', INVOCATIONS, automation_id=periodic, bodyless=True)
    mid = identity(manual, 'invocation_')
    require(manual['automation_id'] == periodic and manual['status'] == 'queued'
            and manual['source'] == {'type': 'manual'} and manual['scheduled_at'] is None,
            'Manual invocation was not queued independently')
    delivered = client.delivered(periodic, mid)
    require(delivered['source'] == manual['source'] and delivered['scheduled_at'] is None,
            'Manual delivery lost its origin')
    session = delivered['session_id']
    first, manual_answer = client.answer(session, [], prompt, release)
    require(automation('resume', periodic) == dict(updated, status='active'),
            'Resume changed the stored schedule')
    due = schedule_at()
    target = dict(type='existing_session', session_id=session, instructions=FOLLOW_UP)
    once = call('automations', 'create', AUTOMATIONS, status=201,
                fields=dict(type='once', name='Advance the release', run_at=due, target=target))
    once_id = identity(once, 'automation_')
    require(once_id != periodic and once['target'] == target and once['run_at'] == due
            and once['type'] == 'once' and once['status'] == 'active'
            and 0 <= due - once['created_at'] <= 30, 'One-time schedule differs')
    filtered = page(call('automations', 'list', AUTOMATIONS, fields={'session_id': session, 'limit': 2}))
    require(len(filtered) == 1 and filtered[0]['id'] == once_id and filtered[0]['target'] == target,
            'Session filter did not isolate the one-time schedule')
    def invocations():
        return page(call('invocations', 'list', INVOCATIONS, fields={'order': 'asc', 'limit': 2},
                         automation_id=once_id))
    scheduled, = client.until(invocations, bool)
    sid = identity(scheduled, 'invocation_')
    require(sid != mid and scheduled['automation_id'] == once_id, 'Scheduled delivery identity differs')
    final = client.delivered(once_id, sid)
    origin = final['source']
    require(origin['type'] == 'automation' and origin['automation']['id'] == once_id
            and origin['automation']['target'] == target and final['scheduled_at'] == due
            and final['created_at'] >= due and final['session_id'] == session,
            'The timer delivered to a different session, schedule or occurrence')
    last, timer_answer = client.answer(session, [first], FOLLOW_UP, release + 1)
    require(automation('retrieve', once_id)['status'] == 'completed' and invocations() == [final],
            'One-time schedule stayed active or delivered more than once')
    for parent, role in ((once_id, 'peer'), (periodic, 'owner')):
        call('invocations', 'retrieve', INVOCATION, ident=sid, automation_id=parent,
             invocation_id=sid, role=role, status=404)
    for ident in (once_id, periodic):
        require(automation('delete', ident) == dict(id=ident, object='agent.automation.deleted', deleted=True),
                'Deleted the wrong schedule')
        automation('retrieve', ident, status=404)
    require(call('sessions', 'delete', SESSION, ident=session, session_id=session) ==
            dict(id=session, object='agent.session.deleted', deleted=True), 'Session cleanup differs')
    require(call('agents', 'delete', '/agents/{agent_id}', ident=aid, agent_id=aid) ==
            dict(id=aid, object='agent.deleted', deleted=True), 'Agent cleanup differs')
    return dict(sdk=client.sdk, mode='generic' if client.sdk in GENERIC else 'resource',
                release=release, run_at=due, agent=aid, periodic=periodic, once=once_id,
                manual_invocation=mid, timed_invocation=sid, session=session, turns=[first, last],
                answers=[manual_answer, timer_answer], requests=client.rows)


def exercise_actor(sdk, runtime, config, release, errors, contract):
    with reader(sdk, runtime, config, errors) as send:
        def exchange(command):
            result = send(command)
            return dict(wire=result['wire'], projection=projection(result['parsed']))
        client = AutomationClient(sdk, exchange, contract.catalog, contract, lambda: time.sleep(0.65))
        return scenario(client, release, lambda: int(time.time()) + 5)


def verify_actor(actor, sdk, catalog, contract=None):
    saved = iter(actor['requests'])
    def exchange(_):
        row = next(saved)
        return dict(wire={k: v for k, v in row.items() if k not in ('schema', 'sdk_projection')},
                    projection=row['sdk_projection'])
    rebuilt = scenario(AutomationClient(sdk, exchange, catalog, contract, lambda: None),
                       actor['release'], lambda: actor['run_at'])
    require(next(saved, None) is None and actor == rebuilt, 'Extra or altered automation exchange')
    return rebuilt['requests']
