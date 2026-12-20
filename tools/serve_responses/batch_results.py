"""Index downloaded q4t Batch JSONL after checking the entire input and both result files."""
import hashlib
import re

from .write_client import _parse_object, validate_batch_receipt

_INPUT_LIMIT = 200_000_000
_FILE_LIMIT = 8 << 30
_INPUT_LINE = 96 << 20
_RESULT_LINE = (192 << 20) + 65536
_ROW_ID = re.compile('batch_req_tool_run_[0-9a-f]{32}')
_REQUEST_ID = re.compile('req_tool_run_[0-9a-f]{32}')
_FIELDS = {'id', 'custom_id', 'response', 'error'}


def _check(ok, reason):
    if not ok:
        raise ValueError('Batch results: ' + reason)


def _text(value):
    return isinstance(value, str) and bool(value) and not re.search(r'[\ud800-\udfff]', value)


def _lines(source, *, size=None, expected=None):
    """Handle chunk reuse, split code points and an optional last LF only on input."""
    limit = _INPUT_LIMIT if size is None else size
    line_limit = _INPUT_LINE if size is None else _RESULT_LINE
    line = bytearray()
    total = 0
    digest = None
    if expected is not None:
        _check(isinstance(expected, str) and re.fullmatch('[0-9a-f]{64}', expected), 'invalid SHA-256')
        digest = hashlib.sha256()
    if isinstance(source, (bytes, bytearray)):
        source = (source,)
    for chunk in source:
        _check(isinstance(chunk, (bytes, bytearray)), 'expected byte chunks')
        total += len(chunk)
        _check(total <= limit, 'file too long')
        start = 0
        while start < len(chunk):
            nl = chunk.find(b'\n', start)
            end = len(chunk) if nl < 0 else nl + 1
            extra = int(nl >= 0 and size is None)
            _check(len(line) + end - start <= line_limit + extra, 'line too long')
            line.extend(memoryview(chunk)[start:end])
            start = end
            if nl >= 0:
                if digest is not None:
                    digest.update(line)
                yield line
                line = bytearray()
    if size is None:
        if line:
            if digest is not None:
                digest.update(line)
            yield line
    else:
        _check(total == size and not line, 'incomplete result file')
    _check(digest is None or digest.hexdigest() == expected, 'file digest mismatch')


def _model_name(value):
    return (_text(value) and len(value.encode()) <= 256
            and not re.search(r'[\x00-\x20\x7f]', value))


def _original(source, endpoint, model, count, expected):
    _check(_model_name(model), 'invalid batch model')
    positions = {}
    for raw in _lines(source, expected=expected):
        _check(len(positions) < count, 'extra input row')
        row = _parse_object(raw.decode('utf-8'))
        key, body = row.get('custom_id'), row.get('body')
        _check(row.keys() == {'custom_id', 'method', 'url', 'body'}
               and _text(key) and key not in positions and row['method'] == 'POST'
               and row['url'] == endpoint and isinstance(body, dict)
               and (body.get('stream') is None or body['stream'] is False), 'invalid input row')
        if endpoint in ('/v1/completions', '/v1/embeddings'):
            _check('model' in body, 'missing input model')
        requested = body.get('model', model)
        _check(_model_name(requested), 'invalid input model')
        # Generation echoes each row's alias. The other two plans resolve
        # aliases before building the response.
        echo = endpoint in ('/v1/chat/completions', '/v1/completions', '/v1/responses')
        external = None
        if (endpoint in ('/v1/chat/completions', '/v1/completions')
                and ('request_id' in body or 'cancel_token' in body)):
            external = body.get('request_id')
            token = body.get('cancel_token')
            _check(_text(external) and re.fullmatch('[A-Za-z0-9_-]{1,128}', external)
                   and not external.startswith(('chatcmpl-auto-', 'cmpl-auto-'))
                   and _text(token) and re.fullmatch('[0-9a-f]{64}', token), 'invalid row credentials')
        positions[key] = (len(positions), requested if echo else model, external)
    _check(len(positions) == count, 'missing input row')
    return positions


def _files(batch, files, ttl):
    pending = {}
    for lane, suffix in (('output', '_output.jsonl'), ('error', '_errors.jsonl')):
        ident = batch[lane + '_file_id']
        if ident is not None:
            pending[ident] = (lane, batch['id'] + suffix)
    plan = []
    for entry in files:
        _check(isinstance(entry, dict) and isinstance(entry.get('file'), dict)
               and 'chunks' in entry, 'expected File and byte chunks')
        file = entry['file']
        ident, size = file.get('id'), file.get('bytes')
        _check(_text(ident) and ident in pending, 'unexpected result file')
        lane, filename = pending.pop(ident)
        created, expires = file.get('created_at'), file.get('expires_at')
        _check(type(created) is int and type(expires) is int
               and 0 < created < expires < 2**53 and expires - created == ttl,
               'inconsistent result File expiry')
        _check(file.get('object') == 'file' and file.get('filename') == filename
               and file.get('purpose') == 'batch_output' and file.get('status') == 'processed'
               and type(size) is int and 0 < size <= _FILE_LIMIT, 'invalid result File metadata')
        plan.append((lane, ident, size, entry['chunks'], entry.get('sha256')))
    _check(not pending, 'missing result file')
    return plan


def _outcome(row, lane, endpoint, model, external, request_ids):
    response, error = row['response'], row['error']
    if response is None:
        _check(lane == 'error' and isinstance(error, dict) and error.keys() == {'code', 'message'}
               and _text(error['code']) and _text(error['message']), 'invalid row error')
        return None, None, None, error['code']
    _check(error is None and isinstance(response, dict)
           and response.keys() == {'request_id', 'status_code', 'body'}, 'invalid row response')
    ident, status, body = response['request_id'], response['status_code'], response['body']
    _check(_text(ident) and _REQUEST_ID.fullmatch(ident) and ident not in request_ids
           and type(status) is int and isinstance(body, dict), 'invalid response identity')
    request_ids.add(ident)
    if lane == 'error':
        problem = body.get('error')
        _check(400 <= status <= 599 and isinstance(problem, dict) and _text(problem.get('message'))
               and (problem.get('code') is None or _text(problem['code'])), 'invalid HTTP error')
        return ident, status, None, problem.get('code')
    _check(200 <= status < 300, 'error in output file')
    _check(body.get('model') == model, 'wrong response model')
    state = None
    if endpoint == '/v1/responses':
        state = body.get('status')
        _check(body.get('object') == 'response' and _text(body.get('id'))
               and re.fullmatch('resp_[0-9a-f]{32}', body['id']) and body['id'] not in request_ids
               and state in ('completed', 'failed', 'cancelled', 'incomplete')
               and isinstance(body.get('output'), list), 'invalid Responses terminal')
        # Execution tickets and Response IDs have disjoint native prefixes.
        request_ids.add(body['id'])
        finished = body.get('completed_at')
        _check((type(finished) is int and 0 < finished < 2**53) if state == 'completed'
               else finished is None, 'inconsistent Responses completion time')
        problem, details = body.get('error'), body.get('incomplete_details')
        _check((state == 'incomplete' and isinstance(details, dict) and
                details.get('reason') in (None, 'max_output_tokens', 'content_filter'))
               or (state != 'incomplete' and details is None), 'invalid incomplete response')
        if state == 'failed':
            _check(isinstance(problem, dict) and _text(problem.get('code'))
                   and isinstance(problem.get('message'), str), 'invalid failed response')
            return ident, status, state, problem['code']
        _check(problem is None, 'unexpected response error')
    else:
        _check(body.get('error') is None, 'unexpected response error')
        if endpoint in ('/v1/chat/completions', '/v1/completions'):
            expected = 'chat.completion' if endpoint == '/v1/chat/completions' else 'text_completion'
            _check(body.get('object') == expected and _text(body.get('id'))
                   and (external is None or body['id'] == external)
                   and isinstance(body.get('choices'), list) and body['choices'], 'invalid completion')
        elif endpoint == '/v1/embeddings':
            _check(body.get('object') == 'list' and isinstance(body.get('data'), list)
                   and body['data'], 'invalid embeddings')
        elif endpoint == '/v1/moderations':
            _check(isinstance(body.get('results'), list) and body['results'], 'invalid moderations')
    return ident, status, state, None


def index_batch_results(batch, *, request, batch_id, input_bytes, files, input_sha256=None):
    """Return byte references in original order, never a partial result or an execution grant.

    Pass a raw resource, its pinned ID and create body, the saved JSONL, and
    one {file, chunks} entry per download. Use trusted bytes for each File.
    Recheck the row digest (including LF) before parsing the endpoint body.
    """
    validate_batch_receipt(batch, request)
    status, endpoint = batch['status'], batch['endpoint']
    model = batch.get('model')
    counts = dict(batch['request_counts'])
    _check(batch_id == batch['id'] and status in ('completed', 'cancelled', 'expired')
           and counts['total'] > 0, 'expected a finalized batch with rows')
    plan = _files(batch, files, request.get('output_expires_after', {}).get('seconds', 2592000))
    positions = _original(input_bytes, endpoint, model, counts['total'], input_sha256)
    rows = [None] * len(positions)
    identifiers, requests = set(), set()
    for lane, ident, size, chunks, expected in plan:
        offset, previous, seen = 0, -1, 0
        for raw in _lines(chunks, size=size, expected=expected):
            row = _parse_object(raw.decode('utf-8'))
            key, rid = row.get('custom_id'), row.get('id')
            _check(row.keys() == _FIELDS and _text(key) and key in positions
                   and _text(rid) and _ROW_ID.fullmatch(rid) and rid not in identifiers, 'invalid result row')
            identifiers.add(rid)
            index, expected_model, external = positions[key]
            _check(index > previous and rows[index] is None, 'duplicate or out-of-order result')
            previous = index
            req, code, state, error = _outcome(row, lane, endpoint, expected_model, external, requests)
            rows[index] = dict(index=index, custom_id=key, id=rid, batch_id=batch_id, batch_status=status,
                               file_id=ident, lane=lane, offset=offset, bytes=len(raw),
                               sha256=hashlib.sha256(raw).hexdigest(), request_id=req,
                               status_code=code, response_status=state, error_code=error)
            offset += len(raw)
            seen += 1
        _check(seen == counts['completed' if lane == 'output' else 'failed'], 'result count mismatch')
    _check(all(rows), 'missing result row')
    return rows
