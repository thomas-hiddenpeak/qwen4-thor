"""Validate the wire prefixes and cancellation of an already generating background response."""
import base64
from collections import Counter
import json
import re
from urllib.parse import parse_qsl, urlsplit

from .agent_registry_business import GENERIC, MODEL, projection
from .producer_sdk_evidence import capture, require
from .project_review_business import answer_text, sdk_projection
from .render_sdk_matrix import CATALOG, sha


OBSERVER = 'node-7.47.0'
RESPONSES = '/responses'
RETRIEVE = RESPONSES + '/{response_id}'
CANCEL = RETRIEVE + '/cancel'


def visible_prefix(wire, parsed, response_id=None, *, after=-1):
    """Compare complete native SSE frames with the events consumed before disconnect."""
    raw = base64.b64decode(wire['sse_base64'], validate=True)
    require(wire['mime'] == 'text/event-stream' and wire['status'] == 200 and
            0 < len(raw) <= 1 << 20 and b'data: [DONE]' not in raw, 'Invalid Responses event-stream prefix')
    frames = []
    # The client closes immediately after a text delta, possibly midway into the next frame.
    for block in re.split(br'\r?\n\r?\n', raw)[:-1]:
        name, data = None, []
        for line in block.splitlines():
            if line.startswith(b'event:'):
                require(name is None, 'Duplicate SSE event name')
                name = line[6:].lstrip(b' ').decode()
            elif line.startswith(b'data:'):
                data.append(line[5:].lstrip(b' '))
        if data:
            value = json.loads(b'\n'.join(data))
            require(name == value['type'], 'SSE frame name and data differ')
            frames.append(value)
    require(parsed and frames[:len(parsed)] == parsed and
            [v['sequence_number'] for v in parsed] == list(range(after + 1, after + 1 + len(parsed))),
            'SDK event prefix differs from the wire or the saved cursor')
    if after < 0:
        require(parsed[0]['type'] == 'response.created', 'Missing initial background response')
        created = parsed[0]['response']
        require(created['background'] is True and created['status'] in ('queued', 'in_progress'),
                'Response was already terminal or was not a background job')
        require(response_id in (None, created['id']), 'Initial response identity differs')
        response_id = created['id']
    require(isinstance(response_id, str) and response_id and all(v['response']['id'] == response_id
            for v in parsed if 'response' in v), 'Stream response identity differs')
    require(not any(v['type'] in ('response.completed', 'response.failed', 'response.incomplete',
                                  'response.cancelled', 'error') for v in parsed), 'Unexpected terminal before cancellation')
    delta = parsed[-1]
    require(delta['type'] == 'response.output_text.delta' and isinstance(delta['delta'], str) and delta['delta']
            and isinstance(delta['item_id'], str) and delta['item_id'], 'Missing actual visible model output')
    require(all(e['type'] != delta['type'] for e in parsed[:-1]), 'Client continued past its first text delta')
    return response_id, delta


def json_call(row, sdk, catalog, method, route, *, rid='', role='owner', status=200, contract=None):
    """Validate the addressed resource, its selected SDK model and the transmitted JSON body."""
    path, _, query = route.partition('?')
    body = row['body']
    require((row['method'], row['path'], row['query'], row['role'], row['status'], row['mime'], row['beta'])
            == (method, '/v1' + path.replace('{response_id}', rid), query, role, status, 'application/json', None)
            and row['schema'] == route and catalog.match(row, client=sdk) == (method, route),
            'JSON request target, selector, role or status differs')
    require(row['accessor'] == ('generic' if query and sdk in GENERIC else 'resource')
            and ((body is None and row['request_body_bytes'] == 0) or
                 (body is not None and row['request_body_bytes'] > 0)), 'SDK accessor or body length differs')
    value = row['reply']
    require(row['sdk_projection'] == projection(sdk_projection(value if status < 400 else None)),
            'JSON capture differs from the SDK view')
    if contract is not None:
        require(contract.check_sdk(row, value, client=sdk)[:2] == (method, route), 'Selected response contract differs')
    return value


def job_packets(job, sdk, selector, publication, catalog, contract=None):
    """Reconcile the two live streams, ownership, settled usage and the original partial output."""
    rid = job['id']
    query = '?beta=true' if selector == 'beta' else ''
    require(job['sdk'] == sdk and job['selector'] == selector and re.fullmatch(r'resp_[0-9a-f]{32}', rid),
            'Unexpected background response identity')
    create, *controls, resume, cancel, repeat, retrieve = job['rows']
    start = job['creation']
    wire = start['wire']
    meta = dict(work='release_readiness', sdk=sdk, selector=selector)
    require((wire['method'], wire['path'], wire['query'], wire['role'], wire['beta'], wire['accessor'])
            == ('POST', '/v1/responses', query.lstrip('?'), 'owner', None, 'generic' if query and sdk in GENERIC else 'resource')
            and create['id'] == rid and catalog.match(wire, client=sdk) == ('POST', RESPONSES + query)
            and all(create[k] == v for k,v in wire.items() if k != 'sse_base64'),
            'Streaming creation target or captured request differs')
    body = wire['body']
    require(wire['request_body_bytes'] > 0 and body['background'] is True and body['store'] is True
            and body['stream'] is True and body['stream_options'] == {'include_obfuscation': False}
            and body['model'] == MODEL and body['metadata'] == meta and
            json.loads(body['input'].split('\n', 1)[1]) == publication, 'Background release review request differs')
    _, first = visible_prefix(wire, start['parsed'], rid)
    require((create['last_sequence'], create['delta'], create['item_id']) ==
            (first['sequence_number'], first['delta'], first['item_id']), 'First visible token differs')

    if sdk == 'python-2.8.1' and query:
        malformed, peer = controls
        error = json_call(malformed, sdk, catalog, 'POST', CANCEL + query, rid=rid, status=400, contract=contract)['error']
        require(malformed['body'] == {} and (error['code'], error['param']) == ('invalid_request', 'body'),
                'Explicit JSON body accepted for a bodyless method')
    else:
        peer, = controls
    error = json_call(peer, sdk, catalog, 'POST', CANCEL + query, rid=rid, role='peer', status=404, contract=contract)['error']
    require(peer['body'] is None and error['code'] == 'object_not_found' and
            all(secret not in json.dumps(error) for secret in (rid, body['input'], meta['work'])), 'Foreign cancel disclosed the job')

    observed = job['resumption']
    exchange, = observed['exchanges']
    url = urlsplit(exchange['url'])
    require(observed['ok'] and not observed.get('error') and observed['sdk_version'] == OBSERVER.split('-',1)[1]
            and (exchange['method'], exchange['status'], exchange['trace'], exchange['content_type'].split(';')[0])
            == (resume['method'], resume['status'], resume['trace'], resume['mime']) and 'body' not in exchange
            and url.path == resume['path'] == '/v1/responses/' + rid and url.query == resume['query']
            and sorted(parse_qsl(url.query)) == sorted([('stream','true'), ('include_obfuscation','false'),
                                                        ('starting_after',str(first['sequence_number']))])
            and catalog.match(resume, client=OBSERVER) == ('GET', RETRIEVE), 'SDK did not resume from the consumed cursor')
    _, second = visible_prefix(dict(status=resume['status'], mime=resume['mime'], sse_base64=observed['wire_base64']),
                               observed['chunks'], rid, after=first['sequence_number'])
    require(observed['result'] == dict(id=rid, last_sequence=second['sequence_number'], subscriber_aborted=True)
            and (resume['last_sequence'], resume['item_id'], resume['delta']) ==
            (second['sequence_number'], first['item_id'], second['delta']) and second['item_id'] == first['item_id'],
            'Resumed model token or output item differs')

    value = json_call(cancel, sdk, catalog, 'POST', CANCEL + query, rid=rid, contract=contract)
    duplicate = json_call(repeat, sdk, catalog, 'POST', CANCEL + query, rid=rid, contract=contract)
    saved = json_call(retrieve, sdk, catalog, 'GET', RETRIEVE, rid=rid, contract=contract)
    require(all(r['body'] is None for r in (cancel, repeat, retrieve)) and value == duplicate == saved
            and value['id'] == rid and value['background'] is True and value['status'] == 'cancelled'
            and value['error'] is None and value['incomplete_details'] is None and value.get('completed_at') is None
            and value['metadata'] == meta, 'Cancellation did not settle idempotently on the same job')
    item, = (o for o in value['output'] if o['id'] == first['item_id'])
    text = ''.join(part['text'] for part in item['content'] if part['type'] == 'output_text')
    usage = value['usage']
    require(item['type'] == 'message' and item['status'] == 'in_progress' and text.startswith(first['delta'] + second['delta'])
            and usage['input_tokens'] > 0 and usage['output_tokens'] > 0
            and usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'], 'Cancelled output or usage was lost')
    return [(OBSERVER if row is resume else sdk, row) for row in job['rows']]


def foreground_packets(actor, publication, catalog, contract=None):
    sdk, rows = actor['sdk'], actor['rows']
    create, standard, beta, get = rows
    value = json_call(create, sdk, catalog, 'POST', RESPONSES, contract=contract)
    rid = value['id']
    require(sdk == 'python-3.55.1' and not value['background'] and value['status'] == 'completed' and
            json.loads(create['body']['input'].split('\n', 1)[1]) == publication and
            answer_text(value).strip() == str(publication['publication_revision']), 'Foreground model control differs')
    for row, query in ((standard, ''), (beta, '?beta=true')):
        error = json_call(row, sdk, catalog, 'POST', CANCEL + query, rid=rid, status=400, contract=contract)['error']
        require(row['body'] is None and error['code'] == 'response_not_background', 'Foreground cancel was accepted')
    require(get['body'] is None and json_call(get, sdk, catalog, 'GET', RETRIEVE, rid=rid, contract=contract) == value,
            'Cancel changed the foreground result')
    return [(sdk, row) for row in rows]


def json_mode_packets(first, catalog, contract=None):
    sdk = first['client']
    create, peer = first['rows']
    queued = json_call(create, sdk, catalog, 'POST', RESPONSES, contract=contract)
    rid = first['owner_job']
    require(sdk == 'python-2.8.1' and queued['id'] == rid and queued['background'] is True
            and queued['status'] == 'queued' and 'stream' not in create['body'], 'First job was not created in JSON mode')
    error = json_call(peer, sdk, catalog, 'POST', CANCEL, rid=rid, role='peer', status=404, contract=contract)['error']
    require(peer['body'] is None and error['code'] == 'object_not_found', 'Peer reached the initial job')
    sse = first['stream_packet']
    exchange, = sse['exchanges']
    url = urlsplit(exchange['url'])
    error = json.loads(base64.b64decode(sse['wire_base64'], validate=True))['error']
    row = dict(method=exchange['method'], path=url.path, query=url.query, status=exchange['status'], trace=exchange['trace'])
    require(first['observer'] == OBSERVER and sse['sdk_version'] == OBSERVER.split('-',1)[1] and sse['ok'] is False
            and url.path == '/v1/responses/'+rid and catalog.match(row, client=OBSERVER) == ('GET', RETRIEVE)
            and sorted(parse_qsl(url.query)) == [('include_obfuscation','false'), ('stream','true')]
            and (row['status'], sse['error']['status'], error['code'], error['param']) == (400, 400, 'invalid_request', 'stream')
            and all(error[k] == sse['error'][k] for k in ('code','param')), 'JSON-only background resume error differs')
    return [(sdk, create), (sdk, peer), (OBSERVER, row)]


def cancel_campaign(evidence, clients, catalog):
    directory = evidence / 'serve-sdk-routes-20261126'
    receipt = directory / 'background-cancel-20261130.json'
    proof = json.loads(receipt.read_bytes())
    issued = evidence / 'serve-hosted-skill-archives-20261130'
    delivery = capture(issued/'delivery.json', proof['release_sha256'])
    publication = delivery['publication']
    capacity = capture(issued/'capacity.json', delivery['evidence_sha256']['capacity.json'])
    require(publication['status'] == proof['status'] == 'PASS' and publication['desired'] == 'STOPPED'
            and (proof['revision'], proof['manifest'], proof['engine'], proof['ingress']) ==
            (publication['publication_revision'], publication['primary'], publication['engine'], capacity['ingress'])
            and proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256']
            and proof['protected_files'] == 20, 'Audited background release differs')
    wire = directory / 'background-cancel-wire-20261130.json'
    actors = capture(wire, proof['wire_sha256'])
    packets = json_mode_packets(actors['json_mode'], catalog)
    require([r['trace'] for _, r in packets] == actors['json_mode']['request_ids'], 'Original attempt was reassigned')
    jobs = actors['jobs']
    require(len(jobs) == 12 and {(j['sdk'],j['selector']) for j in jobs} ==
            {(sdk, mode) for sdk in clients for mode in ('standard','beta')}, 'Missing SDK or background selector')
    ids = {j['id'] for j in jobs}
    require(len(ids) == len(jobs) and ids == set(proof['released_jobs']) and actors['json_mode']['owner_job'] not in ids,
            'Duplicate job or missing scheduler release')
    for job in jobs:
        packets.extend(job_packets(job, job['sdk'], job['selector'], publication, catalog))
    packets.extend(foreground_packets(actors['foreground'], publication, catalog))
    chat = actors['independent_chat']
    row, = chat['requests']
    reply, = row['reply']['choices']
    require(chat['sdk'] == 'python-3.55.1' and catalog.match(row, client=chat['sdk']) == ('POST', '/chat/completions')
            and reply['message']['content'].strip() == '42' and reply['finish_reason'] == 'stop' and row['status'] == 200,
            'Independent model control failed')
    packets.append((chat['sdk'], row))
    for part, group, status, guard, code, recorded in zip(proof['runs'], (packets[:3], packets[3:]),
            ('FAIL','PASS'), ('COMMAND_FAILED','COMPLETED'), (1,0), (2,78), strict=True):
        run, lease = part['runtime'], part['lease']
        require((run['status'], run['recorded_requests'], run['starts'], run['model_exit']) == (status, recorded, 1, 0)
                and run['unchanged_default'] and run['ports_free'] and lease['samples'] > 0
                and (lease['status'], lease['backend'], lease['returncode'], lease['inherited']) == (guard,'nvml',code,True)
                and set(part['request_ids']) == {r['trace'] for _,r in group}, 'Background run or cleanup differs')
    codes = {r['trace']: r['status'] for _,r in packets}
    require(len(codes) == len(packets) == 81 and all(re.fullmatch(r'req-[0-9a-f]{32}', trace) for trace in codes)
            and codes == proof['server_status'] and Counter(codes.values()) == {200:64, 400:4, 404:13},
            'Background request IDs or dispositions differ')
    source = dict(revision=proof['revision'], proof_sha256=sha(receipt), requests_sha256=sha(wire), requests=len(packets),
                  method='live background cancellation, cursor resumption and persisted partial usage')
    return 'background-cancel-issued', packets, Counter(str(code) for code in codes.values()), source
