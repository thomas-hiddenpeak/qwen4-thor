"""Single-attempt SDK writes and explicit readback helpers."""
import base64
import hashlib
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from functools import partial, wraps
from inspect import iscoroutinefunction
import json
import math
import posixpath
import re
import struct
from threading import Lock
from typing import Optional, TypeVar
from urllib.parse import parse_qs, urlsplit

_Client = TypeVar('_Client')


def _beta_write(method, path, params):
    # Named beta resources embed the selector in the path. Do not allow a
    # second source of query parameters to replace it or add another one.
    if params:
        return False
    if method == 'DELETE':
        return re.fullmatch(r'/responses/resp_[A-Za-z0-9_-]{1,123}\?beta=true', path)
    return method == 'POST' and re.fullmatch(
        r'/responses(?:/compact|/input_tokens|/resp_[A-Za-z0-9_-]{1,123}/cancel)?\?beta=true',
        path)


def _explicit_response_headers(client):
    # Shipped independently in the reader and the write helper. Check both
    # sources, without changing any client defaults or request headers.
    for defaults in (getattr(client, '_custom_headers', None),
                     getattr(client, '_q4t_adapter_headers', None),
                     getattr(getattr(client, '_client', None), 'headers', None)):
        # SDK defaults also accept mapping-protocol objects such as Message.
        if hasattr(type(defaults), 'keys') and any(
                key.lower() in ('openai-beta', b'openai-beta') for key in defaults.keys()):
            return False
    return True


def _check_response_headers(client):
    if not _explicit_response_headers(client):
        raise ValueError('Remove the default OpenAI-Beta header before using Responses')


def _responses_path(path):
    # A gateway prefix can itself be named "responses". Match the resource
    # relative to the API root, including generic writes with a /v1 prefix.
    path = posixpath.normpath(path.partition('?')[0])
    return path.rpartition('/v1/')[2].lstrip('/').partition('/')[0] == 'responses'


def _check_response_target(method, path):
    # Generated resource methods and generic calls share the same ID limit.
    # Validate the original segment before the transport normalizes a URL.
    raw = path.partition('?')[0]
    normalized = posixpath.normpath(raw)
    if not any(re.match(r'/(?:v1/)?responses(?:/|$)', p) for p in (raw, normalized)):
        return
    suffix = ''
    if method == 'POST' and (raw.endswith('/cancel') or normalized.endswith('/cancel')):
        suffix = '/cancel'
    elif method != 'DELETE':
        return
    if not re.fullmatch(r'/(?:v1/)?responses/resp_[A-Za-z0-9_-]{1,123}' + suffix, raw):
        raise ValueError('Invalid response ID')


# The SDK can share an HTTP client across requests. Its default parameters
# may change and revert inside build_request. Compare the assembled query
# against the operation itself, keeping repeated values in their original order.
def _operation_query(client, options):
    query = urlsplit(str(getattr(options, 'url', ''))).query
    params = getattr(options, 'params', None)
    if not params:
        # A receipt can bind the exact spelling of the embedded query.
        return query
    from openai import Omit
    fields = {k: v for k, v in params.items() if not isinstance(v, Omit)}
    expected = parse_qs(query, keep_blank_values=True)
    expected.update(parse_qs(client.qs.stringify(fields), keep_blank_values=True))
    return expected


def _transport_headers(client):
    headers = getattr(getattr(client, '_client', None), 'headers', None)
    raw = getattr(headers, 'raw', None)
    return tuple(raw) if isinstance(raw, (list, tuple)) else None


def _pin_operation_defaults(client, scoped):
    # Independently packaged readers cannot import the write helper. Preserve
    # absent defaults too: SDK constructors can read the environment again.
    for name in ('project', 'organization'):
        if hasattr(client, name):
            setattr(scoped, name, getattr(client, name))
    headers = getattr(client, '_custom_headers', None)
    copied = getattr(scoped, '_custom_headers', None)
    if hasattr(type(headers), 'keys'):
        # Reject selectors introduced while copying before restoring the
        # original headers. Existing defaults still use the operation guards.
        if hasattr(type(copied), 'keys'):
            for key in copied.keys():
                if key in headers:
                    continue
                if key.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                    b'idempotency-key', b'x-stainless-retry-count'):
                    raise ValueError('Remove default operation headers before writing')
                if key.lower() in ('openai-beta', b'openai-beta'):
                    raise ValueError('Unexpected OpenAI-Beta on SDK copy')
        scoped._custom_headers = dict(headers)
    elif hasattr(type(copied), 'keys'):
        # A wrapper may expose SDK defaults only on its request copy. Take
        # the first visible snapshot, but keep checking the original mapping
        # for operation controls added during credential resolution.
        scoped._custom_headers = dict(copied)
        scoped._q4t_adapter_headers = copied
    prior = getattr(client, '_q4t_operation_headers', None)
    scoped._q4t_operation_headers = prior if isinstance(prior, tuple) else _transport_headers(scoped)


def _single_request_client(client, *, operation=None):
    # Keep this helper usable on its own, including with older reader packages.
    scoped = client.with_options(max_retries=0)
    request = getattr(scoped, 'request', None)
    if scoped is client or not callable(request):
        raise ValueError('Expected a private SDK request client')
    # with_options may share header mappings and always shares the HTTP
    # transport. Detach SDK defaults, and stop on changed transport defaults
    # before any later request, including after async key resolution.
    _pin_operation_defaults(client, scoped)
    original_headers = scoped._q4t_operation_headers

    def check_defaults():
        if original_headers is not None and _transport_headers(scoped) != original_headers:
            context = operation or 'SDK request'
            raise ValueError(f'Shared HTTP headers changed during {context}')
        base = str(getattr(scoped, 'base_url', ''))
        if ('?' in base or '#' in base or getattr(scoped, 'default_query', None)
                or getattr(getattr(scoped, '_client', None), 'params', None)):
            raise ValueError('Unexpected SDK query')

    check_defaults()
    # The supported SDKs budget a workload-identity 401 replay separately
    # from max_retries. Exhaust only that replay on this disposable copy.
    if getattr(scoped, '_workload_identity_auth', None) is not None:
        send = getattr(scoped, '_send_with_auth_retry', None)
        if not callable(send):
            raise ValueError('Cannot disable SDK authentication replay')
        scoped._send_with_auth_retry = partial(send, retried=True)
    # Resolve the actual path and recheck shared defaults after asynchronous
    # credential resolution. Keep the override on this disposable copy only.
    build = getattr(scoped, '_build_request', None)
    if callable(build):
        def checked(*args, **kwargs):
            check_defaults()
            expected = _operation_query(scoped, args[0] if args else kwargs.get('options'))
            request = build(*args, **kwargs)
            check_defaults()
            query = urlsplit(str(request.url)).query
            actual = query if isinstance(expected, str) else parse_qs(query, keep_blank_values=True)
            if actual != expected:
                raise ValueError('Unexpected SDK query')
            prefix = getattr(scoped.base_url, 'path', '').rstrip('/') + '/'
            if (_responses_path(request.url.path.removeprefix(prefix))
                    or '/v1/' in request.url.path and _responses_path(request.url.path)):
                _check_response_headers(scoped)
            return request

        scoped._build_request = checked
    return scoped


def _guard_operation_headers(client):
    """Guard a private SDK copy, including changes during async credential resolution."""
    def reject_defaults():
        for headers in (getattr(client, '_custom_headers', None),
                        getattr(client, '_q4t_adapter_headers', None),
                        getattr(getattr(client, '_client', None), 'headers', None)):
            if hasattr(type(headers), 'keys') and any(
                    k.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                  b'idempotency-key', b'x-stainless-retry-count') for k in headers.keys()):
                raise ValueError('Remove default operation headers before writing')

    reject_defaults()
    build = getattr(client, '_build_request', None)
    if callable(build):
        def checked(options, *args, **kwargs):
            request = build(options, *args, **kwargs)
            reject_defaults()
            # Compare the assembled wire with this operation, never a global key.
            headers = getattr(options, 'headers', None) or {}
            keys = [v.decode('ascii') if isinstance(v, bytes) else v for k, v in headers.items()
                    if k.lower() in ('idempotency-key', b'idempotency-key')]
            if (len(keys) > 1 or request.headers.get_list('idempotency-key') != keys
                    or request.headers.get_list('x-stainless-retry-count') != ['0']):
                raise ValueError('Unexpected SDK operation headers')
            return request

        client._build_request = checked
    return client


def _guard_response_method(method, consume):
    # Older SDKs interpolate the ID verbatim. By the time request() runs,
    # an ID ending in "?beta=true" looks like an explicit generic beta path.
    def check(response_id):
        if type(response_id) is not str or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', response_id):
            consume()
            raise ValueError('Invalid response ID')

    if iscoroutinefunction(method):
        @wraps(method)
        async def checked(response_id, *args, **kwargs):
            check(response_id)
            return await method(response_id, *args, **kwargs)
    else:
        @wraps(method)
        def checked(response_id, *args, **kwargs):
            check(response_id)
            return method(response_id, *args, **kwargs)
    return checked


def single_write_client(client: _Client) -> _Client:
    """Return a disposable OpenAI or AsyncOpenAI view for one write.

    Call a single generated method or a relative SDK POST/PUT/PATCH/DELETE.
    Use the original client for reads and closing the shared HTTP transport.
    A transport error leaves the outcome unknown. Reconcile before resubmitting.
    """
    scoped = _guard_operation_headers(_single_request_client(client))
    request = scoped.request
    # A failed attempt also consumes this view. Guard concurrent use before
    # returning an async coroutine or entering a synchronous transport.
    used = Lock()

    def consume():
        if not used.acquire(blocking=False):
            raise ValueError('Single-write client already used')

    def write(cast_to, options, *args, **kwargs):
        consume()
        method = str(options.method).upper()
        if method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            raise ValueError('Expected an SDK write')
        path = options.url
        if (not isinstance(path, str) or not path.startswith('/') or path.startswith('//')
                or '?' in path and not _beta_write(method, path, getattr(options, 'params', None))
                or any(ch in path for ch in ('#', '\\'))):
            raise ValueError('Expected a relative SDK resource path')
        if _responses_path(path):
            _check_response_headers(scoped)
        _check_response_target(method, path)
        # The SDK retry budget and HTTP redirect policy are independent.
        if not hasattr(options, 'max_retries') or not hasattr(options, 'follow_redirects'):
            raise ValueError('Cannot disable SDK retries and redirects')
        options.max_retries = 0
        options.follow_redirects = False
        return request(cast_to, options, *args, **kwargs)

    # A second SDK copy drops the request override. Configure the original
    # first, then create this view for the particular write.
    def reject_copy(*args, **kwargs):
        raise ValueError('Configure options before creating a single-write client')

    scoped.copy = scoped.with_options = reject_copy
    scoped.request = write
    # Install before the resource's raw/streaming wrappers capture methods.
    resource = getattr(scoped, 'responses', None)
    if resource is not None:
        if getattr(resource, '_client', None) is not scoped:
            raise ValueError('Expected a private Responses resource')
        for name in ('delete', 'cancel'):
            setattr(resource, name, _guard_response_method(getattr(resource, name), consume))
    return scoped


_BATCH_ENDPOINTS = (
    '/v1/responses', '/v1/chat/completions', '/v1/completions', '/v1/embeddings',
    '/v1/moderations', '/v1/images/generations', '/v1/images/edits', '/v1/videos',
)
_BATCH_TERMINAL = ('completed', 'cancelled', 'expired', 'failed')


def _batch_count(value, maximum=(1 << 53) - 1):
    return type(value) is int and 0 <= value <= maximum


def _request_integer(value, minimum, maximum):
    # An original JSON number such as 3.0 can arrive as a Python float.
    # Only the caller's creation body uses this check. Decode replies exactly.
    return ((type(value) is int or type(value) is float and value.is_integer())
            and minimum <= value <= maximum)


def _batch_text(value, maximum):
    return isinstance(value, str) and len(value) <= maximum and not re.search(r'[\ud800-\udfff]', value)


def _batch_lookup(request, key, capabilities):
    service = capabilities.get('batches') if isinstance(capabilities, dict) else None
    info = service.get('creation_receipt') if isinstance(service, dict) else None
    if (not isinstance(info, dict) or service.get('endpoint') != '/v1/batches'
            or info.get('header') != 'Idempotency-Key' or info.get('lookup_field') != 'q4t_replay_only'
            or info.get('lookup_value') is not True or info.get('retention_seconds') != 86400
            or info.get('match') != 'same_client_key_target_and_body'
            or info.get('replay') != 'current_resource'
            or info.get('missing_receipt') != 'stored_write_outcome_unknown'):
        raise ValueError('Batch creation lookup is unavailable')
    if (not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key)
            or not isinstance(request, dict)):
        raise ValueError('Invalid Batch lookup')
    body = _batch_request(request)
    headers = {'Idempotency-Key': key, 'X-Stainless-Raw-Response': 'true'}
    return dict(cast_to=object, body=dict(body, q4t_replay_only=True),
                options={'headers': headers, 'follow_redirects': False})


def _batch_request(request):
    if not isinstance(request, dict):
        raise ValueError('Invalid original Batch body')
    # Snapshot only the original wire fields. Omission and explicit null can
    # have different receipt hashes, even when the resulting resource agrees.
    body = dict(request)
    if (body.keys() - {'input_file_id', 'endpoint', 'completion_window', 'metadata', 'output_expires_after'}
            or not isinstance(body.get('input_file_id'), str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', body['input_file_id'])
            or body.get('endpoint') not in _BATCH_ENDPOINTS or body.get('completion_window') != '24h'):
        raise ValueError('Invalid original Batch body')
    metadata = body.get('metadata')
    if metadata is not None:
        if (not isinstance(metadata, dict) or len(metadata) > 16
                or any(not _batch_text(k, 64) or not _batch_text(v, 512) for k, v in metadata.items())):
            raise ValueError('Invalid Batch metadata')
        body['metadata'] = dict(metadata)
    if 'output_expires_after' in body:
        expiry = body['output_expires_after']
        if (not isinstance(expiry, dict) or expiry.keys() != {'anchor', 'seconds'}
                or expiry['anchor'] != 'created_at' or not _request_integer(expiry['seconds'], 3600, 2592000)):
            raise ValueError('Invalid Batch file expiry')
        body['output_expires_after'] = dict(expiry)
    return body


def _batch_usage(usage):
    if not isinstance(usage, dict):
        return False
    incoming, outgoing = usage.get('input_tokens'), usage.get('output_tokens')
    ins, outs = usage.get('input_tokens_details'), usage.get('output_tokens_details')
    return (_batch_count(incoming) and _batch_count(outgoing) and _batch_count(usage.get('total_tokens'))
            and usage['total_tokens'] == incoming + outgoing
            and isinstance(ins, dict) and _batch_count(ins.get('cached_tokens'), incoming)
            and isinstance(outs, dict) and _batch_count(outs.get('reasoning_tokens'), outgoing))


def _batch_receipt(value, body):
    invalid = ValueError('Inconsistent Batch creation receipt')
    if (not isinstance(value, dict) or value.get('object') != 'batch'
            or not isinstance(value.get('id'), str) or not re.fullmatch('batch_[0-9a-f]{32}', value['id'])
            or any(value.get(k) != body[k] for k in ('input_file_id', 'endpoint', 'completion_window'))
            or 'metadata' not in value or value['metadata'] != body.get('metadata')
            or not _batch_count(value.get('created_at')) or not value['created_at']
            or not _batch_count(value.get('expires_at')) or value['expires_at'] != value['created_at'] + 86400):
        raise invalid
    counts, status = value.get('request_counts'), value.get('status')
    if (status not in (*_BATCH_TERMINAL, 'validating', 'in_progress', 'finalizing', 'cancelling')
            or not isinstance(counts, dict) or counts.keys() != {'total', 'completed', 'failed'}
            or not all(_batch_count(n, 50000) for n in counts.values())):
        raise invalid
    total = counts['total']
    done = counts['completed'] + counts['failed']
    terminal = status in _BATCH_TERMINAL
    if (done > total or (terminal and done != total) or (status == 'validating' and total)
            or (status in ('in_progress', 'finalizing', 'completed') and not total)
            or ('model' in value) != bool(total)
            or (total and (not _batch_text(value['model'], 256) or not value['model']
                           or len(value['model'].encode()) > 256))
            or ('usage' in value and (not done or not _batch_usage(value['usage'])))):
        raise invalid
    for phase in (*_BATCH_TERMINAL, 'in_progress', 'finalizing', 'cancelling'):
        field = phase + '_at'
        if field in value and (not _batch_count(value[field]) or not value[field]):
            raise invalid
        if phase in _BATCH_TERMINAL and (field in value) != (status == phase):
            raise invalid
    # A cancel can arrive during finalization. The server keeps finalizing_at
    # while it drains and begins finalization again for the cancelled rows.
    if (('in_progress_at' in value) != bool(total)
            or (status == 'cancelling' and not total and 'finalizing_at' in value)
            or (status != 'cancelling' and ('finalizing_at' in value) !=
                (status == 'finalizing' or (terminal and total > 0)))
            or (status in ('cancelling', 'cancelled') and 'cancelling_at' not in value)
            or ('cancelling_at' in value and status not in ('cancelling', 'cancelled')
                and not (total and status in ('finalizing', 'failed')))):
        raise invalid
    if 'errors' not in value:
        raise invalid
    errors = value['errors']
    if status == 'failed':
        if (not isinstance(errors, dict) or errors.get('object') != 'list'
                or not isinstance(errors.get('data'), list) or not errors['data']):
            raise invalid
        for error in errors['data']:
            if (not isinstance(error, dict) or not isinstance(error.get('code'), str)
                    or not isinstance(error.get('message'), str)
                    or (error.get('param') is not None and not isinstance(error['param'], str))
                    or (error.get('line') is not None and
                        (not _batch_count(error['line']) or not error['line']))):
                raise invalid
        if total and (len(errors['data']) != 1
                      or error['code'] != 'batch_output_capacity_exceeded'
                      or error.get('line') is None or error['line'] > total):
            raise invalid
    elif errors is not None:
        raise invalid
    # A failed finalization can publish only a prefix of the output files.
    # Cancellation after execution can still return both output lanes.
    seen = {body['input_file_id']}
    for field, lane in (('output_file_id', 'completed'), ('error_file_id', 'failed')):
        if field not in value:
            raise invalid
        file = value[field]
        if file is None:
            if terminal and status != 'failed' and counts[lane]:
                raise invalid
        elif (not terminal or not counts[lane] or not isinstance(file, str)
              or not re.fullmatch('file_[0-9a-f]{32}', file) or file in seen):
            raise invalid
        else:
            seen.add(file)
    return value


def validate_batch_receipt(value: dict, request: dict) -> dict:
    """Check a raw Batch resource against the original creation request."""
    return _batch_receipt(value, _batch_request(request))


def _batch_file_bytes(file, ident, filename, ttl):
    created, expires = file.get('created_at'), file.get('expires_at')
    if (not _batch_count(created) or not created or not _batch_count(expires)
            or expires - created != ttl):
        raise ValueError('Inconsistent result File expiry')
    size = file.get('bytes')
    if (file.get('object') != 'file' or file.get('id') != ident
            or file.get('filename') != filename or file.get('purpose') != 'batch_output'
            or file.get('status') != 'processed' or not _batch_count(size, 8 << 30) or not size):
        raise ValueError('Invalid result File metadata')
    return size


def _batch_snapshot_plan(client, request, batch_id):
    if not isinstance(batch_id, str) or not re.fullmatch('batch_[0-9a-f]{32}', batch_id):
        raise ValueError('Expected original Batch ID')
    body = _batch_request(request)
    ttl = body.get('output_expires_after', {}).get('seconds', 2592000)
    return _single_request_client(client, operation='file verification'), body, ttl


def _batch_snapshot_task(result, body, batch_id):
    batch = _batch_receipt(_read_object(result), body)
    if batch['id'] != batch_id:
        raise ValueError('Unexpected Batch ID')
    # Failed finalization can expose a partial prefix. Preserve the job and
    # its diagnostics without selecting any of those files for consumption.
    plan = []
    if batch['status'] in ('completed', 'cancelled', 'expired'):
        for lane, suffix in (('output', '_output.jsonl'), ('error', '_errors.jsonl')):
            ident = batch[lane + '_file_id']
            if ident is not None:
                plan.append((ident, batch_id + suffix))
    return batch, plan


def read_batch_snapshot(client, request: dict, *, batch_id: str) -> dict:
    """Read one known job and its result File metadata. Never poll or download content."""
    scoped, body, ttl = _batch_snapshot_plan(client, request, batch_id)
    result = _get_raw(scoped, '/batches/' + batch_id, {})
    batch, plan = _batch_snapshot_task(result, body, batch_id)
    files = []
    for ident, filename in plan:
        file = _read_object(_get_raw(scoped, '/files/' + ident, {}))
        _batch_file_bytes(file, ident, filename, ttl)
        files.append(file)
    return dict(batch=batch, files=files)


async def read_batch_snapshot_async(client, request: dict, *, batch_id: str) -> dict:
    """Async variant. A failed read at any step propagates without a partial result."""
    scoped, body, ttl = _batch_snapshot_plan(client, request, batch_id)
    result = await _get_raw(scoped, '/batches/' + batch_id, {})
    batch, plan = _batch_snapshot_task(result, body, batch_id)
    files = []
    for ident, filename in plan:
        file = _read_object(await _get_raw(scoped, '/files/' + ident, {}))
        _batch_file_bytes(file, ident, filename, ttl)
        files.append(file)
    return dict(batch=batch, files=files)


def recover_batch_write(client, request: dict, *, key: str, capabilities: dict) -> dict:
    """Look up a lost Batch creation reply once. Return the current raw Batch."""
    options = _batch_lookup(request, key, capabilities)
    result = single_write_client(client).post('/batches', **options)
    return _batch_receipt(_read_object(result), options['body'])


async def recover_batch_write_async(client, request: dict, *, key: str, capabilities: dict) -> dict:
    """Async lookup without re-uploading the input or resubmitting the job."""
    options = _batch_lookup(request, key, capabilities)
    result = await single_write_client(client).post('/batches', **options)
    return _batch_receipt(_read_object(result), options['body'])


def _upload_capability(capabilities):
    service = capabilities.get('uploads') if isinstance(capabilities, dict) else None
    info = service.get('creation_receipt') if isinstance(service, dict) else None
    if (not isinstance(info, dict) or service.get('profile') != 'q4t-uploads-v1'
            or service.get('endpoint') != '/v1/uploads' or service.get('create') is not True
            or info.get('header') != 'Idempotency-Key' or info.get('retention_seconds') != 86400
            or info.get('lookup_query') != 'q4t_replay_only=true'
            or info.get('operations') != ['create', 'parts']
            or info.get('replay') != 'current_upload_or_pending_part'
            or info.get('missing_receipt') != 'stored_write_outcome_unknown'):
        raise ValueError('Upload creation lookup is unavailable')
    return service


def _upload_lookup(request, key, upload_id, capabilities):
    _upload_capability(capabilities)
    if (not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key)
            or not isinstance(request, dict)
            or upload_id is not None and (not isinstance(upload_id, str)
                                         or not re.fullmatch('upload_[0-9a-f]{32}', upload_id))):
        raise ValueError('Invalid Upload lookup')

    body = _upload_source(request)
    # Keep the lookup marker in JSON so a proxy cannot drop it with the query.
    headers = {'Idempotency-Key': key, 'X-Stainless-Raw-Response': 'true'}
    return dict(cast_to=object, body=dict(body, q4t_replay_only=True),
                options={'headers': headers, 'follow_redirects': False})


def _upload_source(request):
    if not isinstance(request, dict):
        raise ValueError('Invalid original Upload body')
    # Snapshot the exact fields bound by the service, including the original
    # MIME spelling. The media parameters are checked by the receipt hash.
    body = dict(request)
    purpose = body.get('purpose')
    if (body.keys() - {'bytes', 'filename', 'mime_type', 'purpose', 'expires_after'}
            or purpose not in ('assistants', 'batch', 'fine-tune', 'vision', 'user_data', 'evals')
            or not _request_integer(body.get('bytes'), 0, (200 << 20) if purpose == 'batch' else (8 << 30))
            or not _upload_text(body.get('filename'), 1024)
            or not _upload_text(body.get('mime_type'), 255)
            or purpose in ('batch', 'fine-tune') and not body['filename'].endswith('.jsonl')):
        raise ValueError('Invalid original Upload body')
    if 'expires_after' in body:
        expiry = body['expires_after']
        if (not isinstance(expiry, dict) or expiry.keys() != {'anchor', 'seconds'}
                or expiry['anchor'] != 'created_at' or not _request_integer(expiry['seconds'], 3600, 2592000)):
            raise ValueError('Invalid Upload file expiry')
        body['expires_after'] = dict(expiry)
    return body


def _upload_text(value, limit):
    return (_batch_text(value, limit) and 0 < len(value.encode('utf-8')) <= limit
            and '\0' not in value)


def _upload_receipt(value, body, upload_id):
    invalid = ValueError('Unexpected Upload receipt')
    fields = {'id', 'object', 'bytes', 'filename', 'purpose', 'created_at', 'status'}

    def matches(row, kind):
        return (row.get('object') == kind and isinstance(row.get('id'), str)
                and re.fullmatch(kind + '_[0-9a-f]{32}', row['id'])
                and _batch_count(row.get('bytes')) and _batch_count(row.get('created_at'))
                and row['created_at'] > 0
                and all(row.get(k) == body[k] for k in ('bytes', 'filename', 'purpose')))

    if (not matches(value, 'upload') or upload_id is not None and value['id'] != upload_id
            or not _batch_count(value.get('expires_at'))
            or value['expires_at'] != value['created_at'] + 3600):
        raise invalid
    status = value.get('status')
    if status != 'completed':
        if status not in ('pending', 'cancelled', 'expired') or value.keys() != fields | {'expires_at'}:
            raise invalid
        return value
    if value.keys() != fields | {'expires_at', 'file'}:
        raise invalid
    created = _processed_file(value['file'], body)['created_at']
    if not value['created_at'] <= created < value['expires_at']:
        raise invalid
    return value


def _processed_file(file, body, file_id=None):
    invalid = ValueError('Unexpected processed File receipt')
    fields = {'id', 'object', 'bytes', 'filename', 'purpose', 'created_at', 'status'}
    if (not isinstance(file, dict) or file.get('object') != 'file'
            or not isinstance(file.get('id'), str) or not re.fullmatch('file_[0-9a-f]{32}', file['id'])
            or file_id is not None and file['id'] != file_id
            or file.get('status') != 'processed' or not _batch_count(file.get('bytes'))
            or not _batch_count(file.get('created_at')) or not file['created_at']
            or any(file.get(k) != body[k] for k in ('bytes', 'filename', 'purpose'))):
        raise invalid
    ttl = body.get('expires_after', {}).get('seconds', 2592000 if body['purpose'] == 'batch' else 0)
    if ttl:
        fields.add('expires_at')
        if not _batch_count(file.get('expires_at')) or file['expires_at'] != file['created_at'] + ttl:
            raise invalid
    if file.keys() != fields:
        raise invalid
    return file


class _FileContent:
    """Keep the result private until the transfer and the digest both agree."""

    def __init__(self, file_id, expected_bytes, digest, collect, maximum, *, first_batch=False):
        if (not isinstance(file_id, str) or not re.fullmatch('file_[0-9a-f]{32}', file_id)
                or not _batch_count(expected_bytes, 8 << 30)
                or not (first_batch and collect and digest is None or
                        isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest))
                or collect and (not _batch_count(maximum) or expected_bytes > maximum)):
            raise ValueError('Expected original File ID, length, SHA-256 and sufficient budget')
        self.id = file_id
        self.size = expected_bytes
        self.digest = digest
        self.collect = collect
        self.received = 0
        self.hash = hashlib.sha256()
        self.data = None

    def open(self, client):
        scoped = _single_request_client(client)
        request = scoped.request
        path = '/files/'+self.id+'/content'

        def checked(cast_to, options, *args, **kwargs):
            if (options.method.upper() != 'GET' or options.url != path or
                    not hasattr(options, 'follow_redirects')):
                raise ValueError('Unexpected File download request')
            options.max_retries = 0
            options.follow_redirects = False
            return request(cast_to, options, *args, **kwargs)

        scoped.request = checked
        return scoped.files.with_streaming_response.content(
            self.id, extra_headers={'Accept-Encoding':'identity'})

    def start(self, response):
        h = response.headers
        media = h.get('content-type', '')
        length = h.get('content-length')
        transfer = h.get('transfer-encoding')
        if (response.status_code != 200 or 'content-range' in h or ',' in media
                or media.partition(';')[0].strip().lower() != 'application/octet-stream'
                or h.get('content-encoding', 'identity').strip().lower() != 'identity'
                or transfer is not None and (length is not None or transfer.strip().lower() != 'chunked')
                or length is not None and (not re.fullmatch('[0-9]+', length)
                                           or (length.lstrip('0') or '0') != str(self.size))):
            raise ValueError('Unexpected File representation or length')
        if self.collect:
            self.data = bytearray(self.size)

    def accept(self, chunk):
        if not isinstance(chunk, bytes) or self.received + len(chunk) > self.size:
            raise ValueError('Unexpected File content or length')
        end = self.received + len(chunk)
        self.hash.update(chunk)
        if self.collect:
            self.data[self.received:end] = chunk
        self.received = end

    def finish(self):
        if self.received != self.size or (self.digest is not None and self.hash.hexdigest() != self.digest):
            raise ValueError('File length or SHA-256 mismatch')
        if self.collect:
            return self.data
        return dict(file_id=self.id, bytes=self.received, sha256=self.digest)


def _download_file(client, read):
    with read.open(client) as response:
        read.start(response)
        for chunk in response.iter_bytes():
            read.accept(chunk)
    return read.finish()


async def _download_file_async(client, read):
    async with read.open(client) as response:
        read.start(response)
        async for chunk in response.iter_bytes():
            read.accept(chunk)
    return read.finish()


def verify_file_content(client, file_id: str, *, expected_bytes: int, sha256: str) -> dict:
    """Check one download without keeping the file in memory."""
    return _download_file(client, _FileContent(file_id, expected_bytes, sha256, False, None))


async def verify_file_content_async(client, file_id: str, *, expected_bytes: int, sha256: str) -> dict:
    return await _download_file_async(client, _FileContent(file_id, expected_bytes, sha256, False, None))


def read_verified_file(client, file_id: str, *, expected_bytes: int, sha256: str, max_bytes: int) -> bytearray:
    """Return the complete verified bytes within an explicit payload budget."""
    return _download_file(client, _FileContent(file_id, expected_bytes, sha256, True, max_bytes))


async def read_verified_file_async(client, file_id: str, *, expected_bytes: int,
                                   sha256: str, max_bytes: int) -> bytearray:
    return await _download_file_async(client, _FileContent(file_id, expected_bytes, sha256, True, max_bytes))


def _create_upload(client, request, key, capabilities):
    service = _upload_capability(capabilities)
    body = _upload_source(request)
    limit = service.get('max_bytes')
    if (not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key)
            or not _batch_count(limit, 8 << 30) or body['bytes'] > limit
            or service.get('expires_seconds') != 3600):
        raise ValueError('Invalid Upload key or advertised limits')
    result = single_write_client(client).uploads.with_raw_response.create(
        **body, extra_headers={'Idempotency-Key': key})
    return result, body


def _pending_upload(result, body):
    value = _upload_receipt(_read_object(result), body, None)
    # The same key can return a prior Upload, even a terminal one.
    if value['status'] != 'pending':
        raise ValueError('Upload is no longer pending. Check the original creation key')
    return value


def create_upload_once(client, request: dict, *, key: str, capabilities: dict) -> dict:
    """Submit a new keyed Upload once. Pending does not prove freshness."""
    return _pending_upload(*_create_upload(client, request, key, capabilities))


async def create_upload_once_async(client, request: dict, *, key: str, capabilities: dict) -> dict:
    """Submit once. For a lost reply use recover_upload_write_async instead."""
    result, body = _create_upload(client, request, key, capabilities)
    return _pending_upload(await result, body)


def _multipart_client(client, path, key, lookup):
    if not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key):
        raise ValueError('Invalid multipart operation key')
    scoped = single_write_client(client)
    build = scoped._build_request
    # Unlike the JSON Upload lookup, a dropped query would turn this into a
    # fresh creation. Verify the assembled SDK request before transport.
    target = str(scoped.base_url).rstrip('/') + path + ('?q4t_replay_only=true' if lookup else '')

    def checked(*args, **kwargs):
        wire = build(*args, **kwargs)
        if (wire.method != 'POST' or str(wire.url) != target
                or wire.headers.get_list('idempotency-key') != [key]
                or not wire.headers.get('content-type', '').lower().startswith('multipart/form-data; boundary=')):
            raise ValueError('Unexpected multipart request')
        return wire

    scoped._build_request = checked
    return scoped, dict(extra_headers={'Idempotency-Key': key},
                        extra_query={'q4t_replay_only': 'true'} if lookup else {})


def _file_transfer(client, request, key, capabilities, lookup, file_id):
    service = capabilities.get('files') if isinstance(capabilities, dict) else None
    info = service.get('creation_receipt') if isinstance(service, dict) else None
    if (not isinstance(info, dict) or service.get('profile') != 'q4t-files-v1'
            or service.get('endpoint') != '/v1/files' or service.get('create') is not True
            or service.get('multipart') is not True or info.get('header') != 'Idempotency-Key'
            or info.get('lookup_query') != 'q4t_replay_only=true' or info.get('retention_seconds') != 86400
            or info.get('match') != 'same_client_key_metadata_and_file_bytes'
            or info.get('missing_receipt') != 'stored_write_outcome_unknown'):
        raise ValueError('File creation receipt is unavailable')
    if file_id is not None and (not isinstance(file_id, str) or not re.fullmatch('file_[0-9a-f]{32}', file_id)):
        raise ValueError('Invalid original File ID')
    body = dict(request) if isinstance(request, dict) else {}
    data = body.pop('data', None)
    limit = service.get('max_file_bytes')
    if (type(data) is not bytes or 'bytes' in body or not _batch_count(limit, 512 << 20)
            or len(data) > limit):
        raise ValueError('Expected original File bytes')
    body = _upload_source(dict(body, bytes=len(data)))
    # The SDK escapes these name characters. Q4T keeps wire names verbatim.
    if (re.search(r'[\x00-\x1f"\\\x7f]', body['filename'])
            or not re.fullmatch('[!-~][ -~]*', body['mime_type'])
            or body['mime_type'].endswith(' ')):
        raise ValueError('Expected round-trippable File metadata')
    scoped, opts = _multipart_client(client, '/files', key, lookup)
    if 'expires_after' in body:
        opts['expires_after'] = dict(body['expires_after'], seconds=int(body['expires_after']['seconds']))
    reply = scoped.files.with_raw_response.create(file=(body['filename'], data, body['mime_type']),
                                                  purpose=body['purpose'], **opts)
    return reply, body


def create_file_once(client, request: dict, *, key: str, capabilities: dict) -> dict:
    """Submit one keyed File. Retain its original bytes and metadata."""
    reply, body = _file_transfer(client, request, key, capabilities, False, None)
    return _processed_file(_read_object(reply), body)


async def create_file_once_async(client, request: dict, *, key: str, capabilities: dict) -> dict:
    reply, body = _file_transfer(client, request, key, capabilities, False, None)
    return _processed_file(_read_object(await reply), body)


def recover_file_write(client, request: dict, *, key: str, capabilities: dict, file_id=None) -> dict:
    """Only look up the original keyed File. Never create on a miss."""
    reply, body = _file_transfer(client, request, key, capabilities, True, file_id)
    return _processed_file(_read_object(reply), body, file_id)


async def recover_file_write_async(client, request: dict, *, key: str, capabilities: dict, file_id=None) -> dict:
    reply, body = _file_transfer(client, request, key, capabilities, True, file_id)
    return _processed_file(_read_object(await reply), body, file_id)


def _part_transfer(client, data, upload_id, key, capabilities, lookup, part_id):
    service = _upload_capability(capabilities)
    limit = service.get('max_part_bytes')
    if (service.get('parts') is not True or not _batch_count(limit, 64 << 20)
            or type(data) is not bytes or len(data) > limit
            or not isinstance(upload_id, str) or not re.fullmatch('upload_[0-9a-f]{32}', upload_id)
            or part_id is not None and (not isinstance(part_id, str)
                                        or not re.fullmatch('part_[0-9a-f]{32}', part_id))):
        raise ValueError('Invalid Upload Part or unavailable receipt')
    scoped, opts = _multipart_client(client, '/uploads/' + upload_id + '/parts', key, lookup)
    return scoped.uploads.parts.with_raw_response.create(upload_id, data=data, **opts)


def _part_result(reply, upload_id, part_id=None):
    row = _read_object(reply)
    if (row.keys() != {'id', 'object', 'created_at', 'upload_id'} or row['object'] != 'upload.part'
            or row['upload_id'] != upload_id or not isinstance(row['id'], str)
            or not re.fullmatch('part_[0-9a-f]{32}', row['id'])
            or part_id is not None and row['id'] != part_id
            or not _batch_count(row['created_at']) or not row['created_at']):
        raise ValueError('Unexpected Upload Part receipt')
    return row


def add_upload_part_once(client, data: bytes, *, upload_id: str, key: str, capabilities: dict) -> dict:
    """Use a distinct key for every position, even when two parts have identical bytes."""
    reply = _part_transfer(client, data, upload_id, key, capabilities, False, None)
    return _part_result(reply, upload_id)


async def add_upload_part_once_async(client, data: bytes, *, upload_id: str, key: str, capabilities: dict) -> dict:
    reply = await _part_transfer(client, data, upload_id, key, capabilities, False, None)
    return _part_result(reply, upload_id)


def recover_upload_part(client, data: bytes, *, upload_id: str, key: str, capabilities: dict, part_id=None) -> dict:
    """Look up one pending Upload Part. The response does not contain the bytes."""
    reply = _part_transfer(client, data, upload_id, key, capabilities, True, part_id)
    return _part_result(reply, upload_id, part_id)


async def recover_upload_part_async(client, data: bytes, *, upload_id: str, key: str,
                                    capabilities: dict, part_id=None) -> dict:
    reply = await _part_transfer(client, data, upload_id, key, capabilities, True, part_id)
    return _part_result(reply, upload_id, part_id)


def _initial_upload(client, request, upload_id, action, completion=None):
    original = _upload_source(request)
    if not isinstance(upload_id, str) or not re.fullmatch(r'upload_[0-9a-f]{32}', upload_id):
        raise ValueError('Expected the original Upload ID')
    options = dict(cast_to=object, options={'headers': {'X-Stainless-Raw-Response': 'true'}})
    if action == 'complete':
        if not isinstance(completion, dict) or completion.keys() - {'part_ids', 'md5'}:
            raise ValueError('Expected the original Upload completion body')
        ids = completion.get('part_ids')
        if not isinstance(ids, list) or len(ids) > 8192 or (not ids and original['bytes']):
            raise ValueError('Expected an ordered Upload part list')
        # Repeated parts and ordering are significant. Do not deduplicate.
        body = {'part_ids': list(ids)}
        if any(not isinstance(v, str) or not re.fullmatch('part_[0-9a-f]{32}', v) for v in body['part_ids']):
            raise ValueError('Invalid Upload part ID')
        if 'md5' in completion:
            digest = completion['md5']
            if not isinstance(digest, str) or not re.fullmatch('[0-9a-fA-F]{32}', digest):
                raise ValueError('Invalid Upload md5')
            body['md5'] = digest
        options['body'] = body
    path = '/uploads/' + upload_id + '/' + action
    return single_write_client(client).post(path, **options), original


def _initial_upload_result(reply, original, upload_id, action):
    value = _upload_receipt(_read_object(reply), original, upload_id)
    if action == 'complete':
        if value['status'] != 'completed':
            raise ValueError('Expected a completed Upload and its file')
    elif value['status'] not in ('cancelled', 'expired'):
        raise ValueError('Unexpected Upload cancellation state')
    return value


def complete_upload_once(client, request: dict, *, upload_id: str, completion: dict) -> dict:
    """Submit the ordered parts once. Pass the original creation body as request."""
    reply, original = _initial_upload(client, request, upload_id, 'complete', completion)
    return _initial_upload_result(reply, original, upload_id, 'complete')


async def complete_upload_once_async(client, request: dict, *, upload_id: str, completion: dict) -> dict:
    """Async initial completion only. Never retry or look up implicitly."""
    reply, original = _initial_upload(client, request, upload_id, 'complete', completion)
    return _initial_upload_result(await reply, original, upload_id, 'complete')


def cancel_upload_once(client, request: dict, *, upload_id: str) -> dict:
    """Send one cancellation. Preserve expired uploads as expired."""
    reply, original = _initial_upload(client, request, upload_id, 'cancel')
    return _initial_upload_result(reply, original, upload_id, 'cancel')


async def cancel_upload_once_async(client, request: dict, *, upload_id: str) -> dict:
    """Async initial cancellation. Never retry or look up implicitly."""
    reply, original = _initial_upload(client, request, upload_id, 'cancel')
    return _initial_upload_result(await reply, original, upload_id, 'cancel')


def recover_upload_write(client, request: dict, *, key: str, upload_id: Optional[str],
                         capabilities: dict) -> dict:
    """Read the current Upload once. Pass None only for a lost creation ID."""
    options = _upload_lookup(request, key, upload_id, capabilities)
    result = single_write_client(client).post('/uploads', **options)
    return _upload_receipt(_read_object(result), options['body'], upload_id)


async def recover_upload_write_async(client, request: dict, *, key: str, upload_id: Optional[str],
                                     capabilities: dict) -> dict:
    """Async lookup using the create key, never a complete or cancel request."""
    options = _upload_lookup(request, key, upload_id, capabilities)
    result = await single_write_client(client).post('/uploads', **options)
    return _upload_receipt(_read_object(result), options['body'], upload_id)


def _completion_inputs(upload_id, file_id, sha256):
    # The existing lookup allows an unknown Upload ID for lost *creation*
    # replies. Completion always starts with a specific session.
    if (upload_id is None or not isinstance(sha256, str) or not re.fullmatch('[0-9a-f]{64}', sha256)
            or file_id is not None and (not isinstance(file_id, str)
                                        or not re.fullmatch('file_[0-9a-f]{32}', file_id))):
        raise ValueError('Expected Upload ID, known File ID or None, and original SHA-256')


def _completed_file_id(upload, file_id):
    if upload['status'] != 'completed' or file_id is not None and upload['file']['id'] != file_id:
        raise ValueError('Upload completion or File identity unconfirmed')
    return upload['file']['id']


def _completion_plan(client, request, key, upload_id, file_id, sha256, capabilities):
    _completion_inputs(upload_id, file_id, sha256)
    lookup = _upload_lookup(request, key, upload_id, capabilities)
    # All single-attempt views derive from the same private SDK settings.
    return _single_request_client(client, operation='file verification'), lookup


def verify_completed_upload(client, request: dict, *, key: str, upload_id: str,
                            file_id: Optional[str], sha256: str, capabilities: dict) -> dict:
    """Check the current completed upload and stream its file against the original digest.

    Use None only if the File ID was never received. This does not identify
    which completion attempt produced the file.
    """
    client, lookup = _completion_plan(client, request, key, upload_id, file_id, sha256, capabilities)
    result = single_write_client(client).post('/uploads', **lookup)
    upload = _upload_receipt(_read_object(result), lookup['body'], upload_id)
    ident = _completed_file_id(upload, file_id)
    content = verify_file_content(client, ident, expected_bytes=upload['bytes'], sha256=sha256)
    return dict(upload=upload, content=content)


async def verify_completed_upload_async(client, request: dict, *, key: str, upload_id: str,
                                       file_id: Optional[str], sha256: str, capabilities: dict) -> dict:
    """Async verify_completed_upload. Neither step resubmits the completion."""
    client, lookup = _completion_plan(client, request, key, upload_id, file_id, sha256, capabilities)
    result = await single_write_client(client).post('/uploads', **lookup)
    upload = _upload_receipt(_read_object(result), lookup['body'], upload_id)
    ident = _completed_file_id(upload, file_id)
    content = await verify_file_content_async(client, ident, expected_bytes=upload['bytes'], sha256=sha256)
    return dict(upload=upload, content=content)


# The original cancellation target selects one resource, never a list or a
# second cancellation. The GET establishes only its current visible state.
_CANCEL_TARGETS = (
    (r'/v1/batches/(batch_[A-Za-z0-9_-]{1,122})/cancel',
     ('batch',), None, 'cancelled',
     ('validating', 'in_progress', 'finalizing', 'cancelling'), ('completed', 'failed', 'expired')),
    (r'/v1/evals/(eval_[A-Za-z0-9_-]{1,123})/runs/(evalrun_[A-Za-z0-9_-]{1,120})/cancel',
     ('eval.run',), 'eval_id', 'canceled', ('queued', 'in_progress'), ('completed', 'failed')),
    (r'/v1/threads/(thread_[A-Za-z0-9_-]{1,121})/runs/(run_[A-Za-z0-9_-]{1,124})/cancel',
     ('thread.run',), 'thread_id', 'cancelled',
     ('queued', 'in_progress', 'requires_action', 'cancelling'), ('completed', 'failed', 'expired', 'incomplete')),
    (r'/v1/vector_stores/(vs_[A-Za-z0-9_-]{1,125})/file_batches/(vsfb_[A-Za-z0-9_-]{1,123})/cancel',
     ('vector_store.files_batch', 'vector_store.file_batch'), 'vector_store_id', 'cancelled',
     ('in_progress',), ('completed', 'failed')),
)


def _read_once(client, path, headers):
    return _get_raw(_single_request_client(client), path, headers)


def _get_raw(scoped, path, headers):
    # Inspect the wire response before SDK parsing discards duplicate names.
    options = dict(headers={**headers, 'X-Stainless-Raw-Response': 'true'},
                   max_retries=0, follow_redirects=False)
    return scoped.get(path, cast_to=object, options=options)


def _read_object(result, *, signed_vector_zero=False):
    return _parse_object(_response_text(result), signed_vector_zero=signed_vector_zero)


def _response_text(result, expected_media='application/json'):
    return _response_bytes(result, expected_media).decode('utf-8')


def _response_bytes(result, expected_media, *, allow_empty=False):
    wire = result.http_response
    h = wire.headers
    media = h.get('content-type', '')
    length = h.get('content-length')
    transfer = h.get('transfer-encoding')
    coding = [v.strip().lower() for v in h.get('content-encoding', 'identity').split(',')]
    if (wire.status_code != 200 or 'content-range' in h or ',' in media
            or media.partition(';')[0].strip().lower() != expected_media
            or (transfer is not None and (length is not None or transfer.strip().lower() != 'chunked'))
            or any(v not in ('gzip', 'x-gzip', 'br', 'deflate', 'zstd', 'identity') for v in coding)):
        raise ValueError('Unexpected status response')
    if length is not None:
        value = length.strip(' \t')
        # The SDK transport, not the decoded content, sees compressed sizes.
        size = value.lstrip('0') or '0'
        if (not re.fullmatch('[0-9]+', value) or (size == '0' and not allow_empty)
                or (all(v == 'identity' for v in coding) and size != str(len(wire.content)))):
            raise ValueError('Unexpected status response length')
    return wire.content


def _parse_object(text, *, signed_vector_zero=False):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError('Duplicate status response field')
        # Preserve negative zero in arrays only. Object members such as
        # embedding indices still use the ordinary exact integer contract.
        if signed_vector_zero:
            for key, field in pairs:
                if isinstance(field, Decimal) and field.is_zero():
                    value[key] = 0
        return value

    def invalid(_):
        raise ValueError('Invalid JSON number')

    def exact_number(text):
        # A native integer can retain decimal or exponent notation. Do not
        # round a fractional token into a valid timestamp or policy day.
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise ValueError('Invalid JSON number') from None
        if signed_vector_zero and value.is_zero() and value.is_signed():
            return value
        if 0 <= value <= (1 << 53) - 1 and value == value.to_integral_value():
            return int(value)
        return value

    def signed_integer(text):
        return Decimal(text) if text == '-0' else int(text)

    try:
        body = json.loads(text, object_pairs_hook=unique,
                          parse_constant=invalid, parse_float=exact_number,
                          parse_int=signed_integer if signed_vector_zero else int)
    except RecursionError:
        raise ValueError('Unexpected status response JSON') from None
    if not isinstance(body, dict):
        raise ValueError('Expected status response object')
    return body


def _result_model(request, expected_model):
    if not isinstance(request, dict) or 'input' not in request:
        raise ValueError('Expected a JSON request with input')
    if 'model' in request and (not isinstance(request['model'], str) or not request['model']):
        raise ValueError('Expected a model ID')
    if expected_model is not None and (not isinstance(expected_model, str) or not expected_model):
        raise ValueError('Expected a canonical model ID')
    return expected_model or request.get('model')


def _result_request(client, path, body):
    return single_write_client(client).post(
        path, cast_to=object, body=deepcopy(body), options={'headers': {'X-Stainless-Raw-Response': 'true'}})


def _embedding_plan(request, expected_model):
    model = _result_model(request, expected_model)
    native = model == 'qwen3-embedding-0.6b'
    width = 1024 if native else 2560
    dimensions = request.get('dimensions', width)
    encoding = request.get('encoding_format', 'base64')
    if ('model' not in request or encoding not in ('float', 'base64')
            or not _batch_count(dimensions, width) or dimensions < (32 if native else 1)):
        raise ValueError('Invalid embedding model, encoding or dimensions')

    inputs = request['input']
    if isinstance(inputs, str):
        inputs = [inputs]
    if not isinstance(inputs, list) or not inputs:
        raise ValueError('Expected embedding inputs')
    if type(inputs[0]) is int:
        inputs = [inputs]
    if len(inputs) > 2048:
        raise ValueError('Too many embedding inputs')
    tokens = None
    if not all(isinstance(v, str) and v for v in inputs):
        if not all(isinstance(v, list) and 1 <= len(v) <= 8192
                   and all(_batch_count(x) for x in v) for v in inputs):
            raise ValueError('Expected text or token ID sequences')
        tokens = sum(map(len, inputs))
        if tokens > 300000:
            raise ValueError('Too many embedding tokens')
    # Match the SDK default on the wire, including its numeric return type.
    return dict(request, encoding_format=encoding), (model, len(inputs), tokens, dimensions, encoding,
                                                    'encoding_format' not in request)


def _embedding_vector(encoded, size, encoding):
    if encoding == 'base64':
        if not isinstance(encoded, str) or len(encoded) != (size * 4 + 2) // 3 * 4:
            raise ValueError('Invalid embedding size')
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) != size * 4 or base64.b64encode(raw).decode() != encoded:
            raise ValueError('Invalid embedding encoding')
        vector = list(struct.unpack(f'<{size}f', raw))
    else:
        if (not isinstance(encoded, list) or len(encoded) != size
                or not all(type(x) in (int, Decimal) and -1 <= x <= 1 for x in encoded)):
            raise ValueError('Invalid embedding components')
        vector = list(map(float, encoded))
        if any(abs(v) in (0, 1) and original != v for v, original in zip(vector, encoded)):
            raise ValueError('Rounded embedding endpoint')
    # Use the normalization bound from the native business acceptance.
    if not all(-1 <= x <= 1 for x in vector) or abs(math.fsum(x*x for x in vector) - 1) >= 2e-6:
        raise ValueError('Invalid embedding norm')
    return vector


def _embedding_reply(result, plan):
    model, count, tokens, size, encoding, decode = plan
    data = _read_object(result, signed_vector_zero=encoding == 'float')
    maximum = min(300000, count * 8192)
    usage = data.get('usage')
    if (data.keys() != {'object', 'model', 'usage', 'data'} or data['object'] != 'list'
            or data['model'] != model or not isinstance(data['data'], list) or len(data['data']) != count
            or not isinstance(usage, dict) or usage.keys() != {'prompt_tokens', 'total_tokens'}
            or not all(_batch_count(n, maximum) and n >= count for n in usage.values())
            or usage['prompt_tokens'] != usage['total_tokens']
            or tokens is not None and usage['prompt_tokens'] != tokens):
        raise ValueError('Incomplete embedding result or inconsistent usage')
    for index, row in enumerate(data['data']):
        if (not isinstance(row, dict) or row.keys() != {'object', 'index', 'embedding'}
                or row['object'] != 'embedding' or type(row['index']) is not int or row['index'] != index):
            raise ValueError('Unexpected embedding index')
        vector = _embedding_vector(row['embedding'], size, encoding)
        if decode or encoding == 'float':
            row['embedding'] = vector
    return data


def create_embeddings(client, request: dict, *, expected_model: Optional[str] = None) -> dict:
    """Submit once. Validate every vector against the original q4t input order."""
    body, plan = _embedding_plan(request, expected_model)
    return _embedding_reply(_result_request(client, '/embeddings', body), plan)


async def create_embeddings_async(client, request: dict, *, expected_model: Optional[str] = None) -> dict:
    """Asynchronous counterpart for AsyncOpenAI."""
    body, plan = _embedding_plan(request, expected_model)
    return _embedding_reply(await _result_request(client, '/embeddings', body), plan)


_MODERATION_CATEGORIES = (
    'harassment', 'harassment/threatening', 'hate', 'hate/threatening',
    'illicit', 'illicit/violent', 'self-harm', 'self-harm/instructions',
    'self-harm/intent', 'sexual', 'sexual/minors', 'violence', 'violence/graphic',
)
_IMAGE_CATEGORIES = frozenset(_MODERATION_CATEGORIES[6:10] + _MODERATION_CATEGORIES[11:])


def _moderation_plan(request, expected_model):
    model = _result_model(request, expected_model)
    items = request['input']
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list) or not 1 <= len(items) <= 256:
        raise ValueError('Expected moderation inputs')
    if len(items) <= 32 and all(isinstance(v, str) for v in items):
        return model, len(items), True, False
    kinds = set()
    for part in items:
        if not isinstance(part, dict) or part.get('type') not in ('text', 'image_url'):
            raise ValueError('Expected one moderation content group')
        if part['type'] == 'text':
            if part.keys() != {'type', 'text'} or not isinstance(part['text'], str):
                raise ValueError('Invalid moderation text part')
        else:
            image = part.get('image_url')
            if (part.keys() != {'type', 'image_url'} or not isinstance(image, dict)
                    or image.keys() != {'url'} or not isinstance(image['url'], str) or not image['url']):
                raise ValueError('Invalid moderation image part')
        kinds.add(part['type'])
    return model, 1, 'text' in kinds, 'image_url' in kinds


def _moderation_reply(result, plan):
    model, count, text, image = plan
    data = _read_object(result)
    if (data.keys() != {'id', 'model', 'results'} or not _batch_text(data['id'], 128) or not data['id']
            or not isinstance(data['model'], str) or not data['model'] or re.search(r'[\ud800-\udfff]', data['model'])
            or model and data['model'] != model
            or not isinstance(data['results'], list) or len(data['results']) != count):
        raise ValueError('Incomplete moderation result')
    fields = ('categories', 'category_scores', 'category_applied_input_types')
    for row in data['results']:
        if (not isinstance(row, dict) or row.keys() != {'flagged', *fields}
                or not all(isinstance(row[f], dict) and row[f].keys() == set(_MODERATION_CATEGORIES)
                           for f in fields)):
            raise ValueError('Missing moderation category')
        flags, scores, applied = (row[f] for f in fields)
        for name, score in scores.items():
            types = (['text'] if text else []) + (['image'] if image and name in _IMAGE_CATEGORIES else [])
            if (applied[name] != types or type(score) not in (int, Decimal) or not 0 <= score <= 1
                    or not types and score != 0 or flags[name] is not (score >= 0.5)
                    or float(score) in (0, 0.5, 1) and score != float(score)):
                raise ValueError('Inconsistent moderation category')
            scores[name] = float(score)
        if row['flagged'] is not any(flags.values()):
            raise ValueError('Inconsistent moderation flag')
    return data


def create_moderation(client, request: dict, *, expected_model: Optional[str] = None) -> dict:
    """Check all q4t results before exposing a moderation decision."""
    plan = _moderation_plan(request, expected_model)
    return _moderation_reply(_result_request(client, '/moderations', request), plan)


async def create_moderation_async(client, request: dict, *, expected_model: Optional[str] = None) -> dict:
    """Asynchronous counterpart for AsyncOpenAI."""
    plan = _moderation_plan(request, expected_model)
    return _moderation_reply(await _result_request(client, '/moderations', request), plan)


def _decision_plan(request):
    model = _result_model(request, None)
    questions = request.get('questions')
    if not model or not isinstance(questions, list) or not 1 <= len(questions) <= 400:
        raise ValueError('Expected a model and Decision questions')
    plan = []
    for question in questions:
        if (not isinstance(question, dict) or question.get('type') not in ('predicate', 'choice', 'score')
                or 'name' in question and not isinstance(question['name'], str)):
            raise ValueError('Invalid Decision question')
        kind, options = question['type'], []
        if kind != 'predicate':
            choices = kind == 'choice'
            items = question.get('choices' if choices else 'levels')
            if not isinstance(items, list) or not 2 <= len(items) <= (255 if choices else 10):
                raise ValueError('Invalid Decision alternatives')
            for item in items:
                value = item.get('value' if choices else 'label') if isinstance(item, dict) else None
                if not isinstance(value, str) and not (choices and type(value) is bool):
                    raise ValueError('Invalid Decision alternative')
                options.append(value)
            if choices and len(set(options)) != len(options):
                raise ValueError('Duplicate Decision choice')
        plan.append((kind, question.get('name'), options))
    return model, plan


def _decision_number(value, maximum=1):
    if type(value) not in (int, Decimal) or not 0 <= value <= maximum:
        raise ValueError('Invalid Decision number')
    number = float(value)
    if number.is_integer() and value != number:
        raise ValueError('Rounded Decision number')
    return number


def _decision_answer(answer, question):
    kind, name, options = question
    if not isinstance(answer, dict) or 'name' not in answer or answer['name'] != name:
        raise ValueError('Unexpected Decision answer name')
    fields = {'name', 'type'}
    if answer.get('type') == 'refusal' and answer.keys() == fields:
        return
    if answer.get('type') != kind:
        raise ValueError('Unexpected Decision answer type')
    if kind == 'predicate':
        if answer.keys() != fields | {'probability'}:
            raise ValueError('Invalid Decision predicate')
        answer['probability'] = _decision_number(answer['probability'])
        return
    rows = answer.get('probabilities')
    if (answer.keys() != fields | {'confidence', 'probabilities', kind}
            or not isinstance(rows, list) or len(rows) != len(options)):
        raise ValueError('Incomplete Decision distribution')
    weights = []
    for i, (item, option) in enumerate(zip(rows, options)):
        if not isinstance(item, dict):
            raise ValueError('Invalid Decision probability')
        if kind == 'choice':
            if (item.keys() != {'value', 'probability'} or type(item['value']) is not type(option)
                    or item['value'] != option):
                raise ValueError('Decision choice order or type changed')
        elif (item.keys() != {'value', 'label', 'probability'} or type(item['value']) is not int
              or item['value'] != i or item['label'] != option):
            raise ValueError('Decision level order or label changed')
        item['probability'] = _decision_number(item['probability'])
        weights.append(item['probability'])
    if not math.isclose(math.fsum(weights), 1):
        raise ValueError('Invalid Decision probability mass')
    # Confidence uses the full vocabulary, not just the supplied alternatives.
    answer['confidence'] = _decision_number(answer['confidence'])
    if answer['confidence'] > max(weights) + 1e-8:
        raise ValueError('Inconsistent Decision confidence')
    if kind == 'choice':
        selected = answer['choice']
        # The project record check selects the first maximum in wire order.
        best = options[weights.index(max(weights))]
        if type(selected) is not type(best) or selected != best:
            raise ValueError('Decision choice differs from the best candidate')
    else:
        answer['score'] = _decision_number(answer['score'], len(options) - 1)
        if not math.isclose(answer['score'], math.fsum(i*p for i, p in enumerate(weights)), abs_tol=1e-8):
            raise ValueError('Inconsistent Decision score')


def _decision_reply(result, plan):
    model, questions = plan
    data = _read_object(result)
    usage = data.get('usage')
    if (data.keys() != {'model', 'answers', 'usage'} or data['model'] != model
            or not isinstance(data['answers'], list) or len(data['answers']) != len(questions)
            or not isinstance(usage, dict)
            or usage.keys() != {'input_tokens', 'input_tokens_details', 'output_tokens',
                               'output_tokens_details', 'total_tokens'}):
        raise ValueError('Incomplete Decision result')
    incoming, outgoing = usage['input_tokens_details'], usage['output_tokens_details']
    if (not isinstance(incoming, dict) or incoming.keys() != {'cached_tokens', 'cache_write_tokens'}
            or not isinstance(outgoing, dict) or outgoing.keys() != {'reasoning_tokens'}
            or not all(_batch_count(n, 2147483647) for n in (
                usage['input_tokens'], usage['output_tokens'], usage['total_tokens'],
                *incoming.values(), *outgoing.values()))
            or usage['input_tokens'] < len(questions) or usage['output_tokens'] != len(questions)
            or sum(incoming.values()) > usage['input_tokens'] or outgoing['reasoning_tokens'] != 0
            or usage['total_tokens'] != usage['input_tokens'] + usage['output_tokens']):
        raise ValueError('Inconsistent Decision usage')
    for answer, question in zip(data['answers'], questions):
        _decision_answer(answer, question)
    return data


def create_decision(client, request: dict) -> dict:
    """Check a direct q4t Decisions reply in question order. Preserve individual refusals."""
    plan = _decision_plan(request)
    return _decision_reply(_result_request(client, '/decisions', request), plan)


async def create_decision_async(client, request: dict) -> dict:
    """Asynchronous counterpart for AsyncOpenAI."""
    plan = _decision_plan(request)
    return _decision_reply(await _result_request(client, '/decisions', request), plan)


def _compute_request(client, operation, request, beta, multi_agent):
    if (operation not in ('input_tokens', 'compact') or not isinstance(request, dict)
            or type(beta) is not bool or type(multi_agent) is not bool):
        raise ValueError('Expected a Responses request and boolean beta and multi_agent selectors')
    path = '/responses/' + operation + ('?beta=true' if beta else '')
    headers = {'X-Stainless-Raw-Response': 'true'}
    if multi_agent:
        headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
    return single_write_client(client).post(
        path, cast_to=object, body=request, options={'headers': headers})


def _input_tokens(result):
    value = _read_object(result)
    if (value.keys() != {'object', 'input_tokens'} or value['object'] != 'response.input_tokens'
            or not _batch_count(value['input_tokens'])):
        raise ValueError('Unexpected Responses input token count')
    return value['input_tokens']


def count_response_input_tokens(client, request: dict, *, beta: bool = False,
                                multi_agent: bool = False) -> int:
    """Count the initial input once. Only a complete, exact q4t reply yields a budget."""
    return _input_tokens(_compute_request(client, 'input_tokens', request, beta, multi_agent))


async def count_response_input_tokens_async(client, request: dict, *, beta: bool = False,
                                            multi_agent: bool = False) -> int:
    """Asynchronous counterpart for AsyncOpenAI."""
    return _input_tokens(await _compute_request(client, 'input_tokens', request, beta, multi_agent))


def _chatkit_identity(session_id, expires_at):
    if (not isinstance(session_id, str) or not re.fullmatch('cksess_[A-Za-z0-9_-]{1,121}', session_id)
            or not _batch_count(expires_at) or not expires_at):
        raise ValueError('Expected the original ChatKit session ID and expiry')


def _cancel_chatkit(client, session_id, expires_at):
    _chatkit_identity(session_id, expires_at)
    headers = {'OpenAI-Beta': 'chatkit_beta=v1', 'X-Stainless-Raw-Response': 'true'}
    return single_write_client(client).post('/chatkit/sessions/'+session_id+'/cancel',
                                            cast_to=object, options={'headers':headers})


def _cancelled_chatkit(reply, session_id, expires_at):
    # The native session also carries the client secret. Return only the
    # verified state. Do not expose a raw JSON decoding error with its body.
    try:
        value = _read_object(reply)
    except ValueError:
        value = {}
    if (value.get('object') != 'chatkit.session' or value.get('id') != session_id
            or not _batch_count(value.get('expires_at')) or value['expires_at'] != expires_at
            or value.get('status') not in ('cancelled', 'expired')):
        raise ValueError('Unexpected ChatKit cancellation receipt')
    return {k: value[k] for k in ('id', 'object', 'expires_at', 'status')}


def cancel_chatkit_session_once(client, session_id: str, *, expires_at: int) -> dict:
    """Cancel once and return only the verified session identity, expiry and status."""
    return _cancelled_chatkit(_cancel_chatkit(client, session_id, expires_at), session_id, expires_at)


async def cancel_chatkit_session_once_async(client, session_id: str, *, expires_at: int) -> dict:
    """Async initial cancellation. Never return the client secret."""
    reply = await _cancel_chatkit(client, session_id, expires_at)
    return _cancelled_chatkit(reply, session_id, expires_at)


def _chatkit_read(client, session_id, expires_at, capabilities):
    service = capabilities.get('chatkit') if isinstance(capabilities, dict) else None
    info = service.get('session_status') if isinstance(service, dict) else None
    if (not isinstance(info, dict) or service.get('selector') != 'chatkit_beta=v1'
            or info.get('method') != 'GET' or info.get('client_secret') is not False
            or info.get('path') != '/v1/chatkit/sessions/{session_id}/status'
            or info.get('retention_after_expiry_seconds') != 86400):
        raise ValueError('ChatKit session status is unavailable')
    _chatkit_identity(session_id, expires_at)
    return _read_once(client, '/chatkit/sessions/' + session_id + '/status',
                      {'OpenAI-Beta': 'chatkit_beta=v1'})


def _chatkit_status(result, session_id, expires_at):
    value = _read_object(result)
    if (value.keys() != {'id', 'object', 'status', 'expires_at'}
            or value['object'] != 'q4t.chatkit.session_status' or value['id'] != session_id
            or not _batch_count(value['expires_at']) or value['expires_at'] != expires_at
            or value['status'] not in ('active', 'cancelled', 'expired')):
        raise ValueError('Unexpected ChatKit session status')
    return value


def read_chatkit_session_status(client, session_id: str, *, expires_at: int, capabilities: dict) -> dict:
    """Read current grant state once. It cannot identify a particular cancellation."""
    result = _chatkit_read(client, session_id, expires_at, capabilities)
    return _chatkit_status(result, session_id, expires_at)


async def read_chatkit_session_status_async(client, session_id: str, *, expires_at: int,
                                            capabilities: dict) -> dict:
    """Read current grant state without cancelling or retrieving a secret."""
    result = await _chatkit_read(client, session_id, expires_at, capabilities)
    return _chatkit_status(result, session_id, expires_at)


def _delete_response(client, target, multi_agent):
    match = (re.fullmatch(r'/v1/responses/(resp_[A-Za-z0-9_-]{1,123})(?:\?beta=true)?', target)
             if isinstance(target, str) else None)
    if not match or type(multi_agent) is not bool:
        raise ValueError('Expected the original /v1 response deletion target and a boolean multi_agent')
    headers = {'X-Stainless-Raw-Response': 'true'}
    if multi_agent:
        headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
    scoped = single_write_client(client)
    _check_response_headers(scoped)
    # Generated resource methods can discard the deletion receipt.
    reply = scoped.delete(target[3:], cast_to=object, options={'headers': headers})
    return reply, match[1]


def _deleted_response(reply, response_id):
    data = _read_object(reply)
    if (set(data) != {'id', 'object', 'deleted'} or data['deleted'] is not True
            or data['id'] != response_id or data['object'] != 'response.deleted'):
        raise ValueError('Unexpected response deletion receipt')
    return data


def delete_response_once(client, target: str, *, multi_agent: bool = False) -> dict:
    """Send one initial DELETE. Use the original path including ?beta=true if applicable."""
    reply, response_id = _delete_response(client, target, multi_agent)
    return _deleted_response(reply, response_id)


async def delete_response_once_async(client, target: str, *, multi_agent: bool = False) -> dict:
    """Async initial DELETE. A lost reply cannot be inferred from visibility."""
    reply, response_id = _delete_response(client, target, multi_agent)
    return _deleted_response(await reply, response_id)


def _cancellation_target(target):
    for pattern, kinds, parent, cancelled, pending, other in _CANCEL_TARGETS:
        match = re.fullmatch(pattern, target) if isinstance(target, str) else None
        if match:
            headers = {'OpenAI-Beta': 'assistants=v2'} if parent in ('thread_id', 'vector_store_id') else {}
            return headers, (match.groups(), kinds, parent, cancelled, pending, other)
    raise ValueError('Expected the original /v1 cancellation target')


def _cancellation_read(client, target):
    headers, policy = _cancellation_target(target)
    return _read_once(client, target[3:-len('/cancel')], headers), policy


def _cancellation_write(client, target):
    headers, policy = _cancellation_target(target)
    # Some SDK resource methods omit the /cancel suffix for Evals. Use
    # the checked native path for every version. Never post a lookup flag.
    headers['X-Stainless-Raw-Response'] = 'true'
    reply = single_write_client(client).post(target[3:], cast_to=object, options={'headers': headers})
    return reply, policy


def _cancellation_status(result, policy, *, direct=False):
    resource = _read_object(result)
    ids, kinds, parent, cancelled, pending, other = policy
    if (resource.get('object') not in kinds
            or resource.get('id') != ids[-1] or (parent and resource.get(parent) != ids[0])):
        raise ValueError('Unexpected cancellation resource' if direct else 'Unexpected cancellation lookup resource')
    status = resource.get('status')
    if direct:
        # Batch cannot erase a durable finalization failure. Batch and
        # Evals report a conflicting terminal state via HTTP 409. Threads
        # drain the current response before returning a successful POST.
        if ((parent is None and status not in ('cancelled', 'cancelling', 'finalizing'))
                or (parent == 'eval_id' and status != 'canceled')
                or (parent == 'thread_id' and status in pending)):
            raise ValueError('Unexpected direct cancellation status')
    if status == cancelled:
        state = 'cancelled'
    elif status in pending:
        state = 'pending'
    elif status in other:
        state = 'other_terminal'
    else:
        raise ValueError('Unexpected cancellation status' if direct else 'Unexpected cancellation lookup status')
    return dict(id=ids[-1], object=resource['object'], status=status, state=state)


def cancel_job_once(client, target: str) -> dict:
    """Send one initial cancel POST. After a lost reply use read_cancellation_status instead."""
    resource, policy = _cancellation_write(client, target)
    return _cancellation_status(resource, policy, direct=True)


async def cancel_job_once_async(client, target: str) -> dict:
    """Async initial cancellation. There is no implicit retry, polling or readback."""
    resource, policy = _cancellation_write(client, target)
    return _cancellation_status(await resource, policy, direct=True)


def read_cancellation_status(client, target: str) -> dict:
    """Read a known job once after losing a cancel reply. Pass the original /v1/.../cancel path."""
    resource, policy = _cancellation_read(client, target)
    return _cancellation_status(resource, policy)


async def read_cancellation_status_async(client, target: str) -> dict:
    """Async variant. Errors, including a 404, leave the outcome unknown."""
    resource, policy = _cancellation_read(client, target)
    return _cancellation_status(await resource, policy)


def _activity_read(client, target):
    match = (re.fullmatch(r'/v1/vector_stores/(vs_[A-Za-z0-9_-]{1,125})/search', target)
             if isinstance(target, str) else None)
    if not match:
        raise ValueError('Expected the original /v1 vector search target')
    path = target[3:-len('/search')]
    return _read_once(client, path, {'OpenAI-Beta': 'assistants=v2'}), match[1]


def _activity(result, expected):
    data = _read_object(result)
    status = data.get('status')
    created, active = data.get('created_at'), data.get('last_active_at')
    if (data.get('object') != 'vector_store' or data.get('id') != expected
            or status not in ('in_progress', 'completed', 'expired')
            or not _batch_count(created) or not _batch_count(active) or not 0 < created <= active
            or 'expires_at' not in data):
        raise ValueError('Unexpected vector store activity')
    policy, expiry = data.get('expires_after'), data['expires_at']
    if policy is None:
        if expiry is not None or status == 'expired':
            raise ValueError('Unexpected vector store expiry')
    elif (not isinstance(policy, dict) or policy.keys() != {'anchor', 'days'}
          or policy['anchor'] != 'last_active_at' or not _batch_count(policy['days'], 365)
          or policy['days'] < 1 or not _batch_count(expiry) or expiry != active + 86400 * policy['days']):
        raise ValueError('Unexpected vector store expiry policy')
    return dict(id=expected, status=status, last_active_at=active, expires_at=expiry)


def read_vector_activity(client, target: str) -> dict:
    """Read the store once. Its timestamps cannot identify the search that touched it."""
    reply, expected = _activity_read(client, target)
    return _activity(reply, expected)


async def read_vector_activity_async(client, target: str) -> dict:
    """Async variant. A failed lookup never authorizes another search."""
    reply, expected = _activity_read(client, target)
    return _activity(await reply, expected)


_CONTAINER_ID = re.compile(r'cntr_[0-9a-f]{32}')


class _ContainerScan:
    def __init__(self, container_id, max_pages):
        if not isinstance(container_id, str) or not _CONTAINER_ID.fullmatch(container_id):
            raise ValueError('Expected an original native container ID')
        if not _batch_count(max_pages, 1000) or not max_pages:
            raise ValueError('Expected a budget of 1 to 1000 pages')
        self.target = container_id
        self.seen = set()
        self.previous = None

    def request(self, client):
        # Container detail and file reads touch the idle timer. Only the
        # collection is an observation. Never follow a server-provided URL.
        params = {'limit': 100, 'order': 'desc'}
        if self.previous:
            params['after'] = self.previous[1]
        options = dict(headers={'X-Stainless-Raw-Response': 'true'}, params=params,
                       max_retries=0, follow_redirects=False)
        return client.get('/containers', cast_to=object, options=options)

    def accept(self, result):
        page = _read_object(result)
        rows, more = page.get('data'), page.get('has_more')
        if (page.get('object') != 'list' or not isinstance(rows, list) or len(rows) > 100
                or not isinstance(more, bool) or not rows and (more or self.previous)):
            raise ValueError('Unexpected container list')
        found = None
        for row in rows:
            if not isinstance(row, dict) or row.get('object') != 'container':
                raise ValueError('Unexpected container object')
            key, status = row.get('id'), row.get('status')
            created, active = row.get('created_at'), row.get('last_active_at')
            if (not isinstance(key, str) or not _CONTAINER_ID.fullmatch(key)
                    or key in self.seen or status not in ('running', 'expired')
                    or not _batch_count(created) or not _batch_count(active)
                    or not 0 < created <= active):
                raise ValueError('Unexpected container identity or activity')
            if self.previous and (created, key) >= self.previous:
                raise ValueError('Container page out of order')
            self.previous = (created, key)
            self.seen.add(key)
            if key == self.target:
                found = dict(id=key, state=status, created_at=created, last_active_at=active)
        if (page.get('first_id') != (rows[0]['id'] if rows else '')
                or page.get('last_id') != (rows[-1]['id'] if rows else '')):
            raise ValueError('Unexpected container cursor')
        if found is not None or more:
            return found
        return dict(id=self.target, state='not_seen')


def read_container_visibility(client, container_id: str, *, max_pages: int = 10) -> dict:
    """Look for a known ID without touching it. Absence cannot confirm deletion."""
    scan = _ContainerScan(container_id, max_pages)
    client = _single_request_client(client, operation='container lookup')
    for _ in range(max_pages):
        result = scan.accept(scan.request(client))
        if result is not None:
            return result
    raise ValueError('Container lookup exceeded the page budget')


async def read_container_visibility_async(client, container_id: str, *, max_pages: int = 10) -> dict:
    """Async list-only observation. No automatic retries or detail reads."""
    scan = _ContainerScan(container_id, max_pages)
    client = _single_request_client(client, operation='container lookup')
    for _ in range(max_pages):
        result = scan.accept(await scan.request(client))
        if result is not None:
            return result
    raise ValueError('Container lookup exceeded the page budget')


_ITEM_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')


def _history_request(client, path, processed, order, limit, include, *, beta=False, multi_agent=False,
                     expected_after=None):
    if (order not in ('asc', 'desc') or not _batch_count(limit, 100) or not limit
            or type(beta) is not bool or type(multi_agent) is not bool
            or not isinstance(include, (list, tuple)) or not all(_batch_text(k, 128) and k for k in include)):
        raise ValueError('Invalid history page options')
    if not isinstance(processed, (list, tuple)) or len(processed) > 4096:
        raise ValueError('Invalid history progress')
    seen = set()
    after = None
    for key in processed:
        if len(seen) == 4096 or not isinstance(key, str) or not _ITEM_ID.fullmatch(key):
            raise ValueError('Invalid history progress')
        if key in seen:
            raise ValueError('Repeated history progress')
        seen.add(key)
        after = key
    if expected_after is not None and (not isinstance(expected_after, str) or expected_after != after):
        raise ValueError('Conflicting response input progress')
    # A single query source preserves beta on SDKs that replace embedded
    # parameters. Keep selection validation on the server.
    params = dict(limit=limit, order=order)
    if beta:
        params['beta'] = 'true'
    if after is not None:
        params['after'] = after
    result, selected = _history_get(client, path, params, include, multi_agent)
    profiles = _AGENT_FIELDS if multi_agent else _INPUT_FIELDS
    return result, seen, limit, selected, profiles if path.startswith('/responses/') else _ITEM_FIELDS


def _history_get(client, path, params, include, multi_agent=False):
    if include:
        params['include'] = list(include)
    headers = {'X-Stainless-Raw-Response': 'true'}
    if multi_agent:
        headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
    options = dict(headers=headers, params=params, max_retries=0, follow_redirects=False)
    scoped = _single_request_client(client)
    if path.startswith('/responses/'):
        _check_response_headers(scoped)
    selected = frozenset(params.get('include', ()))
    result = scoped.get(path, cast_to=object, options=options)
    return result, selected


_CURSOR_ONLY = object()


def _input_page_request(client, response_id, *, after=None, processed_ids=_CURSOR_ONLY,
                        order='desc', limit=20, include=(), beta=False, multi_agent=False):
    if not isinstance(response_id, str) or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', response_id):
        raise ValueError('Invalid response ID')
    if processed_ids is _CURSOR_ONLY:
        processed_ids = () if after is None else (after,)
    return _history_request(client, '/responses/'+response_id+'/input_items',
                            processed_ids, order, limit, include,
                            beta=beta, multi_agent=multi_agent, expected_after=after)


def _conversation_items_path(conversation_id):
    if not isinstance(conversation_id, str) or not re.fullmatch(r'conv_[A-Za-z0-9_-]{1,123}', conversation_id):
        raise ValueError('Invalid conversation ID')
    return '/conversations/'+conversation_id+'/items'


def _conversation_page_request(client, conversation_id, *, processed_ids=(), order='desc',
                               limit=20, include=()):
    return _history_request(client, _conversation_items_path(conversation_id),
                            processed_ids, order, limit, include)


def _conversation_item_request(client, conversation_id, item_id, include):
    if (not isinstance(item_id, str) or not _ITEM_ID.fullmatch(item_id)
            or not isinstance(include, (list, tuple)) or not all(_batch_text(k, 128) and k for k in include)):
        raise ValueError('Invalid conversation item request')
    return _history_get(client, _conversation_items_path(conversation_id)+'/'+item_id, {}, include)


_HISTORY_BASE64 = re.compile(r'[A-Za-z0-9+/]*={0,2}')


def _history_data(value, image):
    """Check inline metadata and padding without decoding another media copy."""
    offset = 0
    if value.startswith('data:'):
        end = value.find(',', 5, 321)
        if end < 0:
            return False
        header = value[5:end]
        if image:
            if not re.fullmatch(r'image/(png|jpeg|gif|webp);base64', header):
                return False
        else:
            mime = re.fullmatch(r'([a-z0-9+.-]+/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64',
                                header, re.ASCII | re.IGNORECASE)
            if not mime or len(mime[1]) > 255:
                return False
        offset = end + 1
    length = len(value) - offset
    if not length:
        return not image
    if length % 4 or not _HISTORY_BASE64.fullmatch(value, offset):
        return False
    if value.endswith('=='):
        return value[-3] in 'AQgw'
    return not value.endswith('=') or value[-2] in 'AEIMQUYcgkosw048'


def _history_media(part, mask, function_result):
    # A Responses function result keeps its input shape even when it is
    # appended to a conversation. Only some optional fields accept null.
    def supplied(key):
        return key in part and not (function_result and part[key] is None)

    image = part['type'] == 'input_image'
    fields = ('image_url', 'file_id') if image else ('file_data', 'file_id', 'file_url')
    if set(part) - set(fields) - {'type', 'detail', 'prompt_cache_breakpoint'} - (
            set() if image else {'filename'}):
        return False
    if supplied('prompt_cache_breakpoint'):
        point = part['prompt_cache_breakpoint']
        if (not isinstance(point, dict) or point.keys() - {'mode', 'ttl'}
                or point.get('mode') != 'explicit' or point.get('ttl', '30m') not in ('30m', '12h')):
            return False
    if image:
        if (not function_result or 'detail' in part) and part.get('detail') not in (
                'auto', 'low', 'high', 'original'):
            return False
    else:
        if 'detail' in part and part['detail'] not in ('auto', 'high', 'low'):
            return False
        if supplied('filename') and (not _upload_text(part['filename'], 1024) or
                                     re.search(r'[\x00-\x1f\x7f]', part['filename'])):
            return False
        if any(supplied(k) and not isinstance(part[k], str) for k in ('file_data', 'file_url')):
            return False
    if image and mask and part.get('file_id') is None:
        return 'image_url' in part and part['image_url'] is None
    return _history_media_source(part, fields, image)


def _history_media_source(part, fields, image):
    selected = [key for key in fields if part.get(key) is not None]
    if len(selected) != 1 or not isinstance(value := part[selected[0]], str):
        return False
    if selected[0] == 'file_id':
        return _ITEM_ID.fullmatch(value) is not None
    if selected[0] == 'file_url' or (image and value.startswith(('http://', 'https://'))):
        authority = re.match(r'https?://([^/?#]+)', value)
        return bool(authority and '@' not in authority[1] and len(value) <= 8192 and
                    _upload_text(value, 8192) and not re.search(r'[\x00-\x20\x7f\\]', value))
    return _history_data(value, image)


def _history_records(value):
    return isinstance(value, list) and all(isinstance(entry, dict) for entry in value)


def _check_history_projection(row, selected, conversation):
    # Public pages null some fields but remove others. A selected field
    # may have no stored value. Do not inspect arbitrary tool payloads.
    kind = row['type']
    if kind in ('file_search_call', 'web_search_call', 'code_interpreter_call'):
        field = 'outputs' if kind == 'code_interpreter_call' else 'results'
        value = row.get(field)
        selector = kind + '.' + field
        if value is not None and selector not in selected:
            raise ValueError('Unexpected history projection')
        if kind == 'web_search_call' and 'action' in row:
            action = row['action']
            if 'sources' in action and 'web_search_call.action.sources' not in selected:
                raise ValueError('Unexpected history sources')
    elif kind == 'reasoning':
        value = row.get('encrypted_content')
        if value is not None and ('reasoning.encrypted_content' not in selected or not isinstance(value, str)):
            raise ValueError('Unexpected history reasoning')
    elif kind == 'computer_call_output':
        # The item schema has checked the screenshot and its string fields.
        # Projection removes a hidden URL entirely, but never hides a file ID.
        output = row['output']
        if 'computer_call_output.output.image_url' not in selected:
            if 'image_url' in output:
                raise ValueError('Unexpected history screenshot')
            if 'file_id' not in output:
                return
        if not _history_media_source(output, ('image_url', 'file_id'), True):
            raise ValueError('Unexpected history screenshot')

    # ProjectStoredItem masks message URLs only. Tool strings are opaque
    # even when the application stores JSON in them.
    message = kind == 'message'
    if not message and kind not in ('function_call_output', 'custom_tool_call_output', 'multi_agent_call_output'):
        return
    mask = message and 'message.input_image.image_url' not in selected
    parts = row.get('content' if message else 'output')
    if isinstance(parts, str):
        return
    if not isinstance(parts, list):
        raise ValueError('Unexpected history content')
    submitted = generated = False
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get('type'), str) or not part['type']:
            raise ValueError('Unexpected history part')
        submitted |= part['type'] in ('input_text', 'input_image', 'input_file')
        generated |= part['type'] in ('output_text', 'refusal')
        # Older public pages may omit logprobs. Current pages default to [].
        if 'logprobs' in part and (not message or part['type'] != 'output_text'
                                  or not _history_records(part['logprobs'])
                                  or part['logprobs'] and 'message.output_text.logprobs' not in selected):
            raise ValueError('Unexpected history logprobs')
        if part['type'] in ('input_image', 'input_file'):
            if not _history_media(part, mask, kind == 'function_call_output'):
                raise ValueError('Unexpected history media source')
        elif part.keys() & {'image_url', 'file_data', 'file_url', 'file_id'}:
            raise ValueError('Unexpected history media type')
    if message:
        if generated and (submitted or row['role'] != 'assistant'):
            raise ValueError('Unexpected generated history parts')
        if conversation:
            kind = 'conversation'
        elif 'agent' in row:
            kind = 'agent'
        elif row['role'] == 'assistant' and not submitted:
            kind = 'generated'
        else:
            kind = 'submitted'
    if not _content_matches(parts, _CONTENT_SHAPES[kind]):
        raise ValueError('Unexpected history content fields')
    for part in parts:
        if part['type'] != 'output_text':
            continue
        size = len(part['text'])
        for ref in part.get('annotations', ()):
            if 'index' in ref:
                valid = 0 <= ref['index'] <= size
            else:
                valid = 0 <= ref['start_index'] < ref['end_index'] <= size
            if not valid:
                raise ValueError('Unexpected history citation position')


def _history_page(result, seen, limit, selected, profiles):
    page = _read_object(result)
    rows, more = page.get('data'), page.get('has_more')
    if (page.keys() != {'object', 'data', 'first_id', 'last_id', 'has_more'}
            or page.get('object') != 'list' or not isinstance(rows, list) or len(rows) > limit
            or type(more) is not bool or (more and not rows)):
        raise ValueError('Unexpected history page')
    for row in rows:
        key = row.get('id') if isinstance(row, dict) else None
        if not isinstance(key, str) or not _ITEM_ID.fullmatch(key) or key in seen:
            raise ValueError('Unexpected history item')
        _check_history_item(row, selected, profiles)
        seen.add(key)
    if (page.get('first_id') != (rows[0]['id'] if rows else '')
            or page.get('last_id') != (rows[-1]['id'] if rows else '')):
        raise ValueError('Unexpected history cursor')
    if len(seen) > 4096 or (more and len(seen) == 4096):
        raise ValueError('History changed beyond the conversation item limit')
    return page


class _InputPageError(ValueError):
    """A returned response input page failed validation after transport."""


def _input_page(result, *context):
    try:
        return _history_page(result, *context)
    except ValueError as error:
        raise _InputPageError(str(error)) from error


def read_response_input_page(client, response_id: str, **options) -> dict:
    """Read once. Pass processed_ids in reading order to reject earlier items across pages."""
    return _input_page(*_input_page_request(client, response_id, **options))


async def read_response_input_page_async(client, response_id: str, **options) -> dict:
    """Async single page. Reuse the last committed processed_ids or after on explicit retry."""
    result, *context = _input_page_request(client, response_id, **options)
    return _input_page(await result, *context)


# BEGIN generated conversation shapes (tools/serve_responses/receipt_shapes.py)
_ITEM_FIELDS = {
    'additional_tools': [{'required': ['role', 'tools'], 'fields': {'role': ['=assistant', '=critic', '=developer', '=discriminator', '=system', '=tool', '=unknown', '=user'], 'tools': ['array']}, 'members': {'tools': 354}}],
    'apply_patch_call': [{'required': ['call_id', 'operation', 'status'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'operation': ['object'], 'status': ['=completed', '=in_progress']}, 'members': {'caller': 157, 'operation': 371}}],
    'apply_patch_call_output': [{'required': ['call_id', 'status'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'output': ['null', 'string'], 'status': ['=completed', '=failed']}, 'members': {'caller': 157}}],
    'code_interpreter_call': [{'required': ['code', 'container_id', 'outputs', 'status'], 'fields': {'code': ['null', 'string'], 'container_id': ['string'], 'outputs': ['array', 'null'], 'status': ['=completed', '=failed', '=in_progress', '=incomplete', '=interpreting']}, 'members': {'outputs': 119}}],
    'compaction': [{'required': ['encrypted_content'], 'fields': {'created_by': ['string'], 'encrypted_content': ['string']}}],
    'computer_call': [{'required': ['call_id', 'pending_safety_checks', 'status'], 'fields': {'action': ['object'], 'actions': ['array'], 'call_id': ['string'], 'pending_safety_checks': ['array'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'action': 147, 'actions': 148, 'pending_safety_checks': 150}}],
    'computer_call_output': [{'required': ['call_id', 'output', 'status'], 'fields': {'acknowledged_safety_checks': ['array'], 'call_id': ['string'], 'created_by': ['string'], 'output': ['object'], 'status': ['=completed', '=failed', '=in_progress', '=incomplete']}, 'members': {'acknowledged_safety_checks': 150, 'output': 158}}],
    'configuration_update': [{'required': [], 'fields': {'reasoning': ['object'], 'text': ['object']}, 'members': {'reasoning': 381, 'text': 385}}],
    'custom_tool_call': [{'required': ['call_id', 'input', 'name'], 'fields': {'async': ['false', 'true'], 'call_id': ['string'], 'caller': ['null', 'object'], 'input': ['string'], 'name': ['string'], 'namespace': ['string']}, 'members': {'caller': 157}}],
    'custom_tool_call_output': [{'required': ['call_id', 'output'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'output': ['array', 'string']}, 'members': {'caller': 157}}],
    'file_search_call': [{'required': ['queries', 'status'], 'fields': {'queries': ['array'], 'results': ['array', 'null'], 'status': ['=completed', '=failed', '=in_progress', '=incomplete', '=searching']}, 'members': {'queries': 87, 'results': 95}}],
    'function_call': [{'required': ['arguments', 'call_id', 'name', 'status'], 'fields': {'arguments': ['string'], 'async': ['false', 'true'], 'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'name': ['string'], 'namespace': ['string'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'caller': 157}}],
    'function_call_output': [{'required': ['output', 'status'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'name': ['string'], 'namespace': ['string'], 'output': ['array', 'string'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'caller': 157}}],
    'image_generation_call': [{'required': ['result', 'status'], 'fields': {'action': ['=auto', '=edit', '=generate', 'null'], 'background': ['=auto', '=opaque', '=transparent', 'null'], 'error': ['object'], 'output_format': ['=jpeg', '=png', '=webp', 'null'], 'quality': ['=auto', '=high', '=low', '=max', '=medium', '=xhigh', 'null'], 'result': ['null', 'string'], 'revised_prompt': ['null', 'string'], 'size': ['=1024x1024', '=1024x1536', '=1536x1024', 'null', 'string'], 'status': ['=completed', '=failed', '=generating', '=in_progress']}, 'members': {'error': 377}}],
    'local_shell_call': [{'required': ['action', 'call_id', 'status'], 'fields': {'action': ['object'], 'call_id': ['string'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'action': 387}}],
    'local_shell_call_output': [{'required': ['call_id', 'output'], 'fields': {'output': ['string'], 'status': ['=completed', '=in_progress', '=incomplete', 'null'], 'call_id': ['nonempty_string']}}],
    'mcp_approval_request': [{'required': ['arguments', 'name', 'server_label'], 'fields': {'arguments': ['string'], 'name': ['string'], 'server_label': ['string']}}],
    'mcp_approval_response': [{'required': ['approval_request_id', 'approve', 'request_id'], 'fields': {'approval_request_id': ['string'], 'approve': ['boolean'], 'reason': ['null', 'string'], 'request_id': ['string']}}],
    'mcp_call': [{'required': ['arguments', 'name', 'server_label'], 'fields': {'approval_request_id': ['null', 'string'], 'arguments': ['string'], 'error': ['null', 'object'], 'name': ['string'], 'output': ['null', 'string'], 'server_label': ['string'], 'status': ['=calling', '=completed', '=failed', '=in_progress', '=incomplete']}, 'members': {'error': 396}}],
    'mcp_list_tools': [{'required': ['server_label', 'tools'], 'fields': {'error': ['null', 'string'], 'server_label': ['string'], 'tools': ['array']}, 'members': {'tools': 389}}],
    'message': [{'required': ['content', 'role', 'status'], 'fields': {'content': ['array'], 'phase': ['=commentary', '=final_answer', 'null'], 'role': ['=assistant', '=critic', '=developer', '=discriminator', '=system', '=tool', '=unknown', '=user'], 'status': ['=completed', '=in_progress', '=incomplete']}}],
    'program': [{'required': ['call_id', 'code', 'fingerprint'], 'fields': {'call_id': ['string'], 'code': ['string'], 'fingerprint': ['string']}}],
    'program_output': [{'required': ['call_id', 'result', 'status'], 'fields': {'call_id': ['string'], 'result': ['string'], 'status': ['=completed', '=incomplete']}}],
    'reasoning': [{'required': ['summary'], 'fields': {'content': ['array'], 'encrypted_content': ['null', 'string'], 'status': ['=completed', '=in_progress', '=incomplete'], 'summary': ['array']}, 'members': {'content': 151, 'summary': 152}}],
    'shell_call': [{'required': ['action', 'call_id', 'environment', 'status'], 'fields': {'action': ['object'], 'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'environment': ['null', 'object'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'action': 356, 'caller': 157, 'environment': 357}}],
    'shell_call_output': [{'required': ['call_id', 'max_output_length', 'output', 'status'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'max_output_length': ['null', 'number'], 'output': ['array'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'caller': 157, 'output': 364}}],
    'tool_search_call': [{'required': ['arguments', 'call_id', 'execution', 'status'], 'fields': {'arguments': ['any'], 'call_id': ['null', 'string'], 'created_by': ['string'], 'execution': ['=client', '=server'], 'status': ['=completed', '=in_progress', '=incomplete']}}],
    'tool_search_output': [{'required': ['call_id', 'execution', 'status', 'tools'], 'fields': {'call_id': ['null', 'string'], 'created_by': ['string'], 'execution': ['=client', '=server'], 'status': ['=completed', '=in_progress', '=incomplete'], 'tools': ['array']}, 'members': {'tools': 354}}],
    'web_search_call': [{'required': ['status'], 'fields': {'action': ['object'], 'status': ['=completed', '=failed', '=in_progress', '=incomplete', '=searching'], 'results': ['array', 'null']}, 'members': {'action': 105, 'results': 112}}],
}
_INPUT_FIELDS = {
    **_ITEM_FIELDS,
    'custom_tool_call': [{'required': ['call_id', 'input', 'name', 'status'], 'fields': {'async': ['false', 'true'], 'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'input': ['string'], 'name': ['string'], 'namespace': ['string'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'caller': 157}}],
    'custom_tool_call_output': [{'required': ['call_id', 'output', 'status'], 'fields': {'call_id': ['string'], 'caller': ['null', 'object'], 'created_by': ['string'], 'output': ['array', 'string'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'caller': 157}}],
    'mcp_call': [{'required': ['arguments', 'name', 'server_label'], 'fields': {'approval_request_id': ['null', 'string'], 'arguments': ['string'], 'error': ['null', 'object', 'string'], 'name': ['string'], 'output': ['null', 'string'], 'server_label': ['string'], 'status': ['=calling', '=completed', '=failed', '=in_progress', '=incomplete']}, 'members': {'error': 397}}],
    'message': [{'required': ['content', 'role', 'status'], 'fields': {'content': ['array'], 'phase': ['=commentary', '=final_answer', 'null'], 'role': ['=assistant'], 'status': ['=completed', '=in_progress', '=incomplete']}}, {'required': ['content', 'role'], 'fields': {'content': ['array'], 'role': ['=developer', '=system', '=user'], 'status': ['=completed', '=in_progress', '=incomplete']}}, {'required': ['content', 'role', 'status'], 'fields': {'content': ['array'], 'role': ['=developer', '=system', '=user'], 'status': ['=completed', '=in_progress', '=incomplete'], 'phase': ['null']}}],
}
_AGENT_FIELDS = {
    **_INPUT_FIELDS,
    'message': [{'required': ['content', 'role', 'status'], 'fields': {'content': ['array'], 'phase': ['=commentary', '=final_answer', 'null'], 'role': ['=assistant'], 'status': ['=completed', '=in_progress', '=incomplete']}}, {'required': ['content', 'role'], 'fields': {'content': ['array'], 'role': ['=developer', '=system', '=user'], 'status': ['=completed', '=in_progress', '=incomplete']}}, {'required': ['content', 'role', 'status'], 'fields': {'content': ['array'], 'role': ['=developer', '=system', '=user'], 'status': ['=completed', '=in_progress', '=incomplete'], 'phase': ['null']}}, {'required': ['content', 'role', 'status'], 'fields': {'agent': ['null', 'object'], 'content': ['array'], 'phase': ['=commentary', '=final_answer', 'null'], 'role': ['=assistant'], 'status': ['=completed', '=in_progress', '=incomplete']}, 'members': {'agent': 399}}],
    'multi_agent_call': [{'required': ['action', 'arguments', 'call_id'], 'fields': {'action': ['=followup_task', '=interrupt_agent', '=list_agents', '=send_message', '=spawn_agent', '=wait_agent'], 'agent': ['null', 'object'], 'arguments': ['string'], 'call_id': ['string']}, 'members': {'agent': 399}}],
    'multi_agent_call_output': [{'required': ['action', 'call_id', 'output'], 'fields': {'action': ['=followup_task', '=interrupt_agent', '=list_agents', '=send_message', '=spawn_agent', '=wait_agent'], 'agent': ['null', 'object'], 'call_id': ['string'], 'output': ['array']}, 'members': {'agent': 399}}],
}
_CONTENT_SHAPES = {'conversation': 66, 'generated': 68, 'submitted': 70, 'function_call_output': 78, 'custom_tool_call_output': 79, 'agent': 82, 'multi_agent_call_output': 86, 'file_search_call.queries': 87, 'file_search_call.results': 95, 'web_search_call.action': 105, 'web_search_call.results': 112, 'code_interpreter_call.outputs': 119}
_CONTENT_NODES = (
  {'const': 'explicit'},  # 0
  {'const': '30m'},  # 1
  {'const': '12h'},  # 2
  {'enum': ['30m', '12h']},  # 3
  {'type': 'object', 'properties': {'mode': 0, 'ttl': 3}, 'required': ['mode'], 'additionalProperties': False},  # 4
  {'type': 'string'},  # 5
  {'const': 'input_text'},  # 6
  {'type': 'object', 'properties': {'prompt_cache_breakpoint': 4, 'text': 5, 'type': 6}, 'required': ['text', 'type'], 'additionalProperties': False},  # 7
  {'const': 'low'},  # 8
  {'const': 'high'},  # 9
  {'const': 'auto'},  # 10
  {'const': 'original'},  # 11
  {'enum': ['low', 'high', 'auto', 'original']},  # 12
  {'type': 'null'},  # 13
  {'anyOf': [13, 5]},  # 14
  {'const': 'input_image'},  # 15
  {'type': 'object', 'properties': {'detail': 12, 'file_id': 14, 'image_url': 14, 'prompt_cache_breakpoint': 4, 'type': 15}, 'required': ['detail', 'type'], 'additionalProperties': False},  # 16
  {'enum': ['low', 'high', 'auto']},  # 17
  {'const': 'input_file'},  # 18
  {'type': 'object', 'properties': {'detail': 17, 'file_data': 5, 'file_id': 14, 'file_url': 5, 'filename': 5, 'prompt_cache_breakpoint': 4, 'type': 18}, 'required': ['type'], 'additionalProperties': False},  # 19
  {'minLength': 1},  # 20
  {'allOf': [5, 20]},  # 21
  {'type': 'number'},  # 22
  {'type': 'integer', 'minimum': 0},  # 23
  {'allOf': [22, 23]},  # 24
  {'const': 'file_citation'},  # 25
  {'type': 'object', 'properties': {'file_id': 21, 'filename': 21, 'index': 24, 'type': 25}, 'required': ['file_id', 'filename', 'index', 'type'], 'additionalProperties': False},  # 26
  {'type': 'integer', 'minimum': 1},  # 27
  {'allOf': [22, 27]},  # 28
  {'const': 'url_citation'},  # 29
  {'pattern': '^[A-Za-z][A-Za-z0-9+.-]*:[^\\x00-\\x20\\x7f]*(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 8192},  # 30
  {'allOf': [5, 30]},  # 31
  {'type': 'object', 'properties': {'end_index': 28, 'start_index': 24, 'title': 5, 'type': 29, 'url': 31}, 'required': ['end_index', 'start_index', 'title', 'type', 'url'], 'additionalProperties': False},  # 32
  {'minLength': 1, 'pattern': '^[A-Za-z0-9_-]{1,128}(?![\\s\\S])'},  # 33
  {'allOf': [5, 33]},  # 34
  {'minLength': 1, 'pattern': '^(?!\\.{1,2}$)[^\\\\:/\\x00-\\x1f\\x7f]+(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 1024},  # 35
  {'allOf': [5, 35]},  # 36
  {'const': 'container_file_citation'},  # 37
  {'type': 'object', 'properties': {'container_id': 34, 'end_index': 28, 'file_id': 34, 'filename': 36, 'start_index': 24, 'type': 37}, 'required': ['container_id', 'end_index', 'file_id', 'filename', 'start_index', 'type'], 'additionalProperties': False},  # 38
  {'const': 'file_path'},  # 39
  {'type': 'object', 'properties': {'file_id': 21, 'index': 24, 'type': 39}, 'required': ['file_id', 'index', 'type'], 'additionalProperties': False},  # 40
  {'anyOf': [26, 32, 38, 40]},  # 41
  {'type': 'array', 'items': 41},  # 42
  {'type': 'array', 'items': 22},  # 43
  {'type': 'integer', 'minimum': 0, 'maximum': 255},  # 44
  {'items': 44},  # 45
  {'allOf': [43, 45]},  # 46
  {'maximum': 0},  # 47
  {'allOf': [22, 47]},  # 48
  {'type': 'object', 'properties': {'bytes': 46, 'logprob': 48, 'token': 5}, 'required': ['bytes', 'logprob', 'token'], 'additionalProperties': False},  # 49
  {'type': 'array', 'items': 49},  # 50
  {'type': 'object', 'properties': {'bytes': 46, 'logprob': 48, 'token': 5, 'top_logprobs': 50}, 'required': ['bytes', 'logprob', 'token', 'top_logprobs'], 'additionalProperties': False},  # 51
  {'type': 'array', 'items': 51},  # 52
  {'const': 'output_text'},  # 53
  {'type': 'object', 'properties': {'annotations': 42, 'logprobs': 52, 'text': 5, 'type': 53}, 'required': ['annotations', 'text', 'type'], 'additionalProperties': False},  # 54
  {'const': 'refusal'},  # 55
  {'type': 'object', 'properties': {'refusal': 5, 'type': 55}, 'required': ['refusal', 'type'], 'additionalProperties': False},  # 56
  {'const': 'text'},  # 57
  {'type': 'object', 'properties': {'text': 5, 'type': 57}, 'required': ['text', 'type'], 'additionalProperties': False},  # 58
  {'const': 'summary_text'},  # 59
  {'type': 'object', 'properties': {'text': 5, 'type': 59}, 'required': ['text', 'type'], 'additionalProperties': False},  # 60
  {'const': 'reasoning_text'},  # 61
  {'type': 'object', 'properties': {'text': 5, 'type': 61}, 'required': ['text', 'type'], 'additionalProperties': False},  # 62
  {'const': 'computer_screenshot'},  # 63
  {'type': 'object', 'properties': {'detail': 12, 'file_id': 14, 'image_url': 14, 'prompt_cache_breakpoint': 4, 'type': 63}, 'required': ['detail', 'file_id', 'image_url', 'type'], 'additionalProperties': False},  # 64
  {'anyOf': [7, 16, 19, 54, 56, 58, 60, 62, 64]},  # 65
  {'type': 'array', 'items': 65},  # 66
  {'anyOf': [54, 56]},  # 67
  {'type': 'array', 'items': 67},  # 68
  {'anyOf': [7, 16, 19]},  # 69
  {'type': 'array', 'items': 69},  # 70
  {'anyOf': [13, 4]},  # 71
  {'type': 'object', 'properties': {'prompt_cache_breakpoint': 71, 'text': 5, 'type': 6}, 'required': ['text', 'type'], 'additionalProperties': False},  # 72
  {'anyOf': [13, 8, 9, 10, 11]},  # 73
  {'type': 'object', 'properties': {'detail': 73, 'file_id': 14, 'image_url': 14, 'prompt_cache_breakpoint': 71, 'type': 15}, 'required': ['type'], 'additionalProperties': False},  # 74
  {'type': 'object', 'properties': {'detail': 17, 'file_data': 14, 'file_id': 14, 'file_url': 14, 'filename': 14, 'prompt_cache_breakpoint': 71, 'type': 18}, 'required': ['type'], 'additionalProperties': False},  # 75
  {'anyOf': [72, 74, 75]},  # 76
  {'type': 'array', 'items': 76},  # 77
  {'anyOf': [5, 77]},  # 78
  {'anyOf': [5, 70]},  # 79
  {'type': 'object', 'properties': {'annotations': 42, 'logprobs': 52, 'text': 5, 'type': 53}, 'required': ['annotations', 'text', 'type', 'logprobs'], 'additionalProperties': False},  # 80
  {'anyOf': [80, 56]},  # 81
  {'type': 'array', 'items': 81},  # 82
  {'anyOf': [26, 32, 38]},  # 83
  {'type': 'array', 'items': 83},  # 84
  {'type': 'object', 'properties': {'annotations': 84, 'text': 5, 'type': 53}, 'required': ['text', 'type'], 'additionalProperties': False},  # 85
  {'type': 'array', 'items': 85},  # 86
  {'type': 'array', 'items': 5},  # 87
  {'const': False},  # 88
  {'const': True},  # 89
  {'anyOf': [5, 22, 88, 89]},  # 90
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 90},  # 91
  {'anyOf': [13, 91]},  # 92
  {'type': 'object', 'properties': {'attributes': 92, 'file_id': 5, 'filename': 5, 'score': 22, 'text': 5}, 'required': [], 'additionalProperties': False},  # 93
  {'type': 'array', 'items': 93},  # 94
  {'anyOf': [13, 94]},  # 95
  {'const': 'url'},  # 96
  {'type': 'object', 'properties': {'type': 96, 'url': 5}, 'required': ['type', 'url'], 'additionalProperties': False},  # 97
  {'type': 'array', 'items': 97},  # 98
  {'const': 'search'},  # 99
  {'type': 'object', 'properties': {'queries': 87, 'query': 5, 'sources': 98, 'type': 99}, 'required': ['type'], 'additionalProperties': False},  # 100
  {'const': 'open_page'},  # 101
  {'type': 'object', 'properties': {'type': 101, 'url': 14}, 'required': ['type'], 'additionalProperties': False},  # 102
  {'const': 'find_in_page'},  # 103
  {'type': 'object', 'properties': {'pattern': 5, 'type': 103, 'url': 5}, 'required': ['pattern', 'type', 'url'], 'additionalProperties': False},  # 104
  {'anyOf': [100, 102, 104]},  # 105
  {'const': 'image_result'},  # 106
  {'anyOf': [5, 13]},  # 107
  {'type': 'integer'},  # 108
  {'anyOf': [108, 13]},  # 109
  {'type': 'object', 'properties': {'type': 106, 'image_url': 5, 'source_website_url': 5, 'thumbnail_url': 107, 'caption': 107, 'image_width': 109, 'image_height': 109, 'thumbnail_width': 109, 'thumbnail_height': 109}, 'required': ['type', 'image_url', 'source_website_url'], 'additionalProperties': False},  # 110
  {'type': 'array', 'items': 110},  # 111
  {'anyOf': [111, 13]},  # 112
  {'const': 'logs'},  # 113
  {'type': 'object', 'properties': {'logs': 5, 'type': 113}, 'required': ['logs', 'type'], 'additionalProperties': False},  # 114
  {'const': 'image'},  # 115
  {'type': 'object', 'properties': {'type': 115, 'url': 5}, 'required': ['type', 'url'], 'additionalProperties': False},  # 116
  {'anyOf': [114, 116]},  # 117
  {'type': 'array', 'items': 117},  # 118
  {'anyOf': [13, 118]},  # 119
  {'const': 'left'},  # 120
  {'const': 'right'},  # 121
  {'const': 'wheel'},  # 122
  {'const': 'back'},  # 123
  {'const': 'forward'},  # 124
  {'enum': ['left', 'right', 'wheel', 'back', 'forward']},  # 125
  {'anyOf': [13, 87]},  # 126
  {'const': 'click'},  # 127
  {'type': 'object', 'properties': {'button': 125, 'keys': 126, 'type': 127, 'x': 22, 'y': 22}, 'required': ['button', 'type', 'x', 'y'], 'additionalProperties': False},  # 128
  {'const': 'double_click'},  # 129
  {'type': 'object', 'properties': {'keys': 126, 'type': 129, 'x': 22, 'y': 22}, 'required': ['keys', 'type', 'x', 'y'], 'additionalProperties': False},  # 130
  {'type': 'object', 'properties': {'x': 22, 'y': 22}, 'required': ['x', 'y'], 'additionalProperties': False},  # 131
  {'type': 'array', 'items': 131},  # 132
  {'const': 'drag'},  # 133
  {'type': 'object', 'properties': {'keys': 126, 'path': 132, 'type': 133}, 'required': ['path', 'type'], 'additionalProperties': False},  # 134
  {'const': 'keypress'},  # 135
  {'type': 'object', 'properties': {'keys': 87, 'type': 135}, 'required': ['keys', 'type'], 'additionalProperties': False},  # 136
  {'const': 'move'},  # 137
  {'type': 'object', 'properties': {'keys': 126, 'type': 137, 'x': 22, 'y': 22}, 'required': ['type', 'x', 'y'], 'additionalProperties': False},  # 138
  {'const': 'screenshot'},  # 139
  {'type': 'object', 'properties': {'type': 139}, 'required': ['type'], 'additionalProperties': False},  # 140
  {'const': 'scroll'},  # 141
  {'type': 'object', 'properties': {'keys': 126, 'scroll_x': 22, 'scroll_y': 22, 'type': 141, 'x': 22, 'y': 22}, 'required': ['scroll_x', 'scroll_y', 'type', 'x', 'y'], 'additionalProperties': False},  # 142
  {'const': 'type'},  # 143
  {'type': 'object', 'properties': {'text': 5, 'type': 143}, 'required': ['text', 'type'], 'additionalProperties': False},  # 144
  {'const': 'wait'},  # 145
  {'type': 'object', 'properties': {'type': 145}, 'required': ['type'], 'additionalProperties': False},  # 146
  {'anyOf': [128, 130, 134, 136, 138, 140, 142, 144, 146]},  # 147
  {'type': 'array', 'items': 147},  # 148
  {'type': 'object', 'properties': {'code': 14, 'id': 5, 'message': 14}, 'required': ['id'], 'additionalProperties': False},  # 149
  {'type': 'array', 'items': 149},  # 150
  {'type': 'array', 'items': 62},  # 151
  {'type': 'array', 'items': 60},  # 152
  {'const': 'direct'},  # 153
  {'type': 'object', 'properties': {'type': 153}, 'required': ['type'], 'additionalProperties': False},  # 154
  {'const': 'program'},  # 155
  {'type': 'object', 'properties': {'caller_id': 5, 'type': 155}, 'required': ['caller_id', 'type'], 'additionalProperties': False},  # 156
  {'anyOf': [13, 154, 156]},  # 157
  {'type': 'object', 'properties': {'file_id': 5, 'image_url': 5, 'type': 63}, 'required': ['type'], 'additionalProperties': False},  # 158
  {'const': 'programmatic'},  # 159
  {'enum': ['direct', 'programmatic']},  # 160
  {'type': 'array', 'items': 160},  # 161
  {'anyOf': [13, 161]},  # 162
  {'enum': [False, True]},  # 163
  {},  # 164
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 164},  # 165
  {'anyOf': [13, 165]},  # 166
  {'anyOf': [13, 88, 89]},  # 167
  {'const': 'function'},  # 168
  {'type': 'object', 'properties': {'allowed_callers': 162, 'async': 163, 'defer_loading': 163, 'description': 14, 'name': 5, 'output_schema': 166, 'parameters': 166, 'strict': 167, 'type': 168}, 'required': ['name', 'parameters', 'strict', 'type'], 'additionalProperties': False},  # 169
  {'const': 'eq'},  # 170
  {'const': 'ne'},  # 171
  {'const': 'gt'},  # 172
  {'const': 'gte'},  # 173
  {'const': 'lt'},  # 174
  {'const': 'lte'},  # 175
  {'const': 'in'},  # 176
  {'const': 'nin'},  # 177
  {'enum': ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'nin']},  # 178
  {'anyOf': [5, 22]},  # 179
  {'type': 'array', 'items': 179},  # 180
  {'anyOf': [5, 22, 88, 89, 180]},  # 181
  {'type': 'object', 'properties': {'key': 5, 'type': 178, 'value': 181}, 'required': ['key', 'type', 'value'], 'additionalProperties': False},  # 182
  {'type': 'array', 'items': 164},  # 183
  {'const': 'and'},  # 184
  {'const': 'or'},  # 185
  {'enum': ['and', 'or']},  # 186
  {'type': 'object', 'properties': {'filters': 183, 'type': 186}, 'required': ['filters', 'type'], 'additionalProperties': False},  # 187
  {'anyOf': [13, 182, 187]},  # 188
  {'type': 'object', 'properties': {'embedding_weight': 22, 'text_weight': 22}, 'required': ['embedding_weight', 'text_weight'], 'additionalProperties': False},  # 189
  {'const': 'default-2024-11-15'},  # 190
  {'enum': ['auto', 'default-2024-11-15']},  # 191
  {'type': 'object', 'properties': {'hybrid_search': 189, 'ranker': 191, 'score_threshold': 22}, 'required': [], 'additionalProperties': False},  # 192
  {'const': 'file_search'},  # 193
  {'type': 'object', 'properties': {'filters': 188, 'max_num_results': 22, 'ranking_options': 192, 'type': 193, 'vector_store_ids': 87}, 'required': ['type', 'vector_store_ids'], 'additionalProperties': False},  # 194
  {'const': 'computer'},  # 195
  {'type': 'object', 'properties': {'type': 195}, 'required': ['type'], 'additionalProperties': False},  # 196
  {'const': 'windows'},  # 197
  {'const': 'mac'},  # 198
  {'const': 'linux'},  # 199
  {'const': 'ubuntu'},  # 200
  {'const': 'browser'},  # 201
  {'enum': ['windows', 'mac', 'linux', 'ubuntu', 'browser']},  # 202
  {'const': 'computer_use_preview'},  # 203
  {'type': 'object', 'properties': {'display_height': 22, 'display_width': 22, 'environment': 202, 'type': 203}, 'required': ['display_height', 'display_width', 'environment', 'type'], 'additionalProperties': False},  # 204
  {'type': 'boolean'},  # 205
  {'type': 'string', 'minLength': 1, 'pattern': '^(?=[A-Za-z0-9.-]{1,253}(?![\\s\\S]))[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\\.?(?![\\s\\S])'},  # 206
  {'type': 'array', 'maxItems': 100, 'items': 206},  # 207
  {'anyOf': [207, 13]},  # 208
  {'type': 'object', 'properties': {'allowed_domains': 208, 'blocked_domains': 208}, 'required': [], 'additionalProperties': False},  # 209
  {'anyOf': [209, 13]},  # 210
  {'const': 'medium'},  # 211
  {'enum': ['low', 'high', 'medium']},  # 212
  {'const': 'web_search'},  # 213
  {'const': 'web_search_2025_08_26'},  # 214
  {'enum': ['web_search', 'web_search_2025_08_26']},  # 215
  {'const': 'approximate'},  # 216
  {'type': 'string', 'pattern': '^[^\\r\\n\\u0000]*(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 256},  # 217
  {'anyOf': [217, 13]},  # 218
  {'type': 'string', 'pattern': '^[A-Z]{2}(?![\\s\\S])'},  # 219
  {'anyOf': [219, 13]},  # 220
  {'type': 'object', 'properties': {'type': 216, 'city': 218, 'country': 220, 'region': 218, 'timezone': 218}, 'required': [], 'additionalProperties': False},  # 221
  {'anyOf': [221, 13]},  # 222
  {'enum': ['default', 'unlimited']},  # 223
  {'enum': ['text', 'image']},  # 224
  {'type': 'array', 'minItems': 1, 'maxItems': 2, 'uniqueItems': True, 'items': 224},  # 225
  {'type': 'integer', 'minimum': 1, 'maximum': 128},  # 226
  {'type': 'object', 'properties': {'max_results': 226, 'caption': 205}, 'required': [], 'additionalProperties': False},  # 227
  {'required': ['image_settings']},  # 228
  {'contains': 115},  # 229
  {'required': ['search_content_types'], 'properties': {'search_content_types': 229}},  # 230
  {'if': 228, 'then': 230},  # 231
  {'type': 'object', 'properties': {'external_web_access': 205, 'filters': 210, 'search_context_size': 212, 'type': 215, 'user_location': 222, 'return_token_budget': 223, 'search_content_types': 225, 'image_settings': 227}, 'required': ['type'], 'additionalProperties': False, 'allOf': [231]},  # 232
  {'const': '1g'},  # 233
  {'const': '4g'},  # 234
  {'const': '16g'},  # 235
  {'const': '64g'},  # 236
  {'anyOf': [13, 233, 234, 235, 236]},  # 237
  {'const': 'disabled'},  # 238
  {'type': 'object', 'properties': {'type': 238}, 'required': ['type'], 'additionalProperties': False},  # 239
  {'type': 'object', 'properties': {'domain': 5, 'name': 5, 'value': 5}, 'required': ['domain', 'name', 'value'], 'additionalProperties': False},  # 240
  {'type': 'array', 'items': 240},  # 241
  {'const': 'allowlist'},  # 242
  {'type': 'object', 'properties': {'allowed_domains': 87, 'domain_secrets': 241, 'type': 242}, 'required': ['allowed_domains', 'type'], 'additionalProperties': False},  # 243
  {'anyOf': [239, 243]},  # 244
  {'const': 'skill_reference'},  # 245
  {'type': 'object', 'properties': {'skill_id': 5, 'type': 245, 'version': 5}, 'required': ['skill_id', 'type'], 'additionalProperties': False},  # 246
  {'const': 'application/zip'},  # 247
  {'const': 'base64'},  # 248
  {'type': 'object', 'properties': {'data': 5, 'media_type': 247, 'type': 248}, 'required': ['data', 'media_type', 'type'], 'additionalProperties': False},  # 249
  {'const': 'inline'},  # 250
  {'type': 'object', 'properties': {'description': 5, 'name': 5, 'source': 249, 'type': 250}, 'required': ['description', 'name', 'source', 'type'], 'additionalProperties': False},  # 251
  {'anyOf': [246, 251]},  # 252
  {'type': 'array', 'items': 252},  # 253
  {'const': 'container_auto'},  # 254
  {'type': 'object', 'properties': {'file_ids': 87, 'memory_limit': 237, 'network_policy': 244, 'skills': 253, 'type': 254}, 'required': ['type'], 'additionalProperties': False},  # 255
  {'type': 'object', 'properties': {'description': 5, 'name': 5, 'path': 5}, 'required': ['description', 'name', 'path'], 'additionalProperties': False},  # 256
  {'type': 'array', 'items': 256},  # 257
  {'const': 'local'},  # 258
  {'type': 'object', 'properties': {'skills': 257, 'type': 258}, 'required': ['type'], 'additionalProperties': False},  # 259
  {'const': 'container_reference'},  # 260
  {'type': 'object', 'properties': {'container_id': 5, 'type': 260}, 'required': ['container_id', 'type'], 'additionalProperties': False},  # 261
  {'anyOf': [13, 255, 259, 261]},  # 262
  {'const': 'shell'},  # 263
  {'type': 'object', 'properties': {'allowed_callers': 162, 'environment': 262, 'type': 263}, 'required': ['type'], 'additionalProperties': False},  # 264
  {'type': 'object', 'properties': {'type': 57}, 'required': ['type'], 'additionalProperties': False},  # 265
  {'const': 'lark'},  # 266
  {'const': 'regex'},  # 267
  {'enum': ['lark', 'regex']},  # 268
  {'const': 'grammar'},  # 269
  {'type': 'object', 'properties': {'definition': 5, 'syntax': 268, 'type': 269}, 'required': ['definition', 'syntax', 'type'], 'additionalProperties': False},  # 270
  {'anyOf': [265, 270]},  # 271
  {'const': 'custom'},  # 272
  {'type': 'object', 'properties': {'allowed_callers': 162, 'async': 163, 'defer_loading': 163, 'description': 5, 'format': 271, 'name': 5, 'type': 272}, 'required': ['name', 'type'], 'additionalProperties': False},  # 273
  {'const': 'server'},  # 274
  {'const': 'client'},  # 275
  {'enum': ['server', 'client']},  # 276
  {'const': 'tool_search'},  # 277
  {'type': 'object', 'properties': {'description': 14, 'execution': 276, 'parameters': 164, 'type': 277}, 'required': ['type'], 'additionalProperties': False},  # 278
  {'type': 'array', 'items': 224},  # 279
  {'const': 'web_search_preview'},  # 280
  {'const': 'web_search_preview_2025_03_11'},  # 281
  {'enum': ['web_search_preview', 'web_search_preview_2025_03_11']},  # 282
  {'type': 'object', 'properties': {'type': 216, 'city': 218, 'country': 220, 'region': 218, 'timezone': 218}, 'required': ['type'], 'additionalProperties': False},  # 283
  {'anyOf': [283, 13]},  # 284
  {'type': 'object', 'properties': {'search_content_types': 279, 'search_context_size': 212, 'type': 282, 'user_location': 284}, 'required': ['type'], 'additionalProperties': False},  # 285
  {'const': 'apply_patch'},  # 286
  {'type': 'object', 'properties': {'allowed_callers': 162, 'type': 286}, 'required': ['type'], 'additionalProperties': False},  # 287
  {'type': 'object', 'properties': {'read_only': 163, 'tool_names': 87}, 'required': [], 'additionalProperties': False},  # 288
  {'anyOf': [13, 87, 288]},  # 289
  {'const': 'connector_dropbox'},  # 290
  {'const': 'connector_gmail'},  # 291
  {'const': 'connector_googlecalendar'},  # 292
  {'const': 'connector_googledrive'},  # 293
  {'const': 'connector_microsoftteams'},  # 294
  {'const': 'connector_outlookcalendar'},  # 295
  {'const': 'connector_outlookemail'},  # 296
  {'const': 'connector_sharepoint'},  # 297
  {'enum': ['connector_dropbox', 'connector_gmail', 'connector_googlecalendar', 'connector_googledrive', 'connector_microsoftteams', 'connector_outlookcalendar', 'connector_outlookemail', 'connector_sharepoint']},  # 298
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 5},  # 299
  {'anyOf': [13, 299]},  # 300
  {'const': 'always'},  # 301
  {'const': 'never'},  # 302
  {'type': 'object', 'properties': {'always': 288, 'never': 288}, 'required': [], 'additionalProperties': False},  # 303
  {'anyOf': [13, 301, 302, 303]},  # 304
  {'const': 'mcp'},  # 305
  {'type': 'object', 'properties': {'allowed_callers': 162, 'allowed_tools': 289, 'authorization': 5, 'connector_id': 298, 'defer_loading': 163, 'headers': 300, 'require_approval': 304, 'server_description': 5, 'server_label': 5, 'server_url': 5, 'tunnel_id': 5, 'type': 305}, 'required': ['server_label', 'type'], 'additionalProperties': False},  # 306
  {'type': 'object', 'properties': {'file_ids': 87, 'memory_limit': 237, 'network_policy': 244, 'type': 10}, 'required': ['type'], 'additionalProperties': False},  # 307
  {'anyOf': [5, 307]},  # 308
  {'const': 'code_interpreter'},  # 309
  {'type': 'object', 'properties': {'allowed_callers': 162, 'container': 308, 'type': 309}, 'required': ['container', 'type'], 'additionalProperties': False},  # 310
  {'const': 'programmatic_tool_calling'},  # 311
  {'type': 'object', 'properties': {'type': 311}, 'required': ['type'], 'additionalProperties': False},  # 312
  {'const': 'generate'},  # 313
  {'const': 'edit'},  # 314
  {'enum': ['auto', 'generate', 'edit']},  # 315
  {'const': 'transparent'},  # 316
  {'const': 'opaque'},  # 317
  {'enum': ['auto', 'transparent', 'opaque']},  # 318
  {'anyOf': [13, 8, 9]},  # 319
  {'type': 'object', 'properties': {'file_id': 5, 'image_url': 5}, 'required': [], 'additionalProperties': False},  # 320
  {'const': 'gpt-image-1'},  # 321
  {'const': 'gpt-image-1-mini'},  # 322
  {'const': 'gpt-image-2'},  # 323
  {'const': 'gpt-image-2-2026-04-21'},  # 324
  {'const': 'gpt-image-2.5-sunburst'},  # 325
  {'const': 'gpt-image-2.5-sunburst-2026-09-08'},  # 326
  {'const': 'gpt-image-2.5-flare'},  # 327
  {'const': 'gpt-image-2.5-flare-2026-09-08'},  # 328
  {'const': 'gpt-image-1.5'},  # 329
  {'const': 'chatgpt-image-latest'},  # 330
  {'anyOf': [5, 321, 322, 323, 324, 325, 326, 327, 328, 329, 330]},  # 331
  {'enum': ['low', 'auto']},  # 332
  {'const': 'png'},  # 333
  {'const': 'webp'},  # 334
  {'const': 'jpeg'},  # 335
  {'enum': ['png', 'webp', 'jpeg']},  # 336
  {'const': 'xhigh'},  # 337
  {'const': 'max'},  # 338
  {'enum': ['low', 'high', 'auto', 'medium', 'xhigh', 'max']},  # 339
  {'const': '1024x1024'},  # 340
  {'const': '1024x1536'},  # 341
  {'const': '1536x1024'},  # 342
  {'anyOf': [10, 5, 340, 341, 342]},  # 343
  {'const': 'image_generation'},  # 344
  {'type': 'object', 'properties': {'action': 315, 'background': 318, 'input_fidelity': 319, 'input_image_mask': 320, 'model': 331, 'moderation': 332, 'output_compression': 22, 'output_format': 336, 'partial_images': 22, 'quality': 339, 'size': 343, 'type': 344}, 'required': ['type'], 'additionalProperties': False},  # 345
  {'const': 'local_shell'},  # 346
  {'type': 'object', 'properties': {'type': 346}, 'required': ['type'], 'additionalProperties': False},  # 347
  {'type': 'object', 'properties': {'allowed_callers': 162, 'async': 163, 'defer_loading': 163, 'description': 14, 'name': 5, 'output_schema': 166, 'parameters': 164, 'strict': 167, 'type': 168}, 'required': ['name', 'type'], 'additionalProperties': False},  # 348
  {'anyOf': [273, 348]},  # 349
  {'type': 'array', 'items': 349},  # 350
  {'const': 'namespace'},  # 351
  {'type': 'object', 'properties': {'description': 5, 'name': 5, 'tools': 350, 'type': 351}, 'required': ['description', 'name', 'tools', 'type'], 'additionalProperties': False},  # 352
  {'anyOf': [169, 194, 196, 204, 232, 264, 273, 278, 285, 287, 306, 310, 312, 345, 347, 352]},  # 353
  {'type': 'array', 'items': 353},  # 354
  {'anyOf': [13, 22]},  # 355
  {'type': 'object', 'properties': {'commands': 87, 'max_output_length': 355, 'timeout_ms': 355}, 'required': ['commands', 'max_output_length', 'timeout_ms'], 'additionalProperties': False},  # 356
  {'anyOf': [13, 259, 261]},  # 357
  {'const': 'timeout'},  # 358
  {'type': 'object', 'properties': {'type': 358}, 'required': ['type'], 'additionalProperties': False},  # 359
  {'const': 'exit'},  # 360
  {'type': 'object', 'properties': {'exit_code': 22, 'type': 360}, 'required': ['exit_code', 'type'], 'additionalProperties': False},  # 361
  {'anyOf': [359, 361]},  # 362
  {'type': 'object', 'properties': {'created_by': 5, 'outcome': 362, 'stderr': 5, 'stdout': 5}, 'required': ['outcome', 'stderr', 'stdout'], 'additionalProperties': False},  # 363
  {'type': 'array', 'items': 363},  # 364
  {'const': 'create_file'},  # 365
  {'type': 'object', 'properties': {'diff': 5, 'path': 5, 'type': 365}, 'required': ['diff', 'path', 'type'], 'additionalProperties': False},  # 366
  {'const': 'delete_file'},  # 367
  {'type': 'object', 'properties': {'path': 5, 'type': 367}, 'required': ['path', 'type'], 'additionalProperties': False},  # 368
  {'const': 'update_file'},  # 369
  {'type': 'object', 'properties': {'diff': 5, 'path': 5, 'type': 369}, 'required': ['diff', 'path', 'type'], 'additionalProperties': False},  # 370
  {'anyOf': [366, 368, 370]},  # 371
  {'const': 'input'},  # 372
  {'const': 'output'},  # 373
  {'const': 'unknown'},  # 374
  {'enum': ['input', 'output', 'unknown']},  # 375
  {'type': 'object', 'properties': {'categories': 87, 'moderation_stage': 375}, 'required': ['categories', 'moderation_stage'], 'additionalProperties': False},  # 376
  {'type': 'object', 'properties': {'code': 14, 'message': 5, 'moderation_details': 376, 'param': 14, 'type': 5}, 'required': ['code', 'message', 'param', 'type'], 'additionalProperties': False},  # 377
  {'const': 'none'},  # 378
  {'const': 'minimal'},  # 379
  {'anyOf': [13, 8, 9, 211, 337, 338, 378, 379]},  # 380
  {'type': 'object', 'properties': {'effort': 380}, 'required': [], 'additionalProperties': False},  # 381
  {'const': 'json_schema'},  # 382
  {'type': 'object', 'properties': {'description': 5, 'name': 5, 'schema': 165, 'strict': 167, 'type': 382}, 'required': ['name', 'schema', 'type'], 'additionalProperties': False},  # 383
  {'anyOf': [265, 383]},  # 384
  {'type': 'object', 'properties': {'format': 384}, 'required': ['format'], 'additionalProperties': False},  # 385
  {'const': 'exec'},  # 386
  {'type': 'object', 'properties': {'command': 87, 'env': 299, 'timeout_ms': 355, 'type': 386, 'user': 14, 'working_directory': 14}, 'required': ['command', 'env', 'type'], 'additionalProperties': False},  # 387
  {'type': 'object', 'properties': {'annotations': 164, 'description': 14, 'input_schema': 164, 'name': 5}, 'required': ['input_schema', 'name'], 'additionalProperties': False},  # 388
  {'type': 'array', 'items': 388},  # 389
  {'const': 'mcp_protocol_error'},  # 390
  {'type': 'object', 'properties': {'code': 22, 'message': 5, 'type': 390}, 'required': ['code', 'message', 'type'], 'additionalProperties': False},  # 391
  {'const': 'mcp_tool_execution_error'},  # 392
  {'type': 'object', 'properties': {'content': 164, 'type': 392}, 'required': ['content', 'type'], 'additionalProperties': False},  # 393
  {'const': 'http_error'},  # 394
  {'type': 'object', 'properties': {'code': 22, 'message': 5, 'type': 394}, 'required': ['code', 'message', 'type'], 'additionalProperties': False},  # 395
  {'anyOf': [13, 391, 393, 395]},  # 396
  {'anyOf': [396, 5]},  # 397
  {'type': 'object', 'properties': {'agent_name': 5}, 'required': ['agent_name'], 'additionalProperties': False},  # 398
  {'anyOf': [13, 398]},  # 399
)
# END generated conversation shapes

def _content_matches(value, index):
    """Check selected history fields. Application strings and argument objects stay opaque."""
    node = _CONTENT_NODES[index]
    if not node:
        return True  # Arbitrary JSON, including application-supplied schemas.
    if 'const' in node:
        return type(value) is type(node['const']) and value == node['const']
    if 'enum' in node and not any(type(value) is type(v) and value == v for v in node['enum']):
        return False
    if 'anyOf' in node and not any(_content_matches(value, i) for i in node['anyOf']):
        return False
    if 'allOf' in node and not all(_content_matches(value, i) for i in node['allOf']):
        return False
    if 'if' in node:
        return not _content_matches(value, node['if']) or _content_matches(value, node['then'])
    kind = node.get('type')
    if isinstance(value, dict):
        if kind not in (None, 'object') or any(k not in value for k in node.get('required', ())):
            return False
        props = node.get('properties', {})
        if 'type' in props and 'type' in value and not _content_matches(value['type'], props['type']):
            return False
        for key, child in value.items():
            if key == 'type' and key in props:
                continue
            rule = props.get(key, node.get('additionalProperties'))
            if (rule is False or re.search(r'[\ud800-\udfff]', key)
                    or rule is not None and not _content_matches(child, rule)):
                return False
        return True
    if isinstance(value, list):
        if kind not in (None, 'array') or not node.get('minItems', 0) <= len(value) <= node.get('maxItems', len(value)):
            return False
        if 'items' in node and not all(_content_matches(child, node['items']) for child in value):
            return False
        if node.get('uniqueItems') and len(value) != len(set(value)):
            return False  # The generator restricts this to scalar enumerations.
        return 'contains' not in node or any(_content_matches(child, node['contains']) for child in value)
    if isinstance(value, str):
        if (kind not in (None, 'string') or len(value) < node.get('minLength', 0)
                or re.search(r'[\ud800-\udfff]', value)):
            return False
        limit = node.get('x-q4t-max-utf8-bytes')
        if limit is not None and (len(value) > limit or len(value.encode()) > limit):
            return False
        return 'pattern' not in node or re.fullmatch(node['pattern'], value) is not None
    if type(value) in (int, Decimal):
        if kind == 'integer':
            return (-(1 << 53) < value < (1 << 53)
                    and (type(value) is int or value == value.to_integral_value())
                    and node.get('minimum', value) <= value <= node.get('maximum', value))
        if kind == 'number':
            # The native reader requires finite doubles. Compare the original
            # exact value to the bounds after checking representable range.
            try:
                number = float(value)
            except OverflowError:
                return False
            if not math.isfinite(number) or number == 0 and value != 0:
                return False
        return kind in (None, 'number') and node.get('minimum', value) <= value <= node.get('maximum', value)
    return ((value is None and kind in (None, 'null'))
            or (type(value) is bool and kind in (None, 'boolean')))


def _item_value(value, allowed):
    if 'any' in allowed:
        return True
    if isinstance(value, str):
        return ('string' in allowed or bool(value) and 'nonempty_string' in allowed
                or '='+value in allowed)
    if isinstance(value, bool):
        return 'boolean' in allowed or ('true' if value else 'false') in allowed
    kind = {list:'array', dict:'object', type(None):'null', int:'number', Decimal:'number'}
    return kind.get(type(value)) in allowed


def _check_agent_arguments(source):
    """Check kSchemaJsonLimits without converting or replacing the original JSON text."""
    def token(spelling):
        if len(spelling) > 16384:
            raise ValueError('Oversized agent argument number')

    def invalid(_):
        raise ValueError('Invalid agent argument number')

    # Keep the pair sequence so a duplicate never disappears inside a nested object.
    class Object(list):
        pass

    remaining, string_bytes = 65536, 16 << 20

    def visit(value, depth):
        nonlocal remaining, string_bytes
        remaining -= 1
        if remaining < 0:
            raise ValueError('Too many agent argument values')
        if isinstance(value, str):
            string_bytes -= len(value.encode())
            if string_bytes < 0:
                raise ValueError('Oversized agent argument strings')
        elif isinstance(value, list):
            if depth >= 64:
                raise ValueError('Excessive agent argument depth')
            if isinstance(value, Object):
                seen = set()
                for name, child in value:
                    if name in seen:
                        raise ValueError('Duplicate agent argument key')
                    seen.add(name)
                    visit(name, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in value:
                    visit(child, depth + 1)

    try:
        obj = json.loads(source, object_pairs_hook=Object, parse_int=token,
                         parse_float=token, parse_constant=invalid)
    except RecursionError:
        raise ValueError('Excessive agent argument depth') from None
    if not isinstance(obj, Object):
        raise ValueError('Expected an agent argument object')
    visit(obj, 0)


def _check_history_item(row, selected, profiles):
    def matches(shape):
        return (all(k in row for k in shape['required'])
                and all(_item_value(v, shape['fields'].get(k, ()))
                        for k, v in row.items() if k not in ('type', 'id'))
                and all(k not in row or _content_matches(row[k], i)
                        for k, i in shape.get('members', {}).items()))

    kind = row.get('type')
    if (not isinstance(kind, str) or not any(map(matches, profiles.get(kind, ())))
            or kind == 'mcp_approval_response' and row.get('request_id') != row.get('approval_request_id')):
        raise ValueError('Unexpected history item')
    if kind in ('multi_agent_call', 'multi_agent_call_output'):
        if not 1 <= len(row['call_id'].encode()) <= 256:
            raise ValueError('Invalid agent history call ID')
        if kind == 'multi_agent_call':
            _check_agent_arguments(row['arguments'])
    _check_history_projection(row, selected, profiles is _ITEM_FIELDS)


def _conversation_item(result, item_id, selected):
    row = _read_object(result)
    if row.get('id') != item_id:
        raise ValueError('Unexpected conversation item')
    _check_history_item(row, selected, _ITEM_FIELDS)
    return row


def read_conversation_item(client, conversation_id: str, item_id: str, *, include=()) -> dict:
    """Read the requested item once. A read cannot confirm an unacknowledged write."""
    result, selected = _conversation_item_request(client, conversation_id, item_id, include)
    return _conversation_item(result, item_id, selected)


async def read_conversation_item_async(client, conversation_id: str, item_id: str, *, include=()) -> dict:
    """Async single read, using the original conversation and item IDs."""
    result, selected = _conversation_item_request(client, conversation_id, item_id, include)
    return _conversation_item(await result, item_id, selected)


def read_conversation_item_page(client, conversation_id: str, **options) -> dict:
    """Pass processed_ids in reading order. Only append IDs after committing a page."""
    return _history_page(*_conversation_page_request(client, conversation_id, **options))


async def read_conversation_item_page_async(client, conversation_id: str, **options) -> dict:
    """Read once and propagate a removed cursor without restarting at the first page."""
    result, *context = _conversation_page_request(client, conversation_id, **options)
    return _history_page(await result, *context)
