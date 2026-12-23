"""Single-request native vector search. An interrupted search may have touched the store."""
from copy import deepcopy
import re

from .stream_client import prepare_vector_search
from .write_client import _response_text, single_write_client


def _send(client, store_id, request):
    if not isinstance(store_id, str) or not re.fullmatch('vs_[A-Za-z0-9_-]{1,125}', store_id):
        raise ValueError('Expected a vector store ID')
    body = deepcopy(request)
    read = prepare_vector_search(body)
    # Avoid the generated POST paginator. Native searches produce one terminal page.
    reply = single_write_client(client).post('/vector_stores/'+store_id+'/search', body=body,
        cast_to=object, options={'headers': {'X-Stainless-Raw-Response': 'true'}})
    return reply, read


def search_vector_store_once(client, store_id: str, request: dict) -> dict:
    """Send once and check the original JSON before handing over any hit."""
    reply, read = _send(client, store_id, request)
    return read(_response_text(reply))


async def search_vector_store_once_async(client, store_id: str, request: dict) -> dict:
    """Async first search. A lost reply never triggers another request."""
    reply, read = _send(client, store_id, request)
    return read(_response_text(await reply))
