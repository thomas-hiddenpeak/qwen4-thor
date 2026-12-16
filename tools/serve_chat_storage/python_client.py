"""Read a stored input-message page with the official Python SDK and q4t schema."""
from decimal import InvalidOperation
import hashlib
import json
from pathlib import Path
import re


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


def _read_page(response):
    from tools.serve_protocol.check_contract import strict_json

    response.raise_for_status()
    media = response.headers.get_list('content-type')
    if (response.status_code != 200 or 'content-range' in response.headers or
            len(media) != 1 or ',' in media[0] or
            media[0].partition(';')[0].strip().lower() != 'application/json'):
        raise ValueError('expected a complete stored message JSON page')
    try:
        # json.loads(bytes) also accepts UTF-16/32. Decode the wire contract
        # first and retain exact numbers through validation of citation spans.
        return strict_json(response.content.decode('utf-8'), native_numbers=True)
    except (InvalidOperation, OverflowError, RecursionError) as exc:
        raise ValueError('invalid stored message JSON') from exc


def _check_slice(page, completion_id, query, expected_count):
    from tools.serve_protocol.check_contract import tool_history_errors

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
        role = row['role']
        if role != 'assistant' and ('tool_calls' in row or 'function_call' in row):
            raise ValueError('stored calls require an assistant message')
        if role != 'tool' and 'tool_call_id' in row:
            raise ValueError('stored result ID requires a tool message')
        if role == 'tool' and row['content'] is None and row['content_parts'] is None:
            raise ValueError('missing stored tool result')
        if role == 'function' and (
                not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', row.get('name') or '') or
                row['content_parts'] is not None or
                row.keys() - {'id', 'role', 'name', 'content', 'content_parts'}):
            raise ValueError('invalid stored function result')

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


def list_stored_messages(client, completion_id, *, validator, expected_count=None, **query):
    """Check one page and its visible tool turns. Edges can span pages."""
    if not isinstance(completion_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', completion_id):
        raise ValueError('invalid stored completion ID')
    if expected_count is not None and (type(expected_count) is not int or
                                       not 0 <= expected_count <= MAX_MESSAGES):
        raise ValueError('invalid stored message count')
    response = client.chat.completions.messages.with_raw_response.list(
        completion_id, **query).http_response
    page = _read_page(response)
    validator.validate(page)
    data = page['data']
    first = data[0]['id'] if data else None
    last = data[-1]['id'] if data else None
    if (page['first_id'] != first or page['last_id'] != last or
            (page['has_more'] and not data)):
        raise ValueError('stored message page cursors disagree with its entries')
    _check_slice(page, completion_id, query, expected_count)
    return page


def restore_stored_history(client, completion_id, *, validator, expected_count=None, page_size=100):
    """Read ascending SDK pages and return input history only after all turns match."""
    from tools.examples.chat_client import restore_stored_messages

    if type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError('invalid stored message page size')

    def pages():
        options = dict(order='asc', limit=page_size)
        while True:
            page = list_stored_messages(client, completion_id, validator=validator,
                                        expected_count=expected_count, **options)
            yield page
            if not page['has_more']:
                return
            options['after'] = page['last_id']

    return restore_stored_messages(completion_id, pages(), expected_count=expected_count)
