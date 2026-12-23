"""Exercise both directions of a Files handoff in an isolated release store.

The outer release driver owns package identity, process lifetime, lease, TLS
authentication, deadlines and metrics. These checks need no extra model runs.
Only the first submission of each test object may create it.
"""
import base64
from hashlib import md5, sha256
import json
import re

from tools.serve_audit.creation_recovery_matrix import fingerprint, require
from tools.serve_audit.file_receipt_matrix import CONFLICT, LOOKUP, PATHS, UNKNOWN


def _capabilities(caps):
    receipts = {}
    for name in ('files', 'uploads'):
        receipt = caps.get(name, {}).get('creation_receipt')
        require(isinstance(receipt, dict) and receipt.get('header') == 'Idempotency-Key'
                and receipt.get('lookup_query') == LOOKUP
                and receipt.get('missing_receipt') == UNKNOWN
                and receipt.get('retention_seconds') == 86400, 'Missing ' + name + ' receipts')
        receipts[name] = receipt
    require(receipts['uploads'].get('operations') == ['create', 'parts'] and
            receipts['uploads'].get('replay') == 'current_upload_or_pending_part' and
            receipts['files'].get('match') == 'same_client_key_metadata_and_file_bytes',
            'Unexpected creation receipt semantics')
    return receipts


def _live_receipts(caps):
    receipts = _capabilities(caps)
    uploads = caps['uploads']
    require(uploads.get('endpoint') == PATHS['upload'] and
            all(uploads.get(k) is True for k in ('create', 'parts', 'complete', 'cancel')),
            'Missing Upload operations for handoff')
    return receipts


def _unique_fields(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs), 'Duplicate handoff response field')
    return fields


def _body(action, payload, boundary):
    if isinstance(payload, dict):
        return 'application/json', json.dumps(payload, separators=(',', ':')).encode()
    marker = ('--' + boundary + '\r\nContent-Disposition: form-data; name="').encode()
    if action == 'file':
        header = (marker + b'purpose"\r\n\r\nuser_data\r\n' + marker +
                  b'file"; filename="answer.txt"\r\nContent-Type: text/plain')
    else:
        header = marker + b'data"; filename="row"'
    return ('multipart/form-data; boundary=' + boundary,
            header + b'\r\n\r\n' + payload + ('\r\n--' + boundary + '--\r\n').encode())


def _exercise(run_id, index, previous, ask):
    """Request plan shared by the live runner and deterministic trace review."""
    def data(side):
        raw = f'test handoff {side}\n'.encode()
        spec = dict(filename='merged.txt', purpose='user_data', mime_type='text/plain', bytes=len(raw))
        return dict(file=b'original ' + raw, upload=spec, part=raw)

    def post(side, action, ids, payload, *, lookup=True, error=None, peer=False):
        path = PATHS[action].format(upload_id=ids.get('upload'))
        if lookup:
            path += '?' + LOOKUP
        return ask(path, action, payload, f'{run_id}-{side}-{action}', error, peer)

    def check_file(value, payload, name):
        require(value['object'] == 'file' and value['filename'] == name and
                value['bytes'] == len(payload) and value['purpose'] == 'user_data' and
                value['status'] == 'processed' and re.fullmatch('file_[0-9a-f]{32}', value['id']),
                'Wrong file metadata')

    def complete(bundle, payload):
        fields = dict(part_ids=[bundle['part']['id']],
                      md5=md5(payload, usedforsecurity=False).hexdigest())
        path = PATHS['upload'] + '/' + bundle['upload']['id'] + '/complete'
        result = ask(path, 'complete', fields)
        require(result == dict(bundle['upload'], status='completed', file=result['file']),
                'Completion changed the original Upload')
        check_file(result['file'], payload, 'merged.txt')
        return result

    state = {}
    if index:
        side = index - 1
        original = previous[side]['created']
        ids = {name: value['id'] for name, value in original.items()}
        payloads = data(side)
        for action, payload in payloads.items():
            require(post(side, action, ids, payload) == original[action],
                    'Changed resource on handoff: ' + action)
            changed = (dict(payload, filename='other.txt') if action == 'upload'
                       else payload[:-1] + b'!')
            post(side, action, ids, changed, error=CONFLICT)
            post(side, action, ids, payload, peer=True, error=UNKNOWN)
        state['finished'] = complete(original, payloads['part'])
        for file, match in ((original['file'], 'file'), (state['finished']['file'], 'part')):
            require(ask('/v1/files/' + file['id'] + '/content') == payloads[match],
                    'File content changed on handoff')
    if index == 2:
        # An Upload finished by the fallback must stay closed on return.
        original = previous[0]['created']
        payloads = data(0)
        finished = previous[1]['finished']
        require(post(0, 'upload', {}, payloads['upload']) == finished, 'Upload status regressed')
        post(0, 'part', {'upload': original['upload']['id']}, payloads['part'],
             error='upload_not_pending')
        require(complete(original, payloads['part']) == finished, 'Repeated completion changed output')
    else:
        ids, created = {}, {}
        payloads = data(index)
        for action, payload in payloads.items():
            value = post(index, action, ids, payload, lookup=False)
            require(re.fullmatch(action + '_[0-9a-f]{32}', value['id']), 'Unexpected creation ID')
            ids[action], created[action] = value['id'], value
        check_file(created['file'], payloads['file'], 'answer.txt')
        upload, part = created['upload'], created['part']
        require(upload['object'] == 'upload' and upload['status'] == 'pending' and
                all(upload[k] == payloads['upload'][k] for k in ('bytes', 'filename', 'purpose')),
                'Wrong pending Upload')
        require(part['object'] == 'upload.part' and part['upload_id'] == ids['upload'],
                'Part belongs to another Upload')
        state['created'] = created
    return state


def _cancel_handoff(run_id, index, previous, state, ask):
    """Create a separate pending Upload per direction. Never repeat a cancel."""
    def inputs(side):
        raw = f'cancel {side}\n'.encode()
        return dict(filename='cancel.txt', purpose='user_data', mime_type='text/plain', bytes=len(raw)), raw

    def post(side, action, payload, upload=None, *, lookup=False, **options):
        path = PATHS[action].format(upload_id=upload)
        if lookup:
            path += '?' + LOOKUP
        return ask(path, action, payload, f'{run_id}-{side}-cancel-{action}', **options)

    if index:
        side = index - 1
        spec, raw = inputs(side)
        opened = previous[side]['cancelling']['upload']
        result = post(side, 'upload', spec, lookup=True)
        require(fingerprint(result) == fingerprint(dict(opened, status='cancelled')),
                'Lost cancellation not confirmed')
        state['cancelled'] = result
        post(side, 'part', raw, opened['id'], lookup=True, error='upload_not_pending')
        post(side, 'upload', spec, lookup=True, peer=True, error=UNKNOWN)
    if index == 2:
        # The first cancellation must also survive the return to primary.
        result = post(0, 'upload', inputs(0)[0], lookup=True)
        require(fingerprint(result) == fingerprint(previous[1]['cancelled']), 'Cancelled Upload reopened')
        return
    spec, raw = inputs(index)
    upload = post(index, 'upload', spec)
    created = upload.get('created_at')
    require(type(created) is int and created > 0 and type(upload.get('bytes')) is int and
            type(upload.get('expires_at')) is int and re.fullmatch('upload_[0-9a-f]{32}', upload['id']) and
            upload == dict(id=upload['id'], object='upload', status='pending', filename=spec['filename'],
                           purpose=spec['purpose'], bytes=len(raw), created_at=created, expires_at=created+3600),
            'Invalid Upload before cancellation')
    prior = [*previous, state]
    require(all(upload['id'] != row[key]['upload']['id'] for row in prior
                for key in ('created', 'cancelling') if key in row),
            'Cancellation target reuses an earlier Upload')
    part = post(index, 'part', raw, upload['id'])
    require(re.fullmatch('part_[0-9a-f]{32}', part['id']) and type(part.get('created_at')) is int and
            created <= part['created_at'] < created+3600 and
            part == dict(object='upload.part', id=part['id'], upload_id=upload['id'],
                         created_at=part['created_at']), 'Invalid Part before cancellation')
    state['cancelling'] = dict(upload=upload, part=part)
    ask(PATHS['upload'] + '/' + upload['id'] + '/cancel', 'cancel')


FORMAT = 'q4t-file-handoff-v2'
REQUESTS = (6, 21, 19)


def _step(run_id, previous, exchange, *, current):
    requests = []
    index = len(previous)

    def ask(path, action=None, payload=None, key=None, error=None, peer=False):
        headers = {}
        body = None
        if payload is not None:
            boundary = f'form-{index}-{len(requests)}'
            headers['Content-Type'], body = _body(action, payload, boundary)
        if key:
            headers['Idempotency-Key'] = key
        tenant = 'beta' if peer else 'alpha'
        lost = action == 'cancel'
        method = 'POST' if body is not None or lost else 'GET'
        request = dict(tenant=tenant, method=method, path=path, headers=headers,
                       sha256=sha256(body or b'').hexdigest())
        if lost:
            request['discard_body'] = True
        status, retry, raw = exchange(request, body)
        require(type(status) is int, 'Invalid HTTP status')
        if lost:
            require(status == 200 and raw is None, 'Expected lost cancellation body after 200')
            requests.append(dict(request=request, status=status, retry=retry, body=None))
            return
        require(isinstance(raw, bytes) and len(raw) <= 65536 and status == (409 if error else 200),
                'Unexpected handoff response')
        requests.append(dict(request=request, status=status, retry=retry,
                             body=base64.b64encode(raw).decode('ascii')))
        if method == 'GET':
            return raw
        result = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_fields)
        if error:
            require(retry == 'false' and isinstance(result, dict) and set(result) == {'error'},
                    'Unexpected handoff refusal')
            detail = result['error']
            require(isinstance(detail, dict) and set(detail) == {'type', 'param', 'code', 'message'} and
                    detail['code'] == error and detail['type'] == 'conflict_error' and
                    detail['param'] is None and isinstance(detail['message'], str) and detail['message'],
                    'Unexpected handoff refusal fields')
            if peer:
                # A tenant with no receipt gets no details of the owner's result.
                require(error == UNKNOWN and detail['message'] ==
                        'Automatic retry skipped. Check the previous write before resubmitting',
                        'Unexpected peer refusal message')
        return result

    state = _exercise(run_id, index, previous, ask)
    if current:
        _cancel_handoff(run_id, index, previous, state, ask)
        require(len(requests) == REQUESTS[index], 'Unexpected current handoff budget')
    ids = []
    for stage in [*previous, state]:
        ids.extend(item['id'] for item in stage.get('created', {}).values())
        ids.extend(item['id'] for item in stage.get('cancelling', {}).values())
        if 'finished' in stage:
            ids.append(stage['finished']['file']['id'])
    require(len(ids) == len(set(ids)), 'A distinct write reused a resource ID')
    return requests, state


def _review(run_id, stages, *, current):
    require(re.fullmatch('[0-9a-f]{32}', run_id) and len(stages) <= 3, 'Bad handoff run or stage')
    previous = []
    for stage in stages:
        require(stage.get('format') == FORMAT if current else 'format' not in stage,
                'Wrong file handoff format')
        require(stage['run_id'] == run_id and type(stage['index']) is int and
                stage['index'] == len(previous), 'Mixed handoff stages')
        _capabilities({k: dict(creation_receipt=v) for k, v in stage['receipts'].items()})
        rows = iter(stage['requests'])

        def replay(request, body):
            row = next(rows, None)
            require(row is not None and row['request'] == request, 'Wrong request or missing operation')
            if request.get('discard_body'):
                require(row['request']['discard_body'] is True and row['body'] is None,
                        'Cancellation response was not dropped')
                return row['status'], row['retry'], None
            require(isinstance(row['body'], str), 'Missing response body')
            return row['status'], row['retry'], base64.b64decode(row['body'], validate=True)

        expected, state = _step(run_id, previous, replay, current=current)
        require(expected == stage['requests'], 'Unexpected extra requests')
        previous.append(state)
    return previous


def exercise(run_id, stages, capabilities, send, *, cancel=None):
    """Call once per start with the prior records and the current server's capabilities.

    send(tenant, method, path, headers, body) adds the TLS prefix and credentials
    and returns (status, X-Should-Retry or None, bytes) without retrying.
    cancel takes the same arguments and must close the response after the
    headers without reading its body. Return None in place of the bytes.
    """
    require(len(stages) < 3, 'Handoff already finished')
    receipts = _live_receipts(capabilities)
    previous = _review(run_id, stages, current=True)
    require(callable(cancel) and callable(send), 'Need explicit lost cancellation transport')

    def exchange(request, body):
        transmit = cancel if request.get('discard_body') else send
        return transmit(request['tenant'], request['method'], request['path'],
                        request['headers'].copy(), body)

    requests, _ = _step(run_id, previous, exchange, current=True)
    return dict(format=FORMAT, run_id=run_id, index=len(previous), receipts=receipts, requests=requests)


def review(stages):
    """Replay archived traces too. Only review_pair can qualify a new handoff."""
    require(len(stages) == 3, 'Incomplete handoff')
    return _review(stages[0]['run_id'], stages, current='format' in stages[0])


def review_pair(packages, executions, capability_wires):
    """Bind the three traces to the release driver's verified plan and actual boots."""
    roles = ('primary', 'fallback', 'primary')
    require(set(packages) == set(roles) and len(executions) == len(capability_wires) == 3,
            'Expected two package pins and three starts')
    require(packages['primary']['manifest_sha256'] != packages['fallback']['manifest_sha256'],
            'Expected distinct manifests')
    stages = []
    for role, boot, wire in zip(roles, executions, capability_wires, strict=True):
        package = packages[role]
        require(boot['role'] == package['role'] == role and boot['status'] == 'PASS'
                and type(boot['starts']) is int and boot['starts'] == 1
                and type(boot['model_exit']) is int and boot['model_exit'] == 0
                and boot['ports_free'] is True and boot['registered_unchanged'] is True,
                'Boot order or cleanup mismatch')
        for key, pin in (('manifest', 'manifest_sha256'), ('engine', 'binary'),
                         ('protocol', 'protocol'), ('ingress', 'ingress_sha256')):
            require(re.fullmatch('[0-9a-f]{64}', package[pin]) and boot[key] == package[pin],
                    'Wrong package ' + key)
        require(sha256(wire).hexdigest() == boot['capabilities'], 'Mismatched live capabilities')
        stage = boot['business']['file_receipts']
        require(_live_receipts(json.loads(wire, object_pairs_hook=_unique_fields)) == stage['receipts'], 'Wrong live receipt capabilities')
        require(type(boot['http_calls']) is int and boot['http_calls'] >= len(stage['requests']),
                'Handoff requests missing from release counts')
        stages.append(stage)
    return _review(stages[0]['run_id'], stages, current=True)
