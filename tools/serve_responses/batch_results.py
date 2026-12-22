"""Index downloaded q4t Batch JSONL after checking the entire input and both result files."""
from decimal import Decimal
import hashlib
import math
import re

from .write_client import (
    _FileContent, _batch_file_bytes, _batch_request, _download_file,
    _download_file_async, _parse_object, _single_request_client, read_batch_snapshot, read_batch_snapshot_async,
    validate_batch_receipt,
)

_INPUT_LIMIT = 200_000_000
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


def _original(source, endpoint, model, count, expected, bind_inputs):
    _check(_model_name(model), 'invalid batch model')
    positions = {}
    offset = 0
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
        binding = None
        if bind_inputs:
            binding = dict(endpoint=endpoint, model=requested, input_offset=offset,
                           input_bytes=len(raw), input_sha256=hashlib.sha256(raw).hexdigest())
        positions[key] = (len(positions), requested if echo else model, external, binding)
        offset += len(raw)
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
        ident = file.get('id')
        _check(_text(ident) and ident in pending, 'unexpected result file')
        lane, filename = pending.pop(ident)
        size = _batch_file_bytes(file, ident, filename, ttl)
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


def index_batch_results(batch, *, request, batch_id, input_bytes, files,
                        input_sha256=None, bind_inputs=False):
    """Return byte references in original order, never a partial result or an execution grant.

    Pass a raw resource, its pinned ID and create body, the saved JSONL, and
    one {file, chunks} entry per download. Use trusted bytes for each File.
    Recheck the row digest (including LF) before parsing the endpoint body.
    For Chat and Responses use bind_inputs=True to also pin the original
    input line for read_batch_generation, including its LF if present.
    """
    validate_batch_receipt(batch, request)
    status, endpoint = batch['status'], batch['endpoint']
    _check(type(bind_inputs) is bool and (not bind_inputs or endpoint in
           ('/v1/chat/completions', '/v1/responses')), 'expected Chat or Responses input binding')
    model = batch.get('model')
    counts = dict(batch['request_counts'])
    _check(batch_id == batch['id'] and status in ('completed', 'cancelled', 'expired')
           and counts['total'] > 0, 'expected a finalized batch with rows')
    plan = _files(batch, files, request.get('output_expires_after', {}).get('seconds', 2592000))
    positions = _original(input_bytes, endpoint, model, counts['total'], input_sha256, bind_inputs)
    return _index_rows(batch_id, status, endpoint, counts, plan, positions)


def _index_rows(batch_id, status, endpoint, counts, plan, positions):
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
            index, expected_model, external, binding = positions[key]
            _check(index > previous and rows[index] is None, 'duplicate or out-of-order result')
            previous = index
            req, code, state, error = _outcome(row, lane, endpoint, expected_model, external, requests)
            rows[index] = dict(index=index, custom_id=key, id=rid, batch_id=batch_id, batch_status=status,
                               file_id=ident, lane=lane, offset=offset, bytes=len(raw),
                               sha256=hashlib.sha256(raw).hexdigest(), request_id=req,
                               status_code=code, response_status=state, error_code=error)
            if binding is not None:
                rows[index].update(binding)
            offset += len(raw)
            seen += 1
        _check(seen == counts['completed' if lane == 'output' else 'failed'], 'result count mismatch')
    _check(all(rows), 'missing result row')
    return rows


class _Downloads:
    """Snapshot caller inputs and preflight both files before requesting any content."""

    def __init__(self, request, input_bytes, input_sha256, file_digests, max_bytes):
        self.request = _batch_request(request)
        _check(type(max_bytes) is int and 0 < max_bytes < 2**53, 'invalid download budget')
        self.maximum = max_bytes
        _check(isinstance(input_bytes, (bytes, bytearray)) and 0 < len(input_bytes) <= _INPUT_LIMIT,
               'expected original input bytes')
        self.source = bytes(input_bytes)
        _check(isinstance(input_sha256, str) and hashlib.sha256(self.source).hexdigest() == input_sha256,
               'original input digest mismatch')
        self.first = isinstance(file_digests, str) and file_digests == 'from_origin'
        if not self.first:
            _check(isinstance(file_digests, dict) and 1 <= len(file_digests) <= 2,
                   'expected saved File digests or explicit from_origin')
            self.pinned = dict(file_digests)
            for key, value in self.pinned.items():
                _check(isinstance(key, str) and re.fullmatch('file_[0-9a-f]{32}', key) and
                       isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value), 'invalid File digest')
        self.files = []

    def prepare(self, snapshot):
        self.batch = batch = snapshot['batch']
        files = snapshot['files']
        count = batch['request_counts']['total']
        _check(files and count > 0, 'expected a finalized batch with rows and files')
        _check(self.first or self.pinned.keys() == {f['id'] for f in files}, 'incomplete File digest set')
        _check(sum(f['bytes'] for f in files) <= self.maximum, 'combined file budget exceeded')
        endpoint = batch['endpoint']
        self.positions = _original(self.source, endpoint, batch.get('model'), count, None,
                                   endpoint in ('/v1/chat/completions', '/v1/responses'))
        return [(f, _FileContent(f['id'], f['bytes'], None if self.first else self.pinned[f['id']],
                                 True, self.maximum, first_batch=self.first)) for f in files]

    def finish(self):
        batch = self.batch
        ttl = self.request.get('output_expires_after', {}).get('seconds', 2592000)
        plan = _files(batch, self.files, ttl)
        rows = _index_rows(batch['id'], batch['status'], batch['endpoint'], batch['request_counts'],
                           plan, self.positions)
        return dict(batch=batch, files=self.files, rows=rows,
                    verification='from_origin' if self.first else 'pinned')


def read_batch_results(client, request, *, batch_id, input_bytes, input_sha256, file_digests, max_bytes):
    """Read a finalized Batch once. Supply all pinned File digests or explicitly select 'from_origin'.

    max_bytes bounds the sum of downloaded payloads, excluding the input, index
    and parsing overhead. Observed first-read digests only bind future reads.
    """
    state = _Downloads(request, input_bytes, input_sha256, file_digests, max_bytes)
    client = _single_request_client(client, operation='file verification')
    snapshot = read_batch_snapshot(client, state.request, batch_id=batch_id)
    for file, transfer in state.prepare(snapshot):
        data = _download_file(client, transfer)
        state.files.append(dict(file=file, chunks=data, sha256=transfer.hash.hexdigest()))
    return state.finish()


async def read_batch_results_async(client, request, *, batch_id, input_bytes, input_sha256,
                                   file_digests, max_bytes):
    """Async read_batch_results. A failed stream never yields a partial result."""
    state = _Downloads(request, input_bytes, input_sha256, file_digests, max_bytes)
    client = _single_request_client(client, operation='file verification')
    snapshot = await read_batch_snapshot_async(client, state.request, batch_id=batch_id)
    for file, transfer in state.prepare(snapshot):
        data = await _download_file_async(client, transfer)
        state.files.append(dict(file=file, chunks=data, sha256=transfer.hash.hexdigest()))
    return state.finish()


def _generation_numbers(value):
    # The file reader preserves fractional tokens as Decimal. The endpoint
    # clients expect JSON numbers, including ordinary negative logprobs.
    # Use the same loss check as Node before handing over typed fields.
    if isinstance(value, Decimal):
        number = float(value)
        _check(math.isfinite(number) and Decimal(str(number)) == value, 'lossy generation number')
        if not number.is_integer():
            return number
        value = int(number)
    if type(value) is int:
        _check(abs(value) < 2**53, 'unsafe generation integer')
    elif isinstance(value, dict):
        for key, item in value.items():
            value[key] = _generation_numbers(item)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            value[i] = _generation_numbers(item)
    return value


def _bound_line(raw, size, digest, limit):
    _check(isinstance(raw, (bytes, bytearray)) and type(size) is int and
           0 < size == len(raw) <= limit, 'line length mismatch')
    # Hash and decode the same snapshot, even for a reusable input buffer.
    data = bytes(raw)
    _check(hashlib.sha256(data).hexdigest() == digest, 'line digest mismatch')
    return _generation_numbers(_parse_object(data.decode('utf-8')))


def read_batch_generation(ref, *, input_line, result_line, tool_history=None, mcp_approval_requests=None):
    """Read one indexed HTTP 200. Pass the trusted reference and both original byte ranges.

    Returns a checked Chat completion or a Responses resource, including
    refusals and non-answer states. Never authorizes or executes a tool.
    """
    _check(isinstance(ref, dict) and ref.get('lane') == 'output' and ref.get('status_code') == 200
           and ref.get('endpoint') in ('/v1/chat/completions', '/v1/responses'),
           'expected a bound HTTP 200 generation')
    src = _bound_line(input_line, ref.get('input_bytes'), ref.get('input_sha256'), _INPUT_LINE + 1)
    row = _bound_line(result_line, ref.get('bytes'), ref.get('sha256'), _RESULT_LINE)
    _check(src.get('url') == ref['endpoint'] and src.get('method') == 'POST' and
           src.get('custom_id') == row.get('custom_id') == ref.get('custom_id') and
           row.get('id') == ref.get('id'), 'row identity mismatch')
    request = src['body']
    model = ref.get('model')
    _check(_model_name(model) and request.get('model', model) == model, 'input model mismatch')
    outcome = _outcome(row, 'output', ref['endpoint'], model, request.get('request_id'), set())
    _check(outcome == tuple(ref.get(k) for k in ('request_id', 'status_code', 'response_status', 'error_code')),
           'indexed outcome mismatch')
    body = row['response']['body']
    if ref['endpoint'] == '/v1/responses':
        from .stream_client import read_response_resource
        return read_response_resource(body, request=request, tool_history=tool_history,
                                      mcp_approval_requests=mcp_approval_requests)
    from tools.examples import chat_client as chat
    _check(tool_history is None and mcp_approval_requests is None, 'unexpected Responses history')
    if 'request_id' not in request:
        _check(re.fullmatch('chatcmpl-auto-[0-9a-f]{32}', body['id']), 'unexpected generated Chat ID')
    parsed = chat.parse_completion(body)
    chat.validate_choice_count(request, parsed)
    chat.validate_output_receipts(request, parsed)
    chat.validate_tool_selection(request, parsed)
    return parsed
