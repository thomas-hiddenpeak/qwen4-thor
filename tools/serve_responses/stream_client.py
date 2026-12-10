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


def _valid_sequence(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


class ResponseStreamCursor:
    """Position for retrieving the same response after an interrupted stream."""

    def __init__(self, response_id=None, sequence_number=None):
        if response_id is not None and (not isinstance(response_id, str) or not response_id):
            raise ValueError('Expected a nonempty response ID')
        if sequence_number is not None and (
                response_id is None or not _valid_sequence(sequence_number)):
            raise ValueError('A saved sequence requires an ID and a nonnegative safe integer')
        self._response_id = response_id
        self._sequence_number = sequence_number

    @property
    def response_id(self):
        return self._response_id

    @property
    def sequence_number(self):
        return self._sequence_number

    def _bind(self, identifier):
        if not isinstance(identifier, str) or not identifier:
            raise ResponseStreamProtocolError('Missing response ID for stream cursor', self.response_id)
        if self.response_id is not None and identifier != self.response_id:
            raise ResponseStreamProtocolError('Response ID differs from stream cursor', self.response_id)
        self._response_id = identifier

    def _record(self, identifier, sequence, *, commit):
        expected = 0 if self.sequence_number is None else self.sequence_number + 1
        if not _valid_sequence(sequence) or sequence != expected:
            raise ResponseStreamProtocolError('Unexpected response event sequence', self.response_id or identifier)
        self._bind(identifier)
        if commit:
            self._sequence_number = sequence


class _Terminal:
    def __init__(self, response_id, cursor):
        self.cursor = cursor
        if cursor is not None and response_id is not None:
            cursor._bind(response_id)
        self.response_id = cursor.response_id if cursor is not None else response_id
        self.response = None
        self.terminal_sequence = None

    def accept(self, event):
        kind = _field(event, 'type')
        if kind == 'error':
            raise ResponseStreamError(event, self.response_id)
        if self.response is not None:
            raise ResponseStreamProtocolError(
                'Event after terminal response', self.response_id)
        if self.cursor is not None and (not isinstance(kind, str) or not kind):
            raise ResponseStreamProtocolError('Missing response event type', self.response_id)
        if kind in _TERMINALS or kind in (
                'response.created', 'response.queued', 'response.in_progress'):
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
        if self.cursor is not None:
            sequence = _field(event, 'sequence_number')
            self.cursor._record(self.response_id, sequence, commit=self.response is None)
            if self.response is not None:
                self.terminal_sequence = sequence

    def finish(self):
        if self.response is None:
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        if self.cursor is not None:
            # A late transport error must leave the terminal eligible for replay.
            self.cursor._record(self.response_id, self.terminal_sequence, commit=True)
        return self.response


def read_response_terminal(events, *, response_id=None, cursor=None):
    """Consume a sync SDK stream and return its original final Response object."""
    terminal = _Terminal(response_id, cursor)
    for event in events:
        terminal.accept(event)
    return terminal.finish()


async def read_response_terminal_async(events, *, response_id=None, cursor=None):
    """Consume an async SDK stream with the same terminal and error contract."""
    terminal = _Terminal(response_id, cursor)
    async for event in events:
        terminal.accept(event)
    return terminal.finish()
