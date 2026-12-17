"""Make one SDK write without following redirects or retrying a lost response."""
from threading import Lock
from typing import TypeVar

_Client = TypeVar('_Client')


def single_write_client(client: _Client) -> _Client:
    """Return a disposable OpenAI or AsyncOpenAI view for one write.

    Call a single generated method or a relative SDK POST/PUT/PATCH/DELETE.
    Use the original client for reads and closing the shared HTTP transport.
    A transport error leaves the outcome unknown. Reconcile before resubmitting.
    """
    # Keep this helper usable on its own, including with older reader packages.
    scoped = client.with_options(max_retries=0)
    request = getattr(scoped, 'request', None)
    if scoped is client or not callable(request):
        raise ValueError('Expected a private SDK request client')
    base = str(getattr(scoped, 'base_url', ''))
    if ('?' in base or '#' in base or getattr(scoped, 'default_query', None)
            or getattr(getattr(scoped, '_client', None), 'params', None)):
        raise ValueError('Unexpected SDK query on write')
    # A failed attempt also consumes this view. Guard concurrent use before
    # returning an async coroutine or entering a synchronous transport.
    used = Lock()

    def write(cast_to, options, *args, **kwargs):
        if not used.acquire(blocking=False):
            raise ValueError('Single-write client already used')
        if str(options.method).upper() not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            raise ValueError('Expected an SDK write')
        path = options.url
        if (not isinstance(path, str) or not path.startswith('/') or path.startswith('//')
                or any(ch in path for ch in ('?', '#', '\\'))):
            raise ValueError('Expected a relative SDK resource path')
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
    return scoped
