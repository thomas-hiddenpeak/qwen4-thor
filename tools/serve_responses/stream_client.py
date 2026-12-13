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
_TEXT_ONLY = frozenset(('harassment', 'harassment/threatening', 'hate', 'hate/threatening',
                        'illicit', 'illicit/violent', 'sexual/minors'))
_CATEGORIES = _TEXT_ONLY.union(('self-harm', 'self-harm/instructions', 'self-harm/intent',
                                'sexual', 'violence', 'violence/graphic'))


def _review_policy(request, response_id):
    """Freeze the posted options before advancing a caller's SDK iterator."""
    if request is None:
        return None
    if not isinstance(request, Mapping):
        raise ResponseStreamProtocolError('Expected the original request options', response_id)
    extra = request.get('extra_body')
    if extra is not None:
        if not isinstance(extra, Mapping):
            raise ResponseStreamProtocolError('Invalid extra body', response_id)
        request = {**request, **extra}
    options = request.get('moderation')
    if options is None:
        return None
    policy = _field(options, 'policy')
    if not isinstance(options, Mapping) or (policy is not None and not isinstance(policy, Mapping)):
        raise ResponseStreamProtocolError('Invalid moderation policy', response_id)
    modes = []
    for direction in ('input', 'output'):
        rule = _field(policy, direction)
        mode = 'score' if rule is None else _field(rule, 'mode')
        if mode not in ('score', 'block'):
            raise ResponseStreamProtocolError('Invalid moderation mode', response_id)
        modes.append(mode)
    return (*modes, _field(request.get('prompt_cache_options'), 'prewarm') is True)


def _short_text(value, limit):
    try:
        return isinstance(value, str) and 0 < len(value.encode()) <= limit
    except UnicodeError:
        return False


def _valid_report(value):
    if not isinstance(value, Mapping):
        return False
    if value.get('type') == 'error':
        return (len(value) == 3 and _short_text(value.get('code'), 128)
                and _short_text(value.get('message'), 1024))
    if (value.get('type') != 'moderation_result' or len(value) != 6
            or not isinstance(value.get('model'), str) or not value['model']):
        return False
    flags, scores, applied = (value.get(k) for k in (
        'categories', 'category_scores', 'category_applied_input_types'))
    if not all(isinstance(m, Mapping) and set(m) == _CATEGORIES for m in (flags, scores, applied)):
        return False
    for name, flag in flags.items():
        score, types = scores[name], applied[name]
        if (type(flag) is not bool or type(score) not in (int, float) or not 0 <= score <= 1
                or not isinstance(types, list) or len(types) > 2
                or any(t not in ('text', 'image') for t in types)
                or len(types) != len(set(types)) or ('image' in types and name in _TEXT_ONLY)
                or (not types and (score or flag))):
            return False
    return value.get('flagged') is any(flags.values())


def _review(resource, policy, response_id, saw_output=False):
    reports = _field(resource, 'moderation')
    cost = _field(resource, 'q4t_moderation_usage')
    status = _field(resource, 'status')
    if cost is None and ('q4t_moderation_usage' in resource if isinstance(resource, Mapping)
                         else hasattr(resource, 'q4t_moderation_usage')):
        raise ResponseStreamProtocolError('Null moderation usage', response_id)
    # Cancellation and failure may precede either classifier.
    if reports is None and cost is None:
        if policy is not None and status in ('completed', 'incomplete'):
            raise ResponseStreamProtocolError('Missing requested moderation receipt', response_id)
        return resource
    # The 2.x SDK keeps the wire dictionary. The 3.x SDK builds typed reports.
    if hasattr(reports, 'model_dump'):
        reports = reports.model_dump(exclude_unset=True)
    if (not isinstance(reports, Mapping) or set(reports) != {'input', 'output'}
            or not all(_valid_report(r) for r in reports.values())):
        raise ResponseStreamProtocolError('Invalid moderation reports', response_id)
    models = [r['model'] for r in reports.values() if r['type'] == 'moderation_result']
    if (len(set(models)) > 1 or not isinstance(cost, Mapping)
            or set(cost) != {'input_tokens', 'output_tokens', 'total_tokens', 'model_steps'}
            or not all(_valid_sequence(n) for n in cost.values())
            or not len(models) <= cost['model_steps'] <= 2
            or cost['input_tokens'] < len(models)
            or (cost['model_steps'] == 0 and cost['input_tokens'] != 0)
            or not len(models) <= cost['output_tokens'] <= 512 * cost['model_steps']
            or cost['total_tokens'] != cost['input_tokens'] + cost['output_tokens']):
        raise ResponseStreamProtocolError('Inconsistent moderation usage or models', response_id)
    if status in ('failed', 'cancelled'):
        return resource
    filtered = _field(_field(resource, 'incomplete_details'), 'reason') == 'content_filter'
    prewarm = policy is not None and policy[2]
    blocked = None
    if policy is not None:
        for direction, mode in zip(('input', 'output'), policy[:2]):
            report = reports[direction]
            skipped = direction == 'output' and (prewarm or blocked == 'input')
            if skipped != (report.get('code') == 'moderation_not_executed'):
                raise ResponseStreamProtocolError('Unexpected skipped review', response_id)
            if skipped:
                continue
            if mode == 'block':
                if report['type'] == 'error':
                    raise ResponseStreamProtocolError('Missing blocking decision', response_id)
                if report['flagged']:
                    blocked = direction
        if filtered != (blocked is not None):
            raise ResponseStreamProtocolError('Moderation decision differs from outcome', response_id)
    if filtered or prewarm:
        usage = _field(resource, 'usage')
        if ((filtered and status != 'incomplete') or saw_output or _field(resource, 'output') != []
                or _field(resource, 'q4t_audio') is not None or _field(resource, 'output_text')
                or ((prewarm or blocked == 'input') and cost['model_steps'] > 1)
                or (prewarm and not _zero_usage(usage, 'output_tokens'))
                or (blocked == 'input' and not all(_zero_usage(usage, key) for key in
                    ('input_tokens', 'output_tokens', 'total_tokens')))):
            raise ResponseStreamProtocolError('Unexpected output after moderation or prewarm', response_id)
    return resource


def _zero_usage(usage, key):
    value = _field(usage, key)
    return type(value) is int and value == 0


def _stored_terminal(resource, response_id, policy, saw_output=False):
    if (not isinstance(response_id, str) or not response_id or
            _field(resource, 'object') != 'response' or _field(resource, 'id') != response_id):
        raise ResponseStreamProtocolError('Stored response differs from the streamed resource', response_id)
    status = _field(resource, 'status')
    if not isinstance(status, str) or status not in _STORED_TERMINALS:
        raise ResponseStreamProtocolError('Stored response has no terminal status', response_id)
    return _review(resource, policy, response_id, saw_output)


def read_response_resource(resource, *, request=None, response_id=None):
    """Check a terminal JSON or retrieved SDK resource and preserve its type."""
    if response_id is None:
        response_id = _field(resource, 'id')
    return _stored_terminal(resource, response_id, _review_policy(request, response_id))


def _valid_sequence(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


class ResponseStreamCursor:
    """Position for retrieving the same response after an interrupted stream."""

    def __init__(self, response_id=None, sequence_number=None, *, saw_output=False):
        if response_id is not None and (not isinstance(response_id, str) or not response_id):
            raise ValueError('Expected a nonempty response ID')
        if sequence_number is not None and (
                response_id is None or not _valid_sequence(sequence_number)):
            raise ValueError('A saved sequence requires an ID and a nonnegative safe integer')
        if type(saw_output) is not bool or (saw_output and sequence_number is None):
            raise ValueError('An output marker requires a saved event position')
        self._saw_output = saw_output
        self._response_id = response_id
        self._sequence_number = sequence_number

    @property
    def response_id(self):
        return self._response_id

    @property
    def sequence_number(self):
        return self._sequence_number

    @property
    def saw_output(self):
        return self._saw_output

    def _bind(self, identifier):
        if not isinstance(identifier, str) or not identifier:
            raise ResponseStreamProtocolError('Missing response ID for stream cursor', self.response_id)
        if self.response_id is not None and identifier != self.response_id:
            raise ResponseStreamProtocolError('Response ID differs from stream cursor', self.response_id)
        self._response_id = identifier

    def _record(self, identifier, sequence, *, commit, saw_output=False):
        expected = 0 if self.sequence_number is None else self.sequence_number + 1
        if not _valid_sequence(sequence) or sequence != expected:
            raise ResponseStreamProtocolError('Unexpected response event sequence', self.response_id or identifier)
        self._bind(identifier)
        if commit:
            self._sequence_number = sequence
            self._saw_output |= saw_output


class _Terminal:
    def __init__(self, response_id, cursor, can_retrieve, request):
        self.cursor = cursor
        self.can_retrieve = can_retrieve
        if cursor is not None and response_id is not None:
            cursor._bind(response_id)
        self.response_id = cursor.response_id if cursor is not None else response_id
        self.policy = _review_policy(request, self.response_id)
        self.saw_output = cursor.saw_output if cursor is not None else False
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
        if (kind.endswith('.delta') or kind.startswith('response.output_item.')
                or _field(event, 'output_index') is not None):
            self.saw_output = True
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
            elif (_field(resource, 'output') or _field(resource, 'q4t_audio') is not None
                  or _field(resource, 'output_text')):
                self.saw_output = True
        if self.cursor is not None:
            sequence = _field(event, 'sequence_number')
            self.cursor._record(self.response_id, sequence, commit=self.response is None,
                                saw_output=self.saw_output)
            if self.response is not None:
                self.terminal_sequence = sequence

    def finish(self):
        if self.response is None:
            if self.can_retrieve and isinstance(self.response_id, str) and self.response_id:
                return None
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        # A rejected receipt must leave the terminal eligible for replay.
        _review(self.response, self.policy, self.response_id, self.saw_output)
        if self.cursor is not None:
            self.cursor._record(self.response_id, self.terminal_sequence, commit=True)
        return self.response


def read_response_terminal(events, *, response_id=None, cursor=None, retrieve_stored=None, request=None):
    """Pass the original request to require its review on the terminal or single lookup."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request)
    for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return _stored_terminal(retrieve_stored(terminal.response_id), terminal.response_id,
                                terminal.policy, terminal.saw_output)
    return resource


async def read_response_terminal_async(events, *, response_id=None, cursor=None, retrieve_stored=None, request=None):
    """As read_response_terminal, awaiting the optional lookup once on clean exhaustion."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request)
    async for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return _stored_terminal(await retrieve_stored(terminal.response_id), terminal.response_id,
                                terminal.policy, terminal.saw_output)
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
