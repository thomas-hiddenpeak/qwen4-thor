"""Read q4t Files pages with OpenAI or AsyncOpenAI, preserving the last cursor."""
import re

from tools.examples.chat_client import load_json


def _identity(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value)


class _Body:
    """Account for decoded bytes, including whitespace and escaped filenames."""

    def __init__(self, response, limit):
        media = response.headers.get_list('content-type')
        if (response.status_code != 200 or 'content-range' in response.headers
                or len(media) != 1 or ',' in media[0]
                or media[0].partition(';')[0].strip().lower() != 'application/json'):
            raise ValueError('Expected a complete Files JSON page')
        # A native 1024-byte filename can expand sixfold in JSON.
        self.remaining = 65536 + 8192 * limit
        self.content = bytearray()

    def append(self, chunk):
        if len(chunk) > self.remaining:
            raise ValueError('Files page exceeds byte limit')
        self.remaining -= len(chunk)
        self.content.extend(chunk)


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
                or error.response.headers.get('x-should-retry') == 'false'
                or self.query['limit'] == 1):
            return False
        # Enter the small-page range directly, even from the 10,000 default.
        # Subsequent failures can only shrink the same traversal to one.
        self.query['limit'] = min(16, self.query['limit'] // 2)
        return True

    def accept(self, content):
        page = load_json(content)
        if (not isinstance(page, dict) or page.get('object') != 'list'
                or type(page.get('has_more')) is not bool or not isinstance(page.get('data'), list)
                or len(page['data']) > self.query['limit']):
            raise ValueError('Invalid Files page')
        rows = page['data']
        for row in rows:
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


def iter_file_pages(client, *, limit=10000, order='desc', purpose=None, after=None):
    """Yield checked JSON pages. Only retry a rejected page at a smaller size."""
    from openai import APIStatusError
    pages = _Pages(limit, order, purpose, after)
    files = client.with_options(max_retries=0).files.with_streaming_response
    while True:
        try:
            with files.list(**pages.query) as response:
                body = _Body(response.http_response, pages.query['limit'])
                # Check each decoded transport chunk before asking for another.
                for chunk in response.iter_bytes():
                    body.append(chunk)
        except APIStatusError as error:
            if pages.reduce(error):
                continue
            raise
        page, more = pages.accept(body.content)
        del body
        yield page
        if not more:
            return


async def iter_file_pages_async(client, *, limit=10000, order='desc', purpose=None, after=None):
    """AsyncOpenAI counterpart. No prefetch or retry on cancellation."""
    from openai import APIStatusError
    pages = _Pages(limit, order, purpose, after)
    files = client.with_options(max_retries=0).files.with_streaming_response
    while True:
        try:
            async with files.list(**pages.query) as response:
                body = _Body(response.http_response, pages.query['limit'])
                async for chunk in response.iter_bytes():
                    body.append(chunk)
        except APIStatusError as error:
            if pages.reduce(error):
                continue
            raise
        page, more = pages.accept(body.content)
        del body
        yield page
        if not more:
            return
