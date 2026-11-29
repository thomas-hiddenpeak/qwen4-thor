"""Connect real workspace pagination to the authenticated client and serving generation."""
from collections import Counter
import json
from urllib.parse import parse_qsl, urlencode, urlsplit

from .producer_sdk_evidence import capture, require
from .render_sdk_matrix import sha


CLIENTS = ('python-3.42.1', 'python-3.55.1', 'node-7.47.0')
SESSIONS = '/v1/agents/sessions'
RECORDS = '/workspace/records'
FIRST = {'path': RECORDS, 'order': 'asc', 'limit': '1'}


def call(row, method, path, status, query=()):
    require((row['method'], row['path'], row['status']) == (method, path, status)
            and sorted(parse_qsl(row['query'], strict_parsing=True, keep_blank_values=True))
            == sorted(dict(query).items()), 'Workspace method, owner route, query or status differs')
    return row['reply']


def session(row):
    body = call(row, 'POST', SESSIONS, 201)
    sid, env = body['id'], body['environment']['id']
    require(body['object'] == 'agent.session' and body['status'] == 'idle'
            and sid.startswith('agent_session_') and env.startswith('environment_'),
            'Workspace setup did not create an owned session')
    return sid, env


def page(body, env, expected, more):
    cursor = body.get('next')
    items = [dict(object='agent.environment.file', environment_id=env,
                  path=RECORDS+'/'+path, size_bytes=size) for path, size in expected]
    require(body.get('object') == 'page' and body.get('has_more') is more
            and 'next' in body and body['data'] == items, 'Unexpected workspace page or file identity')
    require((isinstance(cursor, str) and bool(cursor)) if more else cursor is None,
            'Workspace cursor does not match the page boundary')
    return cursor


def pages(rows, env):
    require(len(rows) == 5, 'Incomplete workspace pagination')
    path = '/v1/agents/environments/' + env + '/files'
    cursor = page(call(rows[0], 'GET', path, 200, FIRST), env, [('license.txt', 17)], True)
    query = dict(FIRST, page=cursor)
    page(call(rows[1], 'GET', path, 200, query), env, [('readme.txt', 25)], False)
    page(call(rows[2], 'GET', path, 200, {'path': '/workspace/empty'}), env, [], False)
    bad = call(rows[3], 'GET', path, 400, dict(query, order='desc'))['error']
    foreign = call(rows[4], 'GET', path, 404)
    require(bad['code'] == 'invalid_request' and bad['param'] == 'page'
            and foreign['error']['code'] == 'object_not_found' and 'data' not in foreign,
            'Invalid cursor or foreign workspace reply differs')
    return cursor


def deleted(row, sid):
    body = call(row, 'DELETE', SESSIONS+'/'+sid, 200)
    require(body.get('deleted') is True and body.get('object') == 'agent.session.deleted'
            and body['id'] == sid, 'The original session was not deleted')


def device_rows(directory, wires):
    require(set(wires) == set(CLIENTS) | {'setup', 'finish'}, 'Wrong set of workspace clients')
    anchors = {}
    session_actor = None
    for name in ('setup', 'finish'):
        path = directory/'sdk-wire'/('python-3.55.1-'+name+'.json')
        actor = json.loads(path.read_bytes())
        require(actor['sdk'] == '3.55.1' and actor['wire'] == wires[name],
                'Workspace setup or finish SDK differs from the recorded exchange')
        anchors[str(path.relative_to(directory.parent))] = sha(path)
        if name == 'setup':
            session_actor = actor

    def normalize(rows):
        return [dict(row, query=urlencode([tuple(pair) for pair in row['query']])) for row in rows]

    setup, finish = normalize(wires['setup']), normalize(wires['finish'])
    require(len(setup) == 1 and len(finish) == 2, 'Missing workspace lifecycle or Chat')
    sid, env = session(setup[0])
    require((session_actor['session'], session_actor['environment']) == (sid, env),
            'Workspace SDK created a different session')
    deleted(finish[0], sid)
    chat = call(finish[1], 'POST', '/v1/chat/completions', 200)
    choice = chat['choices'][0]
    require(choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
            and chat['usage']['completion_tokens'] > 0, 'Workspace Chat result differs')
    for sdk in CLIENTS:
        rows = normalize(wires[sdk])
        pages(rows, env)
        if sdk == 'python-3.55.1':
            yield sdk, [*setup, *rows, *finish], anchors
        else:
            yield sdk, rows, {}


def recovery(directory, role, run, pub):
    generations = run['generations']
    require(len(generations) == run['starts'] == 2 and 0 < generations[0] < generations[1]
            and run['independent_chat'] == '42' and run['ports_free'] and run['all_owned_processes_gone']
            and run['default_unchanged'] and run['workspace_requests'] == 7
            and run['control_and_sdk_requests'] == 9, 'Incomplete workspace recovery')
    if role == 'primary':
        require(run['fallback_manifest'] == pub['fallback'], 'Gateway takeover package differs')
    groups, all_rows, all_ids = [], [], set()
    for index, (phase, key, count) in enumerate((('prepare', 'before', 2), ('restore', 'after', 5))):
        claim = run[key]
        path = directory/'sdk-wire'/f'{role}-{phase}.json'
        actor = capture(path, claim['actor_sha256'])
        require(actor['mode'] == claim['mode'] == phase and actor['sdk'] == '3.55.1'
                and actor['saved'] == claim['saved'] == run['before']['saved']
                and len(actor['rows']) == count, 'Workspace actor identity differs')
        ids = claim['traces']
        require(len(ids) == count+1 and len(set(ids)) == len(ids) and all(isinstance(i, str) and i for i in ids)
                and not all_ids.intersection(ids) and ids[1:] == [r['trace'] for r in actor['rows']],
                'Workspace SDK and control traces differ')
        all_ids.update(ids)
        rows = []
        for row in actor['rows']:
            url = urlsplit(row['path'])
            require(not (url.scheme or url.netloc or url.fragment) and row['client'] ==
                    ('beta' if row['status'] == 404 else 'alpha'), 'Workspace request owner or route differs')
            rows.append(dict(method=row['method'], path=url.path, query=url.query,
                             reply=row['response'], status=row['status'], trace=row['trace']))
        all_rows.extend(rows)
        groups.append((phase, rows, dict(generation=generations[index], manifest=pub['fallback' if index else role],
            phase=phase, incident='gateway' if role == 'primary' else 'model', direct_http_controls=1,
            wire=str(path.relative_to(directory.parent)), wire_sha256=claim['actor_sha256'])))
    sid, env = session(all_rows[0])
    cursor = pages(all_rows[1:6], env)
    deleted(all_rows[6], sid)
    require(run['before']['saved'] == dict(session=sid, environment=env, cursor=cursor),
            'Managed recovery read a different workspace or cursor')
    return groups


def workspace_campaigns(directory):
    release = directory/'delivery.json'
    delivery = json.loads(release.read_bytes())
    pub, hashes = delivery['publication'], delivery['sdk_evidence']
    prior = json.loads((directory/delivery['previous_delivery']).read_bytes())['publication']
    device = capture(directory/'device.json', hashes['device.json'])
    capacity = capture(directory/'capacity.json', delivery['capacity_receipt_sha256'])
    wire = directory/'requests.json'
    wires = capture(wire, device['requests_sha256'])
    run, guard = device['runtime'], device['strict_gpu']
    expected_sdks = dict(python_strict=['3.42.1', '3.55.1'], node='7.47.0', correct_pages=9,
                         rejected_cursors=3, denied_scopes=3, cleanup=True, chat='42')
    require(pub['status'] == device['status'] == run['status'] == 'PASS'
            and device['phase'] == 'candidate_native_tls' and guard['status'] == 'COMPLETED' and guard['queries'] > 0
            and run['starts'] == 1 and run['model_exit'] == 0 and run['ports_free'] and run['unchanged_default']
            and device['sdk_files'] == expected_sdks and device['response_schemas'] == {'operation': 18}
            and run['requests'] == 18 and device['requests_sha256'] == hashes['requests.json']
            and pub['engine'] == capacity['engine'] == device['candidate_engine'] and capacity['ingress'] == device['ingress']
            and prior['publication_revision'] == device['predecessor_revision'] == delivery['previous_revision']
            and prior['primary'] == device['predecessor_manifest'], 'Workspace candidate or release binding differs')
    common = dict(revision=pub['publication_revision'], engine=pub['engine'], ingress=device['ingress'],
                  delivery=directory.name+'/delivery.json', delivery_sha256=sha(release))

    def campaign(name, sdk, rows, meta):
        return name, [(sdk, row) for row in rows], Counter(str(row['status']) for row in rows), dict(
            common, sdk=sdk, requests=len(rows), **meta)

    for sdk, rows, actors in device_rows(directory, wires):
        meta = dict(observed='candidate engine before issuance', transport='authenticated native TLS',
                    registered_revision=prior['publication_revision'], registered_manifest=prior['primary'],
                    wire=directory.name+'/requests.json', wire_sha256=hashes['requests.json'],
                    receipt=directory.name+'/device.json', receipt_sha256=hashes['device.json'])
        if actors:
            meta['sdk_actor_sources'] = actors
        yield campaign('workspace-tls-'+sdk, sdk, rows, meta)
    managed = capture(directory/'managed.json', delivery['short_receipt_sha256'])
    require(managed['status'] == 'PASS', 'Workspace recovery did not pass')
    for role in ('primary', 'fallback'):
        package = managed['packages'][role]
        require(package['manifest'] == pub[role] and package['engine'] == pub['engine']
                and package['ingress'] == capacity['ingress'], 'Managed workspace package differs')
        for phase, rows, info in recovery(directory, role, managed['roles'][role], pub):
            meta = dict(info, initial_manifest=pub[role], observed='qualified package before issuance',
                        transport='authenticated native loopback HTTP', receipt=directory.name+'/managed.json',
                        receipt_sha256=delivery['short_receipt_sha256'])
            yield campaign('workspace-'+role+'-'+phase, 'python-3.55.1', rows, meta)
