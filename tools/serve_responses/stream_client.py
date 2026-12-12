"""Read final resources from OpenAI Responses and Assistants streams."""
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
_STORED_TERMINALS = frozenset((*_TERMINALS.values(), 'cancelled'))


def _stored_terminal(resource, response_id):
    if _field(resource, 'object') != 'response' or _field(resource, 'id') != response_id:
        raise ResponseStreamProtocolError('Stored response differs from the streamed resource', response_id)
    status = _field(resource, 'status')
    if not isinstance(status, str) or status not in _STORED_TERMINALS:
        raise ResponseStreamProtocolError('Stored response has no terminal status', response_id)
    return resource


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
    def __init__(self, response_id, cursor, can_retrieve):
        self.cursor = cursor
        self.can_retrieve = can_retrieve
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
        if not isinstance(kind, str) or not kind:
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
            if self.can_retrieve and isinstance(self.response_id, str) and self.response_id:
                return None
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        if self.cursor is not None:
            # A late transport error must leave the terminal eligible for replay.
            self.cursor._record(self.response_id, self.terminal_sequence, commit=True)
        return self.response


def read_response_terminal(events, *, response_id=None, cursor=None, retrieve_stored=None):
    """Read the terminal event, optionally looking up a known ID after clean exhaustion."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None)
    for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return _stored_terminal(retrieve_stored(terminal.response_id), terminal.response_id)
    return resource


async def read_response_terminal_async(events, *, response_id=None, cursor=None, retrieve_stored=None):
    """Read an async SDK stream, awaiting the optional lookup once on clean exhaustion."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None)
    async for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return _stored_terminal(await retrieve_stored(terminal.response_id), terminal.response_id)
    return resource


_ASSISTANT_RUN_END = frozenset('thread.run.' + status for status in (
    'requires_action', 'cancelled', 'failed', 'completed', 'incomplete', 'expired'))
_MESSAGE_EVENTS = frozenset('thread.message.' + status for status in (
    'created', 'in_progress', 'delta', 'completed', 'incomplete'))
_RUN_SNAPSHOTS = _ASSISTANT_RUN_END | {
    'thread.run.created', 'thread.run.queued', 'thread.run.in_progress', 'thread.run.cancelling'}


class AssistantStreamError(RuntimeError):
    """An Assistants error event with its original SDK payload."""

    def __init__(self, event):
        self.event = event
        self.data = _field(event, 'data')
        super().__init__(_field(self.data, 'message') or 'Assistants stream error')


class _AssistantMessages:
    def __init__(self):
        self.by_id = {}
        self.identity = None
        self.ended = False

    def accept(self, event):
        kind, data = _field(event, 'event'), _field(event, 'data')
        if kind == 'error':
            raise AssistantStreamError(event)
        if self.ended and kind != 'done':
            raise ValueError('Event after the final Assistant run')
        if kind in _RUN_SNAPSHOTS:
            identity = (_field(data, 'id'), _field(data, 'thread_id'))
            if not all(isinstance(part, str) and part for part in identity):
                raise ValueError('Missing Assistant run or thread ID')
            if self.identity is not None and self.identity != identity:
                raise ValueError('Assistant run or thread changed in stream')
            self.identity = identity
            if kind in _ASSISTANT_RUN_END:
                if _field(data, 'status') != kind.removeprefix('thread.run.'):
                    raise ValueError('Invalid final Assistant run')
                self.ended = True
        if kind in _MESSAGE_EVENTS:
            message_id = _field(data, 'id')
            if not isinstance(message_id, str) or not message_id:
                raise ValueError('Missing Assistant message ID')
            if self.by_id.setdefault(message_id, None) is not None:
                raise ValueError('Event after the final Assistant message')
            if kind in ('thread.message.completed', 'thread.message.incomplete'):
                if _field(data, 'status') != kind.removeprefix('thread.message.'):
                    raise ValueError('Assistant message and event status differ')
                self.by_id[message_id] = data

    def finish(self):
        if not self.ended:
            raise ValueError('Stream ended before the final Assistant run')
        for message in self.by_id.values():
            if message is None:
                raise ValueError('Stream ended before the final Assistant message')
            if (_field(message, 'run_id'), _field(message, 'thread_id')) != self.identity:
                raise ValueError('Assistant message belongs to a different run or thread')
        return list(self.by_id.values())


def read_assistant_messages(events):
    """Consume one Run stream and return its completed and incomplete SDK messages."""
    messages = _AssistantMessages()
    for event in events:
        messages.accept(event)
    return messages.finish()


async def read_assistant_messages_async(events):
    """Consume one asynchronous Run stream, including a tool-only leg with no messages."""
    messages = _AssistantMessages()
    async for event in events:
        messages.accept(event)
    return messages.finish()
