"""Submit, cancel and read two tenants' project-record Batches through six SDKs."""
from urllib.parse import parse_qsl
import json
import re

from tools.serve_audit.agent_registry_business import MODEL, projection
from tools.serve_audit.batch_cancel_receipt import batch_input
from tools.serve_audit.producer_sdk_evidence import require
from tools.serve_audit.project_review_business import sdk_projection

ROLES = ('owner', 'peer')
FILE = re.compile(r'file_[0-9a-f]{32}')
BATCH = re.compile(r'batch_[0-9a-f]{32}')
TRACE = re.compile(r'req-[0-9a-f]{32}')


def document(publication):
    require(publication['status'] == 'PASS' and publication['desired'] == 'STOPPED',
            'Batch source must be a verified registered release')
    names = ('publication_revision', 'desired', 'engine', 'fallback', 'primary')
    return json.dumps({k: publication[k] for k in names}, sort_keys=True)


def source_file(publication, role, kind):
    require(role in ROLES and kind in ('query', 'withdrawal'), 'Unexpected input file')
    return batch_input(document(publication), MODEL, role+'-'+kind, 1 if kind == 'query' else 12)


def observe(send, command):
    packet = send(command)
    value = packet['parsed']
    if command['op'] == 'list' and isinstance(value, dict) and 'body' in value:
        page = value['body']
        require(value['data'] == page['data'] and value['has_more'] == page['has_more'],
                'SDK cursor properties differ from the Batch page')
        value = page
    return dict(wire=packet['wire'], accessor=packet['accessor'],
                sdk_projection=projection(sdk_projection(value)))


def scenario(clients, publication, files, exchange, catalog, pause):
    """Replayable sequence. An SDK may observe an intermediate state while the model is running."""
    revision = str(publication['publication_revision'])
    require(len(clients) == len(set(clients)) == 6 and set(files) == set(ROLES) and
            all(set(resources) == {'query', 'withdrawal'} for resources in files.values()),
            'Six clients and the four scoped source files are required')
    input_ids = [fid for resources in files.values() for fid in resources.values()]
    require(len(set(input_ids)) == 4 and all(FILE.fullmatch(fid) for fid in input_ids),
            'Batch input file IDs differ')
    rows = []
    seen = set()
    jobs = []
    cancelled = {}
    terminal = {}

    def call(client, role, op, ident=None, fields=None, status=200):
        fields = fields or {}
        verb = 'POST' if op in ('cancel', 'create') else 'GET'
        path = '/batches' + ('/' + ident if ident else '') + ('/cancel' if op == 'cancel' else '')
        route = '/batches' + ('/{batch_id}' if ident else '') + ('/cancel' if op == 'cancel' else '')
        command = dict(verb=verb, op=op, resource_path=['batches'], path=path,
                       role=role, ident=ident, fields=fields, expected_error=status if status >= 400 else None)
        packet = exchange(client, command)
        raw = packet['wire']
        lang, version = client.split('-', 1)
        require(packet['accessor'] == 'resource' and
                (raw['method'], raw['path'], raw['role'], raw['status'], raw['mime'], raw['beta'],
                 raw['lang'], raw['version']) ==
                (verb, '/v1'+path, role, status, 'application/json', None,
                 'python' if lang == 'python' else 'js', version) and
                catalog.match(raw, client=client) == (verb, route),
                'Unattributed Batch method or incorrect scoped transport')
        require(TRACE.fullmatch(raw['trace']) and raw['trace'] not in seen, 'Repeated Batch request')
        seen.add(raw['trace'])
        require(sorted(parse_qsl(raw['query'], strict_parsing=True)) ==
                (sorted((k, str(v)) for k,v in fields.items()) if op == 'list' else []) and
                (raw['body'] in (None, {}) if op == 'cancel' else raw['body'] ==
                 (fields if op == 'create' else None)), 'Batch arguments changed during transport')
        result = raw['reply']
        require(packet['sdk_projection'] == projection(sdk_projection(result if status == 200 else None)),
                'Typed SDK projection differs from its Batch wire response')
        if status == 404:
            require(result['error']['code'] == 'object_not_found' and ident not in json.dumps(result),
                    'Foreign Batch identity exposed')
        rows.append((client, raw))
        return result

    for index, writer in enumerate(clients):
        role = ROLES[index % 2]
        kind = 'query' if index < 2 else 'withdrawal'
        fields = dict(input_file_id=files[role][kind], completion_window='24h', endpoint='/v1/chat/completions',
                      metadata=dict(project='q4t', publication=revision, writer=writer, purpose=kind))
        created = call(writer, role, 'create', fields=fields)
        ident = created['id']
        require(BATCH.fullmatch(ident) and ident not in {j['id'] for j in jobs} and
                created['object'] == 'batch' and created['status'] == 'validating' and
                all(created[k] == v for k,v in fields.items()), 'Submitted project Batch differs')
        jobs.append(dict(id=ident, role=role, kind=kind, fields=fields))
        if kind == 'withdrawal':
            result = call(clients[(index+1) % 6], role, 'cancel', ident)
            require(result['id'] == ident and result['status'] in ('cancelling','cancelled') and
                    type(result['cancelling_at']) is int and result['cancelling_at'] > 0,
                    'Pending Batch did not accept cancellation')
            cancelled[ident] = result['cancelling_at']

        # Finish the submitted job before spending another admission slot.
        job = jobs[-1]
        expected = 'completed' if job['kind'] == 'query' else 'cancelled'
        for attempt in range(9):
            result = call(clients[(index+1) % 6], role, 'retrieve', ident)
            require(result['id'] == ident and result['object'] == 'batch' and
                    all(result[k] == v for k,v in job['fields'].items()), 'Reader received another Batch')
            if result['status'] == expected:
                break
            require(attempt < 8 and result['status'] in ('validating','in_progress','finalizing','cancelling'),
                    'Batch did not reach its expected terminal state')
            pause()
        if expected == 'completed':
            require(FILE.fullmatch(result['output_file_id']) and result['error_file_id'] is None and
                    result['request_counts'] == dict(total=1, completed=1, failed=0),
                    'Completed project row missing')
        else:
            require(result['cancelling_at'] == cancelled[ident] and result['cancelled_at'] >= cancelled[ident],
                    'Terminal cancellation timestamp changed')
        terminal[ident] = result

    for index, client in enumerate(clients):
        role, other = ROLES[index % 2], ROLES[(index+1) % 2]
        visible = {j['id'] for j in jobs if j['role'] == role}
        page = call(client, role, 'list', fields={'limit': 10})
        ids = [j['id'] for j in page['data']]
        require(page['object'] == 'list' and len(ids) == len(visible) == 3 and set(ids) == visible and
                page['has_more'] is False and page['first_id'] == ids[0] and page['last_id'] == ids[-1] and
                all(terminal[j['id']] == j for j in page['data']), 'Wrong owned Batch list')
        target = jobs[2 + index % 4]['id']
        require(jobs[2 + index % 4]['role'] == role, 'Cancellation role mismatch')
        call(client, other, 'cancel', target, status=404)
        require(call(client, role, 'cancel', target) == terminal[target],
                'Idempotent cancellation changed the terminal Batch')

    return dict(jobs=jobs, terminal=terminal, sdk_requests=len(rows))


def verify_output(content, role, publication):
    require(content.endswith(b'\n') and len(content.splitlines()) == 1, 'Incomplete Batch output file')
    result = json.loads(content)
    reply = result['response']
    require(result['custom_id'] == role+'-query-0' and result['error'] is None and
            reply['status_code'] == 200 and reply['request_id'] and
            reply['body']['choices'][0]['message']['content'].strip() == str(publication['publication_revision']),
            'Batch did not answer the original release question')
    return result
