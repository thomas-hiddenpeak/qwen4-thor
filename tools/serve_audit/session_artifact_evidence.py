"""Verify immutable Agent output bytes, original project records and per-client ownership."""
import base64
import hashlib
import json
import re
from urllib.parse import parse_qsl

from .agent_registry_business import GENERIC, MODEL
from .agent_registry_sdk_evidence import finish, issued_run
from .environment_sdk_business import WorkspaceClient
from .producer_sdk_evidence import capture, require

LIST = '/agents/sessions/{session_id}/artifacts'
ITEM = LIST + '/{artifact_id}'
CONTENT = ITEM + '/content'
PRODUCER = 'node-7.47.0'


def fingerprint(data):
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def artifact_call(packet, sdk, catalog, method, route, parent, *, ident='', query=(), role='owner', status=200, contract=None):
    row = packet['wire']
    path = route.format(session_id=parent, artifact_id=ident)
    require((row['method'], row['path'], row['status'], row['role'], row['beta'], row['body']) ==
            (method, '/v1'+path, status, role, 'agents=v1', None) and
            sorted(parse_qsl(row['query'], keep_blank_values=True, strict_parsing=True)) == sorted(query) and
            catalog.match(row, client=sdk) == (method, route) and re.fullmatch(r'req-[0-9a-f]{32}', row['trace']),
            'Wrong artifact method, tenant, parent, selector or trace')
    require(packet['accessor'] == ('generic' if sdk in GENERIC else 'resource'), 'Wrong SDK artifact accessor')
    value = row['reply']
    if route == CONTENT and status == 200:
        require(row['mime'] == 'application/octet-stream' and packet['parsed'] == value,
                'SDK download differs from the native bytes')
        if contract:
            content = contract.document['paths'][route]['get']['responses']['200']['content']
            require(content.get(row['mime'], {}).get('schema') == {'type':'string','format':'binary'},
                    'Artifact download differs from the published binary contract')
    else:
        require(row['mime'] == 'application/json' and packet['parsed'] == (value if status == 200 else None),
                'Artifact JSON differs from the SDK view')
        if contract:
            require(contract.check(row, value, client=sdk)[:2] == (method, route), 'Wrong artifact JSON operation')
    if status == 404:
        require(value['error']['code'] == 'object_not_found' and
                all(secret not in json.dumps(value) for secret in (parent, ident) if secret),
                'Missing or foreign artifact disclosed owner data')
    return value


def page(value, entries):
    observed = value['data']
    require(value['object'] == 'list' and value['has_more'] is False and len(observed) == len(entries) and
            {v['id']:v for v in observed} == {v['id']:v for v in entries} and
            (value['first_id'], value['last_id']) == ((observed[0]['id'], observed[-1]['id']) if entries else (None,None)),
            'Artifact page lost, repeated or changed an entry')


def artifact_rows(packets, sdk, meta, sibling, remaining, binary, catalog, *, private_copy=False, contract=None):
    first, get, download, filtered, peer_list, peer_get, peer_download, peer_delete, wrong_parent, delete, gone, gone_bytes, last, repeat = packets
    sid, ident = meta['session_id'], meta['id']
    require(sid != sibling and meta in remaining and meta['object'] == 'agent.session.artifact'
            and meta['size_bytes'] == binary['bytes'], 'Artifact owner or recorded size differs')
    params = [('environment_id', meta['environment_id']), ('order','asc'), ('limit','1' if private_copy else '20')]

    def call(packet, method, route, *, parent=sid, **options):
        return artifact_call(packet, sdk, catalog, method, route, parent, ident=ident, contract=contract, **options)

    page(call(first, 'GET', LIST, query=params), remaining)
    require(call(get, 'GET', ITEM) == meta and call(download, 'GET', CONTENT) == binary,
            'Immutable artifact metadata or source bytes differ')
    page(call(filtered, 'GET', LIST, query=[('environment_id','env_other')]), [])
    for packet, method, route in ((peer_list,'GET',LIST), (peer_get,'GET',ITEM),
                                  (peer_download,'GET',CONTENT), (peer_delete,'DELETE',ITEM)):
        call(packet, method, route, role='peer', status=404)
    call(wrong_parent, 'GET', CONTENT, parent=sibling, status=404)
    require(call(delete, 'DELETE', ITEM) == dict(object='agent.session.artifact.deleted',id=ident,deleted=True),
            'Deletion was not acknowledged for the addressed artifact')
    call(gone, 'GET', ITEM, status=404)
    call(gone_bytes, 'GET', CONTENT, status=404)
    page(call(last, 'GET', LIST, query=[] if private_copy else params), [v for v in remaining if v['id'] != ident])
    call(repeat, 'DELETE', ITEM, status=404)
    return [packet['wire'] for packet in packets]


def workspace_reader(rows, catalog, contract):
    packets = iter(rows)

    def read(_):
        row = next(packets)
        return dict(wire=row, projection=row['sdk_projection'])

    return WorkspaceClient(PRODUCER, read, catalog, contract), packets


def produced_files(producer, clients, publication, catalog, contract=None):
    rows = producer['rows']
    owner, packets = workspace_reader(rows, catalog, contract)
    secondary = owner.call('sessions', 'create', rows[0]['body'], status=201)
    request = rows[1]['body']
    session = owner.call('sessions', 'create', request, status=201)
    sid, other, env = session['id'], secondary['id'], session['environment']['id']
    require(producer['sdk'] == PRODUCER and (sid, other, env) ==
            (producer['session'], producer['second'], producer['environment']) and sid != other and
            secondary['status'] == 'idle' and request['agent']['model'] == MODEL, 'Producer identity differs')
    names = {'/workspace/outputs/'+sdk+'-release.json' for sdk in clients}
    files = request['environment']['files']
    require(len(files) == len(names) and {v['path'] for v in files} == names and
            all(v['type'] == 'inline' for v in files), 'Workspace did not receive the six source files')
    blobs = {base64.b64decode(v['data'], validate=True) for v in files}
    require(len(blobs) == 1, 'Workspace documents differ')
    document, = blobs
    binary = fingerprint(document)
    require(binary == producer['source'] and json.loads(document) == publication, 'Source is not the published release record')
    revision = publication['publication_revision']
    tool, = request['agent']['tools']
    require(tool['name'] == 'read_release_record' and tool['type'] == 'function' and
            str(revision) not in request['input'] + request['agent']['instructions'], 'Model was given the tool answer')
    owner.ids['session_id'] = sid

    def settle(expected):
        for _ in range(12):
            status = owner.call('sessions','retrieve')
            if status['status'] == expected:
                return status
            require(status['status'] == 'in_progress', 'Unexpected turn transition')
        raise ValueError('Agent turn did not reach '+expected)

    action, = settle('requires_action')['required_actions']
    require(action == dict(type='function_call',turn_id=producer['turn'],call_id=producer['call'],
                           name=tool['name'],arguments={}), 'Tool call belongs to another turn')
    event = dict(type='agent.session.input.tool_result',call_id=action['call_id'],turn_id=action['turn_id'],
                 success=True,output=json.dumps(dict(publication_revision=revision)))
    owner.call('events','create',dict(events=[event]),status=202)
    settle('idle')
    history = owner.call('items','list', dict(limit=100,order='asc'))['data']
    user, call, output, response = history
    require(next(packets, None) is None and all(v['turn_id'] == action['turn_id'] for v in history) and
            user['role'] == 'user' and user['content'][0]['text'] == request['input'] and
            call['type'] == 'function_call' and call['name'] == tool['name'] and call['arguments'] == {} and
            output['type'] == 'function_call_output' and call['call_id'] == output['call_id'] == action['call_id'] and
            output['output'] == event['output'] and response['role'] == 'assistant' and
            [v['text'].strip() for v in response['content'] if v['type'] == 'output_text'] == producer['answer'] == [str(revision)],
            'Stored Agent history did not complete the original tool call and answer')
    listing = artifact_call(producer['initial'], PRODUCER, catalog, 'GET', LIST, sid,
                            query=(('limit','20'),('order','asc')), contract=contract)
    items = listing['data']
    require(len(items) == len({v['id'] for v in items}) == len(names) and {v['path'] for v in items} == names and
            all((v['session_id'], v['environment_id'], v['turn_id'], v['size_bytes']) ==
                (sid, env, action['turn_id'], binary['bytes']) for v in items), 'Wrong published turn artifacts')
    page(listing, items)
    return items, binary


def verify_cleanup(cleanup, producer, documents, catalog, contract=None):
    owner, packets = workspace_reader(cleanup['rows'], catalog, contract)
    require(cleanup['sdk'] == PRODUCER, 'Unexpected cleanup SDK')
    owner.ids['environment_id'] = producer['environment']
    files = owner.call('environment_files','list',dict(path='/workspace/outputs',limit=20,order='asc'))
    require(len(files['data']) == len(documents) and {f['path']:f['size_bytes'] for f in files['data']} ==
            {v['path']:v['size_bytes'] for v in documents}, 'Deleting artifacts also changed workspace sources')
    for sid in (producer['session'], producer['second']):
        owner.ids['session_id'] = sid
        require(owner.call('sessions','delete') == dict(id=sid, object='agent.session.deleted',deleted=True),
                'Session was not removed')
    require(next(packets, None) is None, 'Unexpected cleanup request')


def artifact_campaign(directory, clients, catalog, contract=None):
    proof, actors = issued_run(directory, 'serve-hosted-skill-archives-20261130', clients)
    publication = capture(directory.parent/'serve-hosted-skill-archives-20261130/delivery.json',
                          proof['release_sha256'])['publication']
    producer = actors[PRODUCER]['producer']
    documents, binary = produced_files(producer, clients, publication, catalog, contract)
    packets = [(PRODUCER, row) for row in (*producer['rows'], producer['initial']['wire'])]
    remaining = list(documents)
    for sdk in clients:
        actor = actors[sdk]
        item, = (v for v in remaining if v['path'] == '/workspace/outputs/'+sdk+'-release.json')
        require(actor['sdk'] == sdk and actor['resource'] == item, 'Artifact was assigned to another SDK')
        checked = artifact_rows(actor['packets'], sdk, item, producer['second'], remaining, binary, catalog, contract=contract)
        packets.extend((sdk,row) for row in checked)
        remaining.remove(item)
    cleanup = actors[PRODUCER]['cleanup']
    verify_cleanup(cleanup, producer, documents, catalog, contract)
    packets.extend((PRODUCER, r) for r in cleanup['rows'])
    result = finish(directory, 'agent-session-artifacts', proof, actors, packets, {'200':49,'201':2,'202':1,'404':48})
    require({r['trace']:r['status'] for _,r in result[1]} == proof['server_status'], 'Server dispositions differ')
    return result


def historical_artifacts(directory, clients, catalog, contract=None):
    proof = json.loads((directory/'issued-six-sdk.json').read_bytes())
    audit = capture(directory/'historical-six-sdk.json', proof['historical_sha256'])
    old = directory.parent/'serve-webhooks-20261124'
    original = capture(old/'pending-environment.json', audit['producer_sha256'])
    document = (old/'environment-delivery.json').read_bytes()
    binary = fingerprint(document)
    control = original['device']['pending']
    raw = audit['original_events'].encode()
    require(hashlib.sha256(raw).hexdigest() == original['raw_sha256']['pending-environment-business-01/create/run-wire.json']
            and control['runtime']['status'] == 'PASS' and control['sdk']['sdk'] == '7.47.0' and
            control['sdk']['answer'] == control['sdk']['independent_chat'] == '42' and
            (control['sdk']['release_sha256'], control['sdk']['bytes']) == (binary['sha256'],binary['bytes']) and
            json.loads(document)['publication']['publication_revision'] == audit['source_revision'] == 474,
            'Historical document or producing model run differs')
    connected, = (e for e in json.loads(raw) if e['type'] == 'agent.session.environment.connected')
    failed, = (e for e in json.loads(raw) if e['type'] == 'agent.session.environment.failed')
    item = audit['resource']
    require(connected['session_id'] == item['session_id'] and connected['environment']['id'] == item['environment_id']
            and item['path'] == '/workspace/outputs/published.json' and len(audit['original_files']) == 25
            and audit['model_starts'] == 0 and set(audit['actors']) == set(clients), 'Historical artifact owner or store differs')
    rows = [r for sdk in clients for r in artifact_rows(audit['actors'][sdk], sdk, item, failed['session_id'],
            [item],binary,catalog,private_copy=True,contract=contract)]
    require(len(rows) == len({r['trace'] for r in rows}) == 84, 'CPU validation repeated or lost an exchange')
    return rows
