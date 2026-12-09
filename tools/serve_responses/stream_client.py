"""Read the final resource from an OpenAI Responses event stream."""
from collections.abc import Mapping


def _field(value, name):
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


class ResponseStreamError(RuntimeError):
    """An in-band API error. The original event retains every wire field."""

    def __init__(self, event, response_id):
        self.event = event
        self.response_id = response_id
        self.code = _field(event, 'code')
        self.param = _field(event, 'param')
        self.sequence_number = _field(event, 'sequence_number')
        super().__init__(_field(event, 'message') or 'Responses stream error')


class ResponseStreamProtocolError(ValueError):
    """The event stream did not establish a single final resource."""

    def __init__(self, message, response_id):
        self.response_id = response_id
        super().__init__(message)


_TERMINALS = {
    'response.completed': 'completed',
    'response.failed': 'failed',
    'response.incomplete': 'incomplete',
}


class _Terminal:
    def __init__(self, response_id):
        self.response_id = response_id
        self.response = None

    def accept(self, event):
        kind = _field(event, 'type')
        if kind == 'error':
            raise ResponseStreamError(event, self.response_id)
        if self.response is not None:
            raise ResponseStreamProtocolError(
                'Event after terminal response', self.response_id)
        if kind not in _TERMINALS and kind not in (
                'response.created', 'response.queued', 'response.in_progress'):
            return
        resource = _field(event, 'response')
        identifier = _field(resource, 'id')
        if not isinstance(identifier, str) or not identifier:
            raise ResponseStreamProtocolError(
                'Response event has no resource ID', self.response_id)
        if self.response_id is not None and identifier != self.response_id:
            raise ResponseStreamProtocolError(
                'Response ID changed in stream', self.response_id)
        self.response_id = identifier
        if kind in _TERMINALS:
            if _field(resource, 'status') != _TERMINALS[kind]:
                raise ResponseStreamProtocolError(
                    'Terminal event and resource status differ', identifier)
            self.response = resource

    def finish(self):
        if self.response is None:
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        return self.response


def read_response_terminal(events, *, response_id=None):
    """Consume a sync SDK stream and return its original final Response object."""
    terminal = _Terminal(response_id)
    for event in events:
        terminal.accept(event)
    return terminal.finish()


async def read_response_terminal_async(events, *, response_id=None):
    """Consume an async SDK stream with the same terminal and error contract."""
    terminal = _Terminal(response_id)
    async for event in events:
        terminal.accept(event)
    return terminal.finish()
