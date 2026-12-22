"""Read q4t Files pages with OpenAI or AsyncOpenAI, preserving the last cursor."""
import asyncio
import re
import time

from tools.examples.chat_client import ProtocolError, load_json
from tools.examples.deadline_http import complete_body_length
from tools.serve_responses.stream_client import _recovery_client
from tools.serve_responses.write_client import _pin_operation_defaults, _transport_headers


def _identity(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value)


def _complete_json(headers):
    media = headers.get_list('content-type')
    return ('content-range' not in headers and len(media) == 1 and ',' not in media[0]
            and media[0].partition(';')[0].strip().lower() == 'application/json')


def _retry_delay(headers):
    """Return seconds, or None to leave the timing decision to the caller."""
    if [s.strip().lower() for s in headers.get_list('x-should-retry')] not in ([], ['true']):
        return None
    hints = [(value.strip(), scale) for name, scale in (('retry-after', 1000), ('retry-after-ms', 1))
             for value in headers.get_list(name)]
    if not hints:
        return 0
    if len(hints) != 1 or not re.fullmatch(r'[0-9]{1,4}', hints[0][0]):
        return None
    value, scale = hints[0]
    ms = int(value) * scale
    # Never shorten the server's requested delay. At most five one-second waits.
    return ms / 1000 if ms <= 1000 else None


class _Body:
    """Account for decoded bytes, including whitespace and escaped filenames."""

    def __init__(self, response, limit):
        if response.status_code != 200 or not _complete_json(response.headers):
            raise ValueError('Expected a complete Files JSON page')
        # A native 1024-byte filename can expand sixfold in JSON.
        self.remaining = 65536 + 8192 * limit
        self.headers = response.headers
        self.content = bytearray()

    def append(self, chunk):
        if len(chunk) > self.remaining:
            raise ValueError('Files page exceeds byte limit')
        self.remaining -= len(chunk)
        self.content.extend(chunk)

    def finish(self):
        if not complete_body_length(self.headers, len(self.content)):
            raise ValueError('Inconsistent Files response length')
        return self.content


class _Pages:
    def __init__(self, limit, order, purpose, after):
        if type(limit) is not int or not 1 <= limit <= 10000:
            raise ValueError('Files limit must be 1..10000')
        if order not in ('asc', 'desc') or (purpose is not None and not isinstance(purpose, str)):
            raise ValueError('Invalid Files order or purpose')
        if after is not None and not _identity(after):
            raise ValueError('Invalid Files cursor')
        self.query = dict(limit=limit, order=order)
        if purpose is not None:
            self.query['purpose'] = purpose
        if after is not None:
            self.query['after'] = after
        self.seen = {after} if after is not None else set()
        self.previous = None

    def reduce(self, error):
        # Only the public-page reservation can be fixed by reducing limit.
        if (error.status_code != 503 or error.code != 'file_list_memory_exhausted'
                or self.query['limit'] == 1 or not _complete_json(error.response.headers)):
            return None
        delay = _retry_delay(error.response.headers)
        if (delay is None or len(error.response.content) >= 65536 or
                not complete_body_length(error.response.headers, len(error.response.content))):
            return None
        # The SDK also accepts top-level codes and JSON with duplicate keys.
        try:
            envelope = load_json(error.response.content)
        except ProtocolError:
            return None
        detail = envelope.get('error') if isinstance(envelope, dict) else None
        if not isinstance(detail, dict) or detail.get('code') != error.code:
            return None
        # Enter the small-page range directly, even from the 10,000 default.
        # Subsequent failures can only shrink the same traversal to one.
        self.query['limit'] = min(16, self.query['limit'] // 2)
        return delay

    def accept(self, content):
        page = load_json(content, exact_numbers=True)
        if (not isinstance(page, dict) or page.get('object') != 'list'
                or type(page.get('has_more')) is not bool or not isinstance(page.get('data'), list)
                or len(page['data']) > self.query['limit']):
            raise ValueError('Invalid Files page')
        rows = page['data']
        for row in rows:
            # The exact decoder keeps rounded fractions as Decimal. Only
            # losslessly represented integral floats may become cursor keys.
            stamp = row.get('created_at') if isinstance(row, dict) else None
            if type(stamp) is float and stamp.is_integer() and 0 <= stamp < 2**53:
                row['created_at'] = int(stamp)
            if (not isinstance(row, dict) or row.get('object') != 'file'
                    or not _identity(row.get('id')) or row['id'] in self.seen
                    or type(row.get('created_at')) is not int or not 0 <= row['created_at'] < 2**53
                    or not isinstance(row.get('purpose'), str)
                    or ('purpose' in self.query and row['purpose'] != self.query['purpose'])):
                raise ValueError('Invalid, repeated or unrequested file')
            position = (row['created_at'], row['id'])
            if self.previous is not None and (position > self.previous) != (self.query['order'] == 'asc'):
                raise ValueError('Files page out of order')
            self.previous = position
            self.seen.add(row['id'])
        if (page.get('first_id') != (rows[0]['id'] if rows else '')
                or page.get('last_id') != (rows[-1]['id'] if rows else '')
                or (not rows and page['has_more'])):
            raise ValueError('Invalid Files page cursors')
        # Capture both decisions before giving the caller a mutable dictionary.
        if page['has_more']:
            self.query['after'] = page['last_id']
        return page, page['has_more']


def _file_reader(client):
    # Keep the recovery client's redirect, query and workload retry guards.
    # A page can be built after a yield, retry delay or async key lookup.
    scoped = _recovery_client(client)
    _pin_operation_defaults(client, scoped)
    headers = scoped._q4t_operation_headers
    if headers is not None:
        build = scoped._build_request

        def check():
            if _transport_headers(scoped) != headers:
                raise ValueError('Shared HTTP headers changed during Files traversal')

        def checked(*args, **kwargs):
            check()
            request = build(*args, **kwargs)
            check()
            return request

        scoped._build_request = checked
    return scoped.files.with_streaming_response


def iter_file_pages(client, *, limit=10000, order='desc', purpose=None, after=None):
    """Yield checked JSON pages. Only retry a rejected page at a smaller size."""
    from openai import APIStatusError
    pages = _Pages(limit, order, purpose, after)
    files = _file_reader(client)
    while True:
        try:
            with files.list(**pages.query) as response:
                body = _Body(response.http_response, pages.query['limit'])
                # Check each decoded transport chunk before asking for another.
                for chunk in response.iter_bytes():
                    body.append(chunk)
        except APIStatusError as error:
            delay = pages.reduce(error)
            if delay is None:
                raise
            if delay:
                time.sleep(delay)
            continue
        page, more = pages.accept(body.finish())
        del body
        yield page
        if not more:
            return


async def iter_file_pages_async(client, *, limit=10000, order='desc', purpose=None, after=None):
    """AsyncOpenAI counterpart. No prefetch or retry on cancellation."""
    from openai import APIStatusError
    pages = _Pages(limit, order, purpose, after)
    files = _file_reader(client)
    while True:
        try:
            async with files.list(**pages.query) as response:
                body = _Body(response.http_response, pages.query['limit'])
                async for chunk in response.iter_bytes():
                    body.append(chunk)
        except APIStatusError as error:
            delay = pages.reduce(error)
            if delay is None:
                raise
            if delay:
                await asyncio.sleep(delay)
            continue
        page, more = pages.accept(body.finish())
        del body
        yield page
        if not more:
            return
