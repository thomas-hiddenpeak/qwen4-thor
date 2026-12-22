"""Read stored Chat turns with OpenAI or AsyncOpenAI and the q4t schema."""
import asyncio
from decimal import InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re
import time

from tools.examples import chat_client as chat
from tools.serve_responses.stream_client import _recovery_client
from tools.serve_responses.write_client import _pin_operation_defaults, _transport_headers
from tools.examples.deadline_http import complete_body_length, remaining as time_left


MAX_MESSAGES = 4096  # StoredChats::Save


def stored_messages_validator(schema_path=None):
    """Compile the local application schema and its cross-field checks once."""
    from tools.serve_protocol.check_contract import Validator

    path = (Path(schema_path) if schema_path is not None else
            Path(__file__).resolve().parents[2] / 'docs/serve-application-v1.schema.json')
    schema = json.loads(path.read_bytes())
    return Validator({
        '$ref': '#/$defs/stored_chat_messages',
        '$defs': schema['$defs'],
    })


def _check_response(response):
    response.raise_for_status()
    media = response.headers.get_list('content-type')
    if (response.status_code != 200 or 'content-range' in response.headers or
            len(media) != 1 or ',' in media[0] or
            media[0].partition(';')[0].strip().lower() != 'application/json'):
        raise ValueError('expected a complete stored message JSON page')


def _decode_page(content):
    from tools.serve_protocol.check_contract import strict_json

    try:
        # json.loads(bytes) also accepts UTF-16/32. Decode the wire contract
        # first and retain exact numbers through validation of citation spans.
        return strict_json(content.decode('utf-8'), native_numbers=True)
    except (InvalidOperation, OverflowError, RecursionError) as exc:
        raise ValueError('invalid stored message JSON') from exc


def _check_slice(page, completion_id, query, expected_count):
    from tools.serve_protocol.check_contract import stored_tool_field_error, tool_history_errors

    # Match StoredChatMessageId and StoredChats::Messages. A self-consistent
    # pair of page cursors alone cannot identify the requested completion.
    options = {**query, **(query.get('extra_query') or {})}
    limit = options.get('limit', 20)
    order = options.get('order', 'asc')
    after = options.get('after')
    if type(limit) is not int or not 1 <= limit <= 100 or order not in ('asc', 'desc'):
        raise ValueError('invalid stored message page options')
    bound = MAX_MESSAGES if expected_count is None else expected_count
    prefix = (completion_id + ':').encode('ascii')

    def identity(index):
        return 'chatmsg_' + hashlib.sha256(prefix + str(index).encode('ascii')).hexdigest()

    def position(key):
        # Look up at most one opaque cursor per page. No global ID cache.
        for index in range(bound):
            if identity(index) == key:
                return index
        raise ValueError('stored message cursor outside this completion')

    rows = page['data']
    if order == 'desc':
        if after is not None:
            start = position(after) - 1
        elif expected_count is not None:
            start = expected_count - 1
        else:
            start = position(rows[0]['id']) if rows else -1
        remaining, step = start + 1, -1
    else:
        start = position(after) + 1 if after is not None else 0
        remaining, step = bound - start, 1

    # With no total, ascending pages can legitimately end before the cap.
    if order == 'desc' or expected_count is not None:
        if len(rows) != min(limit, remaining) or page['has_more'] != (remaining > limit):
            raise ValueError('stored message page does not match remaining count')
    elif (len(rows) > min(limit, remaining) or
          page['has_more'] and (len(rows) != limit or remaining <= limit)):
        raise ValueError('stored message page exceeds limit or has invalid continuation')
    for offset, row in enumerate(rows):
        if row['id'] != identity(start + step * offset):
            raise ValueError('wrong stored Chat completion or message position')
        # Callers may supply a standard validator that ignores q4t keywords.
        error = stored_tool_field_error(row)
        if error is not None:
            raise ValueError(error.message)

    # has_more is relative to the requested order. In descending order
    # the after cursor, not has_more, tells us about newer messages.
    if order == 'desc':
        earlier = page['has_more']
        later = bound - start - 1 if after is not None else 0
        rows = rows[::-1]
    else:
        earlier = start > 0
        later = remaining - len(rows) if page['has_more'] else 0
    for error in tool_history_errors(rows, earlier=earlier, later=later):
        raise ValueError('invalid stored Chat history: ' + error.message)


def _check_target(completion_id, expected_count):
    if not isinstance(completion_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', completion_id):
        raise ValueError('invalid stored completion ID')
    if expected_count is not None and (type(expected_count) is not int or
                                       not 0 <= expected_count <= MAX_MESSAGES):
        raise ValueError('invalid stored message count')


def _validate_page(content, completion_id, validator, expected_count, query, headers):
    from tools.serve_protocol.check_contract import (
        StoredPageError, StoredToolFieldError, stored_cursor_error)

    if not complete_body_length(headers, len(content)):
        raise ValueError('inconsistent stored Chat response length')
    page = _decode_page(content)
    try:
        validator.validate(page)
    except (StoredToolFieldError, StoredPageError) as exc:
        raise ValueError(exc.message) from None
    # Standard validators ignore q4t extensions. Position checks below also
    # cover duplicates when the caller supplies one of those validators.
    cursor = stored_cursor_error(page, page['data'], 'message')
    if cursor is not None:
        raise ValueError(cursor.message)
    _check_slice(page, completion_id, query, expected_count)
    return page


def _bind_page(headers, history, query):
    if history is not None:
        history.bind_page(headers)
    else:
        extra = query.get('extra_query') or {}
        if 'q4t_history_id' in extra:
            from tools.examples.chat_client import _history_header
            if _history_header(headers, True) != extra['q4t_history_id']:
                raise ValueError('stored Chat history changed')


def _history_client(client):
    # A private SDK copy can still share the header dictionary and HTTP
    # transport. Keep the original project (including absent defaults).
    reader = _recovery_client(client)
    _pin_operation_defaults(client, reader)
    build = reader._build_request

    def check_headers():
        if _transport_headers(reader) != reader._q4t_operation_headers:
            raise ValueError('Shared HTTP headers changed during stored Chat read')

    def checked(*args, **kwargs):
        # SDK retries and asynchronous key resolution also pass this point.
        check_headers()
        request = build(*args, **kwargs)
        check_headers()
        return request

    reader._build_request = checked
    return reader


def _page_client(client):
    # Keep ordinary GET retries for standalone reads. A full turn and
    # pressure-aware traversal already manage their own request budget.
    reader = _history_client(client)
    reader.max_retries = client.max_retries
    return reader


def _sync_page(client, completion_id, validator, expected_count, query, remaining, history=None,
               deadline=None):
    _check_target(completion_id, expected_count)
    if remaining <= 0:
        raise ValueError('stored Chat history exceeds byte limit')
    content = bytearray()
    messages = client.chat.completions.messages.with_streaming_response
    with messages.list(completion_id, **query) as response:
        _check_response(response.http_response)
        _bind_page(response.http_response.headers, history, query)
        for chunk in response.iter_bytes(chunk_size=64 * 1024):
            if deadline is not None:
                time_left(deadline)
            if len(chunk) > remaining - len(content):
                raise ValueError('stored Chat history exceeds byte limit')
            content.extend(chunk)
    return _validate_page(content, completion_id, validator, expected_count, query,
                          response.http_response.headers), len(content)


def list_stored_messages(client, completion_id, *, validator, expected_count=None, **query):
    """Check one page and its visible tool turns. Edges can span pages."""
    from tools.examples.chat_client import MAX_RESPONSE_BYTES

    _check_target(completion_id, expected_count)
    page, _ = _sync_page(_page_client(client), completion_id, validator, expected_count,
                         query, MAX_RESPONSE_BYTES)
    return page


async def _async_page(client, completion_id, validator, expected_count, query, remaining, history=None,
                      deadline=None):
    _check_target(completion_id, expected_count)
    if remaining <= 0:
        raise ValueError('stored Chat history exceeds byte limit')
    # The SDK context closes the response on cancellation, header failure
    # and overflow. Count decoded bytes even without a Content-Length header.
    content = bytearray()
    messages = client.chat.completions.messages.with_streaming_response
    async with messages.list(completion_id, **query) as response:
        _check_response(response.http_response)
        _bind_page(response.http_response.headers, history, query)
        async for chunk in response.iter_bytes(chunk_size=64 * 1024):
            if deadline is not None:
                time_left(deadline)
            if len(chunk) > remaining - len(content):
                raise ValueError('stored Chat history exceeds byte limit')
            content.extend(chunk)
    return _validate_page(content, completion_id, validator, expected_count, query,
                          response.http_response.headers), len(content)


async def list_stored_messages_async(client, completion_id, *, validator, expected_count=None, **query):
    """Read and check one AsyncOpenAI page, retaining the requested order."""
    from tools.examples.chat_client import MAX_RESPONSE_BYTES

    _check_target(completion_id, expected_count)
    page, _ = await _async_page(_page_client(client), completion_id, validator, expected_count,
                                query, MAX_RESPONSE_BYTES)
    return page


class _HistoryReader:
    """Count received bytes (including whitespace) and re-encoded pages separately."""

    def __init__(self, client, completion_id, expected_count, page_size, shrink_on_pressure,
                 require_history_id, expected_history_id, *, from_turn=False):
        from tools.examples.chat_client import MAX_RESPONSE_BYTES, _StoredMessages

        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError('invalid stored message page size')
        if type(shrink_on_pressure) is not bool:
            raise ValueError('shrink_on_pressure must be boolean')
        self.history = _StoredMessages(completion_id, expected_count, require_history_id=require_history_id,
                                       expected_history_id=expected_history_id)
        self.page_size = page_size
        self.wire_left = self.encoded_left = MAX_RESPONSE_BYTES
        self.client = client
        if not from_turn:
            self.client = _history_client(client) if shrink_on_pressure else _page_client(client)
        self.status_errors = ()
        if shrink_on_pressure:
            from openai import APIStatusError

            self.status_errors = (APIStatusError,)

    def reduce(self, error):
        size = self.history.reduced_limit(self.page_size, error.status_code,
                                          error.response.headers, error.response.content)
        if size is None:
            return False
        self.page_size = size
        return True

    def query(self, deadline):
        if min(self.wire_left, self.encoded_left) <= 0:
            raise ValueError('stored Chat history exceeds byte limit')
        query = dict(order='asc', limit=self.page_size)
        if deadline is not None:
            query['timeout'] = _request_timeout(self.client, deadline)
        if self.history.expected_history_id is not None:
            query['extra_query'] = {'q4t_history_id': self.history.expected_history_id}
        if self.history.after is not None:
            query['after'] = self.history.after
        return query

    def add(self, page, size):
        from tools.examples.chat_client import dump_json

        self.wire_left -= size
        self.encoded_left -= len(dump_json(page, max_bytes=self.encoded_left).encode())
        self.history.add(page, self.page_size)


def restore_stored_history(client, completion_id, *, validator, expected_count=None, page_size=100,
                           shrink_on_pressure=False, require_history_id=False, expected_history_id=None):
    """Restore complete input turns. Require a history ID to exclude legacy pages."""
    reader = _HistoryReader(client, completion_id, expected_count, page_size, shrink_on_pressure,
                            require_history_id, expected_history_id)
    return _sync_history(reader, validator)


def _sync_history(reader, validator, deadline=None, inputs=None):
    completion_id, expected_count = reader.history.completion_id, reader.history.expected
    while reader.history.more:
        try:
            page, size = _sync_page(reader.client, completion_id, validator, expected_count,
                                    reader.query(deadline), reader.wire_left, reader.history, deadline)
        except reader.status_errors as error:
            if reader.reduce(error):
                continue
            raise
        reader.add(page, size)
        del page
    return reader.history.finish(inputs)


async def restore_stored_history_async(client, completion_id, *, validator,
                                       expected_count=None, page_size=100, shrink_on_pressure=False,
                                       require_history_id=False, expected_history_id=None):
    """Read ascending AsyncOpenAI pages without prefetching or exposing a partial history."""
    reader = _HistoryReader(client, completion_id, expected_count, page_size, shrink_on_pressure,
                            require_history_id, expected_history_id)
    return await _async_history(reader, validator)


async def _async_history(reader, validator, deadline=None, inputs=None):
    completion_id, expected_count = reader.history.completion_id, reader.history.expected
    while reader.history.more:
        try:
            page, size = await _async_page(reader.client, completion_id, validator, expected_count,
                                           reader.query(deadline), reader.wire_left, reader.history, deadline)
        except reader.status_errors as error:
            if reader.reduce(error):
                continue
            raise
        reader.add(page, size)
        del page
    return reader.history.finish(inputs)


def _request_timeout(client, deadline):
    """Cap each SDK transport phase without increasing stricter client limits."""
    left = time_left(deadline)
    previous = client.timeout
    if previous is None:
        return left
    if isinstance(previous, (int, float)):
        return min(left, previous)
    return type(previous)(**{phase: min(left, limit) if limit is not None else left
                             for phase, limit in previous.as_dict().items()})


class _StoredTurn:
    """Pin the original input and verify the detail before requesting any pages."""

    def __init__(self, client, completion_id, request, *, expected_count, page_size,
                 shrink_on_pressure, expected_history_id, preserve_tool_arguments, received_sse,
                 timeout):
        if timeout is None:
            timeout = chat.DEFAULT_REQUEST_TIMEOUT_MS / 1000
        if type(timeout) not in (float, int) or not 0 < timeout <= chat.MAX_REQUEST_TIMEOUT_MS / 1000:
            raise ValueError('invalid stored Chat timeout')
        self.deadline = time.monotonic() + timeout
        chat._check_stored_id(completion_id)
        chat._check_history_options(page_size, expected_count, shrink_on_pressure)
        if expected_history_id is not None and not chat._valid_history_id(expected_history_id):
            raise ValueError('invalid expected stored Chat history ID')
        if type(preserve_tool_arguments) is not bool:
            raise ValueError('preserve_tool_arguments must be boolean')
        if (not isinstance(request, dict) or request.get('store') is not True or
                request.get('request_id', completion_id) != completion_id):
            raise ValueError('expected the original stored Chat request')
        chat.validate_model_id(request.get('model'))
        chat._check_chat_mode(request, require_input=False)
        self.inputs = chat._stored_turn_inputs(request, expected_count, expected_history_id)
        self.body = chat._pin_receipt(request)
        self.received = chat._received_stream(received_sse, self.body, completion_id)
        self.expected_count = len(self.inputs) if self.inputs is not None else expected_count
        self.preserve = preserve_tool_arguments
        self.condition = expected_history_id
        self.id = completion_id
        self.page_size = page_size
        self.shrink = shrink_on_pressure
        self.client = _history_client(client)

    def retrieve(self):
        options = {'timeout': _request_timeout(self.client, self.deadline)}
        if self.condition is not None:
            options['extra_query'] = {'q4t_history_id': self.condition}
        return self.client.chat.completions.with_streaming_response.retrieve(self.id, **options)

    def bind(self, response):
        _check_response(response)
        self.headers = response.headers
        self.tag = chat._history_header(self.headers, True)
        if self.condition is not None and self.condition != self.tag:
            raise ValueError('stored Chat history changed')
        self.content = io.BytesIO()

    def append(self, chunk):
        time_left(self.deadline)
        if len(chunk) > chat.MAX_RESPONSE_BYTES - self.content.tell():
            raise ValueError('stored Chat detail exceeds byte limit')
        self.content.write(chunk)

    def pages(self):
        with self.content as data:
            if not complete_body_length(self.headers, data.tell()):
                raise ValueError('inconsistent stored Chat response length')
            data.seek(0)
            result = chat.read_json(data, preserve_tool_arguments=self.preserve)
        self.completion = chat._checked_completion(self.body, result, self.id, self.preserve)
        chat._check_received_stream(self.received, self.completion)
        return _HistoryReader(self.client, self.id, self.expected_count, self.page_size,
                              self.shrink, True, self.tag, from_turn=True)

    def finish(self, messages):
        time_left(self.deadline)
        return dict(completion=self.completion, messages=messages, history_id=self.tag)


def restore_stored_turn(client, completion_id, request, *, validator, page_size=100,
                        expected_count=None, shrink_on_pressure=False, expected_history_id=None,
                        preserve_tool_arguments=False, received_sse=None, timeout=None):
    """Read one matching answer and input via OpenAI. timeout is in seconds."""
    turn = _StoredTurn(client, completion_id, request, page_size=page_size,
                       expected_count=expected_count, shrink_on_pressure=shrink_on_pressure,
                       expected_history_id=expected_history_id, received_sse=received_sse,
                       preserve_tool_arguments=preserve_tool_arguments, timeout=timeout)
    with turn.retrieve() as response:
        turn.bind(response.http_response)
        for chunk in response.iter_bytes(chunk_size=64 * 1024):
            turn.append(chunk)
    return turn.finish(_sync_history(turn.pages(), validator, turn.deadline, turn.inputs))


async def restore_stored_turn_async(client, completion_id, request, *, validator, page_size=100,
                                    expected_count=None, shrink_on_pressure=False, expected_history_id=None,
                                    preserve_tool_arguments=False, received_sse=None, timeout=None):
    """AsyncOpenAI equivalent with a shared deadline and cancellation on timeout."""
    turn = _StoredTurn(client, completion_id, request, page_size=page_size,
                       expected_count=expected_count, shrink_on_pressure=shrink_on_pressure,
                       expected_history_id=expected_history_id, received_sse=received_sse,
                       preserve_tool_arguments=preserve_tool_arguments, timeout=timeout)
    async with asyncio.timeout(time_left(turn.deadline)):
        async with turn.retrieve() as response:
            turn.bind(response.http_response)
            async for chunk in response.iter_bytes(chunk_size=64 * 1024):
                turn.append(chunk)
        return turn.finish(await _async_history(turn.pages(), validator, turn.deadline, turn.inputs))
