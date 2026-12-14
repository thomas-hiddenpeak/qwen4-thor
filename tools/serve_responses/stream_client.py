"""Read final resources from OpenAI Responses and Assistants streams."""
import base64
import hashlib
from collections.abc import Mapping


def _field(value, name):
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _has_field(value, name):
    return name in value if isinstance(value, Mapping) else hasattr(value, name)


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


def _posted(request, response_id):
    """Freeze the posted options before advancing a caller's SDK iterator."""
    if request is None:
        return {}
    if not isinstance(request, Mapping):
        raise ResponseStreamProtocolError('Expected the original request options', response_id)
    extra = request.get('extra_body')
    if extra is not None:
        if not isinstance(extra, Mapping):
            raise ResponseStreamProtocolError('Invalid extra body', response_id)
        request = {**request, **extra}
    return request


def _review_policy(request, response_id):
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
    if cost is None and _has_field(resource, 'q4t_moderation_usage'):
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


def _speech_text(resource, response_id):
    # Match ResponsesOutput::SpeechTranscript, including a last refusal and
    # excluding reasoning and child-agent messages.
    output = _field(resource, 'output')
    if not isinstance(output, list):
        raise ResponseStreamProtocolError('Missing speech output items', response_id)
    for item in reversed(output):
        if _field(item, 'type') == 'reasoning' or _field(item, 'agent') is not None:
            continue
        if _field(item, 'type') != 'message' or _field(item, 'role') != 'assistant':
            return ''
        parts = _field(item, 'content')
        if not isinstance(parts, list):
            raise ResponseStreamProtocolError('Missing speech content', response_id)
        text = []
        for part in parts:
            kind = _field(part, 'type')
            if kind in ('output_text', 'refusal'):
                value = _field(part, 'text' if kind == 'output_text' else 'refusal')
                if not isinstance(value, str):
                    raise ResponseStreamProtocolError('Invalid speech content', response_id)
                text.append(value)
        return ''.join(text)
    return ''


_AUDIO_LIMIT = 32 * 1024 * 1024  # ResponsesOutput::kStorageLimit


def _pcm(encoded, limit, response_id):
    if isinstance(encoded, str) and 0 < len(encoded) <= limit:
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            pass
        else:
            if base64.b64encode(data).decode('ascii') == encoded:
                return data
    raise ResponseStreamProtocolError('Invalid canonical audio data', response_id)


def _matches_segment(observed, expected, *, begins, ends):
    # A caller may enter on a suffix and/or finish via a stored GET.
    if begins and ends:
        return observed == expected
    if begins:
        return expected.startswith(observed)
    if ends:
        return expected.endswith(observed)
    return observed in expected


class _Speech:
    """Check only the native opt-in. A saved cursor can start inside the audio."""

    def __init__(self, suffix=False):
        self.suffix = suffix
        self.phase = 0
        self.data = []
        self.text = []
        self.size = 0

    def accept(self, kind, event, identifier):
        if not kind.startswith('response.audio.'):
            if not self.phase and kind in ('response.created', 'response.in_progress',
                                            'response.output_text.delta', 'response.refusal.delta'):
                self.suffix = False
            return
        field = kind[len('response.audio.'):]
        if self.suffix and not self.phase:
            self.phase = {'done': 1, 'transcript.delta': 2, 'transcript.done': 3}.get(field, 0)
        if field == 'delta' and self.phase in (0, 1):
            value = _field(event, 'delta')
            _pcm(value, 64 * 1024, identifier)
            self.data.append(value)
            self.phase = 1
        elif field == 'done' and self.phase == 1:
            self.phase = 2
            return
        elif field == 'transcript.delta' and self.phase in (2, 3):
            value = _field(event, 'delta')
            if not _short_text(value, _AUDIO_LIMIT):
                raise ResponseStreamProtocolError('Invalid speech transcript', identifier)
            self.text.append(value)
            self.phase = 3
        elif field == 'transcript.done' and self.phase == 3:
            self.phase = 4
            return
        else:
            raise ResponseStreamProtocolError('Unexpected audio event order', identifier)
        self.size += len(value.encode())
        if self.size > _AUDIO_LIMIT or len(self.data) + len(self.text) > _AUDIO_LIMIT // 256:
            raise ResponseStreamProtocolError('Audio event capacity exceeded', identifier)

    def matches(self, audio, stored):
        if not self.phase:
            return stored or self.suffix
        if not stored and self.phase != 4:
            return False
        for actual, expected, done in ((''.join(self.data), audio['data'], self.phase >= 2),
                                       (''.join(self.text), audio['transcript'], self.phase == 4)):
            if not _matches_segment(actual, expected, begins=not self.suffix, ends=done):
                return False
        return True


def _audio(resource, identifier, speech, *, stored):
    audio = _field(resource, 'q4t_audio')
    if speech is None and audio is None:
        return resource
    completed = _field(resource, 'status') == 'completed'
    text = _speech_text(resource, identifier) if completed else ''
    if not text:
        if audio is not None or (completed and speech is not None and speech.phase):
            raise ResponseStreamProtocolError('Unexpected speech without an answer', identifier)
        return resource  # Cancellation or budget exhaustion can retain partial events.
    if (not isinstance(audio, Mapping) or len(audio) != 6 or audio.get('format') != 'pcm16'
            or audio.get('sample_rate_hz') != 24000 or type(audio.get('channels')) is not int
            or audio['channels'] != 1 or audio.get('transcript') != text
            or not _short_text(text, _AUDIO_LIMIT)):
        raise ResponseStreamProtocolError('Missing or inconsistent speech receipt', identifier)
    data = _pcm(audio.get('data'), _AUDIO_LIMIT, identifier)
    if len(data) % 2 or audio.get('sha256') != hashlib.sha256(data).hexdigest():
        raise ResponseStreamProtocolError('Invalid speech samples or digest', identifier)
    if speech is not None and not speech.matches(audio, stored):
        raise ResponseStreamProtocolError('Stream differs from speech receipt', identifier)
    return resource


_TEXT_EVENTS = {'response.' + kind + '.' + action: (action, kind)
                for kind in ('output_text', 'refusal') for action in ('delta', 'done')}


class _Messages:
    """Compare each visible message's received interval with its terminal parts."""

    def __init__(self, suffix):
        self.suffix = suffix
        self.rows = {}
        self.size = 0

    def _value(self, value, rid):
        if not isinstance(value, str):
            raise ResponseStreamProtocolError('Invalid message text', rid)
        try:
            self.size += 64 + len(value.encode())
        except UnicodeError:
            raise ResponseStreamProtocolError('Invalid message encoding', rid) from None
        if self.size > 32 * 1024 * 1024:
            raise ResponseStreamProtocolError('Message stream capacity exceeded', rid)
        return value

    def _content(self, item, rid):
        parts = _field(item, 'content')
        if _field(item, 'role') != 'assistant' or not isinstance(parts, list):
            raise ResponseStreamProtocolError('Invalid message snapshot', rid)
        values = []
        for part in parts:
            family = _field(part, 'type')
            if family not in ('output_text', 'refusal'):
                raise ResponseStreamProtocolError('Unexpected message part', rid)
            key = 'text' if family == 'output_text' else 'refusal'
            values.append((family, self._value(_field(part, key), rid)))
        return tuple(values)

    def accept(self, kind, event, rid):
        item, part = _field(event, 'item'), _field(event, 'part')
        if kind in ('response.output_item.added', 'response.output_item.done'):
            if _field(item, 'type') != 'message':
                return False
            identifier = _field(item, 'id')
            key = ('open' if kind.endswith('.added') else 'close',)
            value = self._content(item, rid)
        else:
            if kind in _TEXT_EVENTS:
                action, family = _TEXT_EVENTS[kind]
                source = event
            elif (kind in ('response.content_part.added', 'response.content_part.done')
                  and _field(part, 'type') in ('output_text', 'refusal')):
                action = 'start' if kind.endswith('.added') else 'end'
                family, source = _field(part, 'type'), part
            else:
                return False
            identifier = _field(event, 'item_id')
            position = _field(event, 'content_index')
            if not _valid_sequence(position):
                raise ResponseStreamProtocolError('Invalid content position', rid)
            key = (action, position, family)
            field = 'delta' if action == 'delta' else 'text' if family == 'output_text' else 'refusal'
            value = self._value(_field(source, field), rid)
        index = _field(event, 'output_index')
        if not _valid_sequence(index) or index >= 512 or not _short_text(identifier, 1024):
            raise ResponseStreamProtocolError('Invalid message position or ID', rid)
        self._value(identifier, rid)  # Also bound snapshots with empty content.
        owner, events = self.rows.setdefault(index, (identifier, []))
        if owner != identifier:
            raise ResponseStreamProtocolError('Message ID changed in stream', rid)
        if key[0] == 'delta':
            if not events or events[-1][0] != key:
                events.append((key, []))
            events[-1][1].append(value)
        else:
            events.append((key, value))
        return True

    def verify(self, resource, rid, *, stored):
        if _field(resource, 'status') != 'completed':
            return
        output = _field(resource, 'output')
        if not isinstance(output, list):
            raise ResponseStreamProtocolError('Missing message output', rid)
        seen, matched = set(), set()
        for index, item in enumerate(output):
            if _field(item, 'type') != 'message':
                continue
            identifier = _field(item, 'id')
            if not _short_text(identifier, 1024) or identifier in seen:
                raise ResponseStreamProtocolError('Invalid or repeated message ID', rid)
            seen.add(identifier)
            if index not in self.rows and (self.suffix or stored):
                continue
            if index not in self.rows or self.rows[index][0] != identifier:
                raise ResponseStreamProtocolError('Missing or different message', rid)
            matched.add(index)
            events = self.rows[index][1]
            parts = self._content(item, rid)
            expected = [(('open',), ())]
            for n, (family, value) in enumerate(parts):
                expected.append((('start', n, family), ''))
                if value:
                    expected.append((('delta', n, family), value))
                expected.extend(((('done', n, family), value), (('end', n, family), value)))
            expected.append((('close',), parts))
            offset = next((i for i, (key, _) in enumerate(expected) if key == events[0][0]), -1)
            end = offset + len(events)
            if (offset < 0 or (offset and not self.suffix) or end > len(expected)
                    or (not stored and end != len(expected))):
                raise ResponseStreamProtocolError('Missing or extra message event', rid)
            for i, (key, value) in enumerate(events):
                wanted, text = expected[offset + i]
                if key != wanted:
                    raise ResponseStreamProtocolError('Unexpected message event or position', rid)
                if key[0] == 'delta':
                    if _matches_segment(''.join(value), text, begins=i != 0, ends=i + 1 < len(events)):
                        continue
                elif value == text:
                    continue
                raise ResponseStreamProtocolError('Stream differs from message text', rid)
        if matched != self.rows.keys():
            raise ResponseStreamProtocolError('Message missing from terminal', rid)


_CALL_TYPES = ('function_call', 'custom_tool_call')
_ARG_EVENTS = {
    'response.' + tag + '.' + action: (kind, action)
    for kind, tag in zip(_CALL_TYPES, ('function_call_arguments', 'custom_tool_call_input'))
    for action in ('delta', 'done')
}


def _call_item(item, response_id):
    kind = _field(item, 'type')
    identifier, call_id, name = (_field(item, k) for k in ('id', 'call_id', 'name'))
    namespace, caller = _field(item, 'namespace'), _field(item, 'caller')
    owner = _field(caller, 'type') if caller is not None else 'direct'
    parent = _field(caller, 'caller_id')
    asynchronous = _field(item, 'async')
    if asynchronous is None:
        asynchronous = _field(item, 'async_')  # Python SDK alias
    data = _field(item, 'arguments' if kind == 'function_call' else 'input')
    if (not all(isinstance(v, str) and v for v in (identifier, call_id, name))
            or not isinstance(data, str)
            or (namespace is not None and (not isinstance(namespace, str) or not namespace))
            or (asynchronous is not None and type(asynchronous) is not bool)
            or owner not in ('direct', 'program')
            or (owner == 'program' and (not isinstance(parent, str) or not parent))
            or (owner == 'direct' and parent is not None)):
        raise ResponseStreamProtocolError('Invalid tool call identity or payload', response_id)
    identity = (kind, identifier, call_id, name, namespace, bool(asynchronous), owner, parent)
    return identity, data, _field(item, 'status')


def _calls_for(request, suffix=False):
    """Freeze identities and direct-call limits before consuming the first event."""
    tools, choice = request.get('tools'), request.get('tool_choice')
    single = request.get('parallel_tool_calls') is False
    prewarm = _field(request.get('prompt_cache_options'), 'prewarm') is True
    if tools is None and choice is None and not single and not prewarm:
        return None
    # A request alone cannot enumerate tools activated by a stored turn,
    # an item reference or discovery. Explicit direct selectors still apply.
    closed = isinstance(tools, (list, tuple)) and all(request.get(k) is None for k in (
        'previous_response_id', 'conversation', 'prompt', 'agent', 'session'))
    inputs = request.get('input')
    if isinstance(inputs, (list, tuple)):
        for item in inputs:
            kind = _field(item, 'type')
            if kind in ('item_reference', 'additional_tools', 'tool_search_output', 'tool_search_call',
                        'program', 'compaction') or (kind is None and not _field(item, 'role')):
                closed = False
    elif inputs is not None and not isinstance(inputs, str):
        closed = False
    entries = []
    program = False
    direct_only = True
    for group in tools if isinstance(tools, (list, tuple)) else ():
        kind = _field(group, 'type')
        program |= kind == 'programmatic_tool_calling' and _field(group, 'enabled') is not False
        if kind == 'tool_search' or _field(group, 'defer_loading'):
            closed = False
        space = _field(group, 'name') if kind == 'namespace' else None
        children = _field(group, 'tools') if kind == 'namespace' else [group]
        if not isinstance(children, (list, tuple)):
            closed = False
            continue
        for tool in children:
            family, name = _field(tool, 'type'), _field(tool, 'name')
            if _field(tool, 'defer_loading'):
                closed = False
            if (family not in ('function', 'custom') or not isinstance(name, str) or not name
                    or (space is not None and not isinstance(space, str))):
                direct_only = False
                continue
            callers = _field(tool, 'allowed_callers')
            if callers is None:
                callers = ('direct',)
            if not isinstance(callers, (tuple, list)):
                callers = ()
            entries.append((family, name, space, 'direct' in callers, 'programmatic' in callers,
                            _field(tool, 'async') is True or _field(tool, 'async_') is True))
    selectors = None
    named = _field(choice, 'type') in ('function', 'custom')
    # A hosted action or program can satisfy required without a direct call.
    required = named or (choice == 'required' and closed and direct_only)
    if choice == 'none':
        selectors = ()
    elif named:
        selectors = [choice]
    elif _field(choice, 'type') == 'allowed_tools':
        allowed = _field(choice, 'tools')
        selectors = allowed if isinstance(allowed, (tuple, list)) else ()
        required = _field(choice, 'mode') == 'required' and all(
            _field(t, 'type') in ('function', 'custom') for t in selectors)
    if selectors is not None:
        selectors = [(_field(t, 'type'), _field(t, 'name')) for t in selectors]
        program &= any(t == 'programmatic_tool_calling' for t, _ in selectors)

    def resolve(family, target):
        # Native ToolSelection prefers global, then qualified, then unique bare names.
        members = [(n, ns) for t, n, ns, *_ in entries if t == family]
        for matches in ([(n, ns) for n, ns in members if ns is None and n == target],
                        [(n, ns) for n, ns in members if ns and ns + '.' + n == target],
                        [(n, ns) for n, ns in members if n == target]):
            if matches:
                return (family, *matches[0]) if len(matches) == 1 else None
        return None

    selected = None
    if closed and selectors is not None:
        selected = {resolve(family, name) for family, name in selectors
                    if family in ('function', 'custom')}

    def permits(identity, parents):
        kind, _, _, name, space, asynchronous, owner, parent = identity
        family = 'function' if kind == 'function_call' else 'custom'
        if closed:
            matches = [row for row in entries if row[:3] == (family, name, space)]
            if len(matches) != 1:
                return False
            _, _, _, direct, child, declared_async = matches[0]
            if asynchronous != declared_async:
                return False
            if owner == 'program':
                return program and child and parent in parents
            return direct and (selected is None or (family, name, space) in selected)
        return owner == 'program' or selectors is None or any(
            family == t and (target == name or (space and target == space + '.' + name))
            for t, target in selectors)
    return _Calls(permits, suffix, single=single or named, required=required, prewarm=prewarm)


def _refused(output):
    """A native refusal may replace a forced call, even after reasoning."""
    visible = [item for item in output if _field(item, 'type') != 'reasoning']
    if len(visible) != 1:
        return False
    item = visible[0]
    parts = _field(item, 'content')
    return (_field(item, 'type') == 'message' and _field(item, 'role') == 'assistant'
            and _field(item, 'status') in (None, 'completed')
            and isinstance(parts, list) and len(parts) == 1 and _field(parts[0], 'type') == 'refusal'
            and isinstance(_field(parts[0], 'refusal'), str) and bool(_field(parts[0], 'refusal').strip()))


class _Calls:
    """Bind the item, argument events and completed call by output position."""

    def __init__(self, permits, suffix, *, single, required, prewarm):
        self.permits = permits
        self.suffix = suffix
        self.single = single
        self.required = required
        self.prewarm = prewarm
        self.rows = {}
        self.size = 0

    def accept(self, kind, event, response_id):
        item = _field(event, 'item')
        argument = _ARG_EVENTS.get(kind)
        if not argument and (kind not in ('response.output_item.added', 'response.output_item.done')
                             or _field(item, 'type') not in _CALL_TYPES):
            return False
        index = _field(event, 'output_index')
        if not _valid_sequence(index) or index >= 512:
            raise ResponseStreamProtocolError('Invalid tool output index', response_id)
        row = self.rows.setdefault(index, {'parts': []})
        if 'done' in row:
            raise ResponseStreamProtocolError('Event after tool completion', response_id)
        if argument:
            tool, action = argument
            identity = (tool, _field(event, 'item_id'))
            if ('end' in row or row.setdefault('argument', identity) != identity
                    or not isinstance(identity[1], str) or not identity[1]):
                raise ResponseStreamProtocolError('Conflicting tool argument event', response_id)
            field = 'arguments' if tool == 'function_call' else 'input'
            data = _field(event, 'delta' if action == 'delta' else field)
            if not isinstance(data, str):
                raise ResponseStreamProtocolError('Invalid tool argument data', response_id)
            if action == 'done':
                row['end'] = data
                row['name'] = _field(event, 'name')  # Absent on older streams.
            else:
                row['parts'].append(data)
        else:
            identity, data, status = _call_item(item, response_id)
            if kind.endswith('.added'):
                if len(row) != 1:
                    raise ResponseStreamProtocolError('Duplicate or late tool start', response_id)
                row['start'] = identity
                # Program children publish complete input in the added item.
                row['parts'].append(data)
            else:
                row['done'] = (identity, data, status)
        try:
            self.size += len(data.encode()) + 1
        except UnicodeError:
            raise ResponseStreamProtocolError('Invalid tool text', response_id) from None
        if self.size > 32 * 1024 * 1024:
            raise ResponseStreamProtocolError('Tool stream capacity exceeded', response_id)
        return True

    def verify(self, resource, response_id, *, stored):
        if _field(resource, 'status') != 'completed':
            return  # Incomplete or failed calls are diagnostic, not executable.
        output = _field(resource, 'output')
        if not isinstance(output, list):
            raise ResponseStreamProtocolError('Missing response output', response_id)
        if self.prewarm and output:
            raise ResponseStreamProtocolError('Unexpected prewarm output', response_id)
        ids, call_ids, matched, parents = set(), set(), set(), set()
        direct = 0
        for index, item in enumerate(output):
            if _field(item, 'type') in ('program', 'program_output'):
                parent = _field(item, 'call_id')
                if isinstance(parent, str):
                    if _field(item, 'type') == 'program':
                        parents.add(parent)
                    else:
                        parents.discard(parent)
            if _field(item, 'type') not in _CALL_TYPES:
                continue
            identity, data, status = _call_item(item, response_id)
            _, identifier, call_id, name, _, _, owner, _ = identity
            if not self.permits(identity, parents):
                raise ResponseStreamProtocolError('Tool call conflicts with the request', response_id)
            # Count the full terminal, including items before a saved cursor.
            if owner == 'direct':
                direct += 1
                if self.single and direct > 1:
                    raise ResponseStreamProtocolError('Multiple direct tool calls forbidden', response_id)
            if identifier in ids or call_id in call_ids or status not in (None, 'completed'):
                raise ResponseStreamProtocolError('Duplicate or unfinished tool call', response_id)
            ids.add(identifier)
            call_ids.add(call_id)
            row = self.rows.get(index)
            if row is None and (stored or self.suffix):
                continue
            if (row is None or ('start' not in row and not self.suffix)
                    or ('done' not in row and not stored)
                    or ('end' not in row and ('done' in row or not stored)
                        and ('start' in row or 'argument' in row))):
                raise ResponseStreamProtocolError('Missing tool event', response_id)
            matched.add(index)
            if (row.get('start', identity) != identity
                    or ('done' in row and (row['done'][:2] != (identity, data)
                                           or row['done'][2] not in (None, 'completed')))
                    or row.get('argument', identity[:2]) != identity[:2]
                    or row.get('name') not in (None, name) or row.get('end', data) != data):
                raise ResponseStreamProtocolError('Tool call differs from terminal', response_id)
            if not _matches_segment(''.join(row['parts']), data, begins='start' in row,
                                    ends='end' in row):
                raise ResponseStreamProtocolError('Tool fragments differ from terminal', response_id)
        if matched != self.rows.keys():
            raise ResponseStreamProtocolError('Tool missing from terminal', response_id)
        if self.required and not self.prewarm and not direct and not _refused(output):
            raise ResponseStreamProtocolError('Required direct tool call missing', response_id)


def _verify_terminal(resource, response_id, policy, saw_output=False, speech=None, calls=None,
                     messages=None, *, stored):
    if not isinstance(response_id, str) or not response_id or _field(resource, 'id') != response_id:
        raise ResponseStreamProtocolError('Invalid terminal response identity', response_id)
    # Preserve projected stream notifications with no object tag or dispatchable tools.
    if _field(resource, 'object') != 'response':
        output = _field(resource, 'output')
        if (stored or calls is not None or _has_field(resource, 'object')
                or (isinstance(output, list) and any(_field(t, 'type') in _CALL_TYPES for t in output))):
            raise ResponseStreamProtocolError('Invalid terminal response object', response_id)
    status = _field(resource, 'status')
    if not isinstance(status, str) or status not in _STORED_TERMINALS:
        raise ResponseStreamProtocolError('Response has no terminal status', response_id)
    if status == 'completed' and any(_field(resource, k) is not None
                                     for k in ('error', 'incomplete_details')):
        raise ResponseStreamProtocolError('Completed response contains failure details', response_id)
    _review(resource, policy, response_id, saw_output)
    if messages is not None:
        messages.verify(resource, response_id, stored=stored)
    if calls is not None:
        calls.verify(resource, response_id, stored=stored)
    return _audio(resource, response_id, speech, stored=stored)


def read_response_resource(resource, *, request=None, response_id=None):
    """Check a terminal JSON or retrieved SDK resource and preserve its type."""
    if response_id is None:
        response_id = _field(resource, 'id')
    request = _posted(request, response_id)
    speech = _Speech() if request.get('q4t_audio') is not None else None
    return _verify_terminal(resource, response_id, _review_policy(request, response_id),
                            speech=speech, calls=_calls_for(request), stored=True)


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
        request = _posted(request, self.response_id)
        self.policy = _review_policy(request, self.response_id)
        self.checkpoint = cursor
        suffix = cursor is not None and cursor.sequence_number is not None
        self.messages = _Messages(suffix) if request.get('stream') is True else None
        self.speech = _Speech(suffix) if request.get('q4t_audio') is not None else None
        self.calls = _calls_for(request, suffix)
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
        pending = self.calls is not None and self.calls.accept(kind, event, self.response_id)
        if self.messages is not None:
            pending |= self.messages.accept(kind, event, self.response_id)
        if self.speech is not None:
            pending |= kind.startswith('response.audio.') or kind in (
                'response.output_text.done', 'response.refusal.done')
            self.speech.accept(kind, event, self.response_id)
        if pending and self.cursor is not None and self.cursor is self.checkpoint:
            # Hold the public position before any unverified output.
            self.cursor = ResponseStreamCursor(self.cursor.response_id,
                self.cursor.sequence_number, saw_output=self.cursor.saw_output)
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

    def verify(self, resource, *, stored):
        return _verify_terminal(resource, self.response_id, self.policy, self.saw_output,
                                self.speech, self.calls, self.messages, stored=stored)

    def finish(self):
        if self.response is None:
            if self.can_retrieve and isinstance(self.response_id, str) and self.response_id:
                return None
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        # A rejected receipt must leave the terminal eligible for replay.
        self.verify(self.response, stored=False)
        if self.cursor is not None:
            self.cursor._record(self.response_id, self.terminal_sequence, commit=True)
            if self.cursor is not self.checkpoint:
                self.checkpoint._bind(self.cursor.response_id)
                self.checkpoint._sequence_number = self.cursor.sequence_number
                self.checkpoint._saw_output = self.cursor.saw_output
        return self.response


def read_response_terminal(events, *, response_id=None, cursor=None, retrieve_stored=None, request=None):
    """Pass the original request with stream=True to also check visible message text."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request)
    for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return terminal.verify(retrieve_stored(terminal.response_id), stored=True)
    return resource


async def read_response_terminal_async(events, *, response_id=None, cursor=None, retrieve_stored=None, request=None):
    """As read_response_terminal, awaiting the optional lookup once on clean exhaustion."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request)
    async for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return terminal.verify(await retrieve_stored(terminal.response_id), stored=True)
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
