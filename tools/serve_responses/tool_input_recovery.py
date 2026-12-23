"""Read a Responses follow-up by ID, saved stream position or original key."""
from copy import deepcopy
from decimal import Decimal
import json

from . import stream_client as responses
from . import write_client as pages


_LOOKUP = object()
_PROMPT_RECORDS = {'prompt_version', 'promptVersion', 'parent_prompt_version', 'parentPromptVersion',
                   'followup_prompt_items', 'followupPromptItems',
                   'followup_prompt_version', 'followupPromptVersion'}


def _owner(item):
    value = responses._field(item, 'conversation')
    return value if isinstance(value, str) else responses._field(value, 'id')


def _numbers(value):
    # Input pages preserve Decimal. Compare the JSON spelling of ordinary
    # floats, without rounding a page value to a binary float or equating bool and int.
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_numbers(v) for v in value]
    if type(value) in (int, float):
        return Decimal(str(value))
    return value


def _same(actual, expected):
    return responses._write_value_matches(_numbers(actual), _numbers(expected))


def _input_row(source, saved):
    # CanonicalItem then ProjectStoredItem(kInputList). The conversation
    # projection is shared except for custom calls and their results.
    kind = source.get('type', 'message')
    row = dict(source, type=kind, id=saved['id'])
    if kind in ('message', 'function_call', 'function_call_output', 'custom_tool_call',
                'custom_tool_call_output', 'computer_call_output', 'tool_search_call',
                'tool_search_output', 'shell_call', 'shell_call_output') and row.get('status') is None:
        row['status'] = 'completed'
    if kind == 'function_call_output':
        for selector in ('name', 'namespace'):
            if row.get(selector) is None:
                row.pop(selector, None)
    elif kind in ('tool_search_call', 'tool_search_output'):
        if row.get('execution') is None:
            row['execution'] = 'client'
        row.setdefault('call_id', None)
    elif kind == 'shell_call' and isinstance(row.get('action'), dict):
        row.setdefault('environment', None)
        row['action'] = dict(row['action'])
        row['action'].setdefault('max_output_length', None)
        row['action'].setdefault('timeout_ms', None)
    elif kind == 'shell_call_output':
        row.setdefault('max_output_length', None)
    elif kind == 'computer_call_output' and row.get('acknowledged_safety_checks') is None:
        row.pop('acknowledged_safety_checks', None)
    elif kind == 'mcp_approval_response':
        row.setdefault('request_id', row.get('approval_request_id'))
    elif kind == 'local_shell_call_output':
        row.setdefault('call_id', row['id'])
    if kind not in ('custom_tool_call', 'custom_tool_call_output') and not responses._write_projection(row, ()):
        return None
    return row


def _reader(client):
    # Keep a private SDK view throughout the read, including page boundaries.
    if (not isinstance(client.api_key, str) or not client.api_key or
            any(getattr(client, attr, None) is not None for attr in
                ('_api_key_provider', '_workload_identity_auth', '_provider'))):
        raise ValueError('Expected a static SDK client for this operation')
    def pin(parent, copy):
        if (copy is client or copy is parent or any(getattr(copy, k, None) != getattr(parent, k, None)
                                                   for k in ('api_key', 'base_url', 'project', 'organization'))):
            raise ValueError('Expected a private SDK copy for the same operation')
        pages._pin_operation_defaults(parent, copy)
        if pages._transport_headers(copy) != copy._q4t_operation_headers:
            raise ValueError('Shared HTTP headers changed during tool follow-up')
        return copy

    scoped = pin(client, client.with_options(max_retries=0))
    # The initial response reader and page reader each derive disposable
    # request clients. Neither should pick up new environment defaults.
    derive = getattr(scoped, 'with_options', None)
    if derive is not None:
        scoped.with_options = lambda **options: pin(scoped, derive(**options))
    return scoped


def _registered_tools(tools, invalid, *, nested=False, allow_search=False, local=False):
    """Only independently retained declarations, never a response echo."""
    if not nested:
        actions = responses._registered_public_tools(tools, invalid.response_id, top=allow_search, local=local)
    elif not isinstance(tools, list) or len(tools) > 128:
        raise invalid
    for tool in tools:
        if (not nested and isinstance(tool, dict) and tool.get('type') in
                ('mcp', 'file_search', *actions, *responses._WEB_SEARCH_TYPES)):
            continue
        if allow_search and isinstance(tool, dict) and tool.get('type') == 'tool_search':
            if (tool.keys() - {'type', 'execution', 'description', 'parameters'}
                    or tool.get('execution', 'server') not in ('server', 'client')
                    or (tool.get('description') is not None and not isinstance(tool['description'], str))
                    or (tool.get('parameters') is not None and not isinstance(tool['parameters'], dict))):
                raise invalid
            allow_search = False
            continue
        if (not isinstance(tool, dict) or not responses._short_text(tool.get('name'), 256)
                or any(key in tool for key in ('authorization', 'headers'))):
            raise invalid
        if not nested and tool.get('type') == 'namespace':
            _registered_tools(tool.get('tools'), invalid, nested=True)
        elif tool.get('type') not in ('function', 'custom'):
            raise invalid


def _prompt_prefix(request, version, invalid, history, multi_agent, *, materialize=False):
    """Project a retained template in input order, without dispatching tools."""
    ref = request.get('prompt')
    if _PROMPT_RECORDS & request.keys():
        raise invalid
    if ref is None and version is None:
        if materialize and history['referenced_items']:
            raise invalid
        return [], {}
    if (not isinstance(ref, dict) or not isinstance(version, dict) or
            version.get('object') != 'prompt.version' or ref.get('id') != version.get('id')
            or ref.get('version') not in (None, version.get('version'))):
        raise invalid
    definition = version.get('definition')
    if (not isinstance(definition, dict) or definition.get('api', 'responses') != 'responses'
            or not isinstance(definition.get('request'), dict)):
        raise invalid
    responses._prompt_scores(request, version, invalid.response_id)
    settings = definition['request'].copy()
    responses._registered_public_catalog(definition, invalid.response_id)
    # Only fields allowed in a Responses template can become parent defaults.
    if settings.keys() - {'model', 'instructions', 'input', 'reasoning', 'text', 'tools',
                          'tool_choice', 'parallel_tool_calls', 'temperature', 'top_p', 'top_logprobs',
                          'max_output_tokens', 'max_tool_calls', 'truncation', 'include',
                          'context_management', 'prompt_cache_key', 'prompt_cache_retention',
                          'prompt_cache_options', 'moderation', 'access_programs'}:
        raise invalid
    variables = ref.get('variables')
    variables = {} if variables is None else variables
    types = definition.get('variables')
    if (not isinstance(types, dict) or not isinstance(variables, dict) or
            len(types) > 64 or types.keys() != variables.keys()):
        raise invalid
    used = set()
    remaining = 192 << 20

    def expand(text):
        if not isinstance(text, str):
            raise invalid
        parts = []

        def append(value):
            nonlocal remaining
            item = dict(type='input_text', text=value) if isinstance(value, str) else value
            try:
                remaining -= len(json.dumps(item, ensure_ascii=False, separators=(',', ':')).encode())
            except (TypeError, ValueError, RecursionError, OverflowError):
                raise invalid from None
            if remaining < 0 or len(parts) >= 1024:
                raise invalid
            parts.append(item)

        start = 0
        while start < len(text):
            opening = text.find('{{', start)
            if opening < 0:
                append(text[start:])
                break
            if opening > start:
                append(text[start:opening])
            closing = text.find('}}', opening + 2)
            name = text[opening+2:closing].strip(' ')
            if closing < 0 or name not in types:
                raise invalid
            used.add(name)
            value, kind = variables[name], types[name]
            if not (kind == 'string' and isinstance(value, str) or
                    kind in ('input_text', 'input_image', 'input_file')
                    and isinstance(value, dict) and value.get('type') == kind):
                raise invalid
            append(value)
            start = closing + 2
        if not parts:
            append('')
        return parts

    instructions = settings.get('instructions')
    if instructions is not None:
        rendered = expand(instructions)
        for part in rendered:
            if (part['type'] != 'input_text' or 'prompt_cache_breakpoint' in part
                    or not isinstance(part.get('text'), str)):
                raise invalid
        settings['instructions'] = ''.join(part['text'] for part in rendered)
    items = settings.get('input')
    if items is None:
        items = []
    if isinstance(items, str):
        items = [dict(role='user', content=items)]
    if not isinstance(items, list) or len(items) > 512:
        raise invalid
    result = []
    for row in items:
        if isinstance(row, dict) and responses._item_reference(row):
            # References are resolved after rendering. Stored text is literal.
            result.append(row)
            continue
        if isinstance(row, dict) and row.get('type') in responses._REGISTERED_LITERALS:
            # Non-message items stay literal. The shared reader validates the original and its ID.
            result.append(row)
            continue
        if isinstance(row, dict) and row.get('type') == 'additional_tools':
            if (row.get('role') != 'developer' or row.keys() - {'type', 'id', 'role', 'tools'}):
                raise invalid
            result.append(row)
            continue
        if (not isinstance(row, dict) or row.get('type', 'message') != 'message'
                or row.get('role') not in ('system', 'developer', 'user', 'assistant')):
            raise invalid
        content = row.get('content')
        if isinstance(content, str):
            content = [dict(type='input_text', text=content)]
        if not isinstance(content, list):
            raise invalid
        parts = []
        for part in content:
            if not isinstance(part, dict):
                raise invalid
            if part.get('type') == 'input_text':
                if part.keys() - {'type', 'text', 'prompt_cache_breakpoint'}:
                    raise invalid
                expanded = expand(part.get('text'))
                if 'prompt_cache_breakpoint' in part:
                    boundary = part['prompt_cache_breakpoint']
                    last = expanded[-1]
                    if ('prompt_cache_breakpoint' in last and
                            not _same(last['prompt_cache_breakpoint'], boundary)):
                        raise invalid
                    expanded[-1] = dict(last, prompt_cache_breakpoint=boundary)
                parts.extend(expanded)
            else:
                parts.append(part)
            if len(parts) > 1024:
                raise invalid
        result.append(dict(row, content=parts))
    if used != types.keys():
        raise invalid
    # Apply identical follow-up restrictions after resolving references.
    prefix = responses._registered_calls(result, request, history, invalid.response_id, materialize=materialize,
                                         multi_agent=multi_agent, defaults=settings,
                                         check_tools=lambda tools, local: _registered_tools(tools, invalid, local=local))
    return prefix, settings


class _Followup:
    """No partial progress escapes an interrupted read."""

    def __init__(self, parent, results, submitted, *, request, response_id, followup_id,
                 before, submission_targets, tool_history=None, mcp_decisions=None,
                 confirmed_appends=None, parent_prompt_version=None, followup_prompt_version=None,
                 followup_prompt_items=None, parent_mcp_approval_requests=None,
                 beta=False, multi_agent=False, limit=100, max_pages=41):
        self.rid = None if followup_id is _LOOKUP else followup_id
        self.error = responses.ResponseStreamProtocolError('Unverified response tool input', self.rid)
        self.fixed = isinstance(before, dict) and 'previous_response_id' in before
        selector = 'previous_response_id' if self.fixed else 'conversation'
        if (not isinstance(parent, dict) or not isinstance(request, dict) or not isinstance(submitted, dict)
                or not isinstance(before, dict) or set(before) != {selector, 'items'}
                or not isinstance(before['items'], list) or not before['items']
                or not isinstance(submission_targets, dict) or submission_targets.keys() - {'call_ids', 'stored_items'}
                or not isinstance(submitted.get('input'), list) or not submitted['input']
                or followup_id is not _LOOKUP and not self._valid_id(followup_id)
                or response_id == followup_id or parent.get('id') != response_id
                or type(beta) is not bool or type(multi_agent) is not bool
                or type(limit) is not int or not 1 <= limit <= 100
                or type(max_pages) is not int or not 1 <= max_pages <= 4096):
            raise self.error
        # Typed variables in expanded messages must never refer back to the
        # caller's mutable request after a transport callback or await.
        self.body = responses._stored_request(submitted, self.rid)
        self.prompt_version = deepcopy(followup_prompt_version)
        if followup_prompt_items is not None and (
                not isinstance(followup_prompt_items, list) or len(followup_prompt_items) > 512):
            raise self.error
        self.prompt_items = deepcopy(followup_prompt_items or [])
        self.template, followup_defaults = _prompt_prefix(
            self.body, self.prompt_version, self.error,
            dict(inherited=before, referenced_items=self.prompt_items), multi_agent, materialize=True)
        if 'tools' in followup_defaults and 'tools' not in self.body:
            _registered_tools(followup_defaults['tools'], self.error, allow_search=True)
        self.registration = dict(defaults=followup_defaults, template=self.template)
        self.count = len(before['items']) + len(self.template) + len(self.body['input'])
        if self.count > min(4096, limit * max_pages):
            raise self.error
        self.pages = (self.count + limit - 1) // limit
        self.owner = before[selector]
        if (not responses._application_id(self.owner) or 'extra_body' in request or
                request.get('previous_response_id') == followup_id):
            raise self.error
        if self.fixed:
            if (self.owner != response_id or self.body.get(selector) != response_id
                    or self.body.get('conversation') is not None
                    or request.get('store') is False or parent.get('store') is False):
                raise self.error
        elif (any(_owner(source) != self.owner for source in (parent, request, self.body))
              or self.body.get('previous_response_id') is not None
              or responses._result_owner(self.body.get('conversation'), self.rid) != self.owner):
            raise self.error
        self.before = deepcopy(before)
        self.proof = deepcopy(submission_targets)
        self.parent, self.results = deepcopy(parent), deepcopy(results)
        original = deepcopy(request)
        version = deepcopy(parent_prompt_version)
        parent_proposals = deepcopy(parent_mcp_approval_requests)
        prefix, defaults = _prompt_prefix(original, version, self.error, tool_history, multi_agent)
        if version is not None:
            rows = original.get('input')
            if isinstance(rows, str):
                rows = [dict(role='user', content=rows)]
            if rows is not None and not isinstance(rows, list):
                raise self.error
            # The original reader resolves declarations from the version.
            # Only the later, unregistered comparison copy needs the prefix.
            responses.read_response_resource(self.parent, request=original, response_id=response_id,
                                             tool_history=tool_history, prompt_version=version,
                                             mcp_approval_requests=parent_proposals)
            if responses._field(self.parent.get('prompt'), 'version') != version['version']:
                raise self.error
            # An explicit tools list replaces the entire default, even [].
            # Additional declarations are activated by the catalog in order.
            if 'tools' in defaults and 'tools' not in original:
                _registered_tools(defaults['tools'], self.error, allow_search=True)
            # Only the private comparison pair has its prompt expanded. No
            # new tool permission may come from a response or a template.
            original = {**defaults, **original}
            original['input'] = prefix + (rows or [])
            del original['prompt'], self.parent['prompt']
        self.options = dict(request=original, response_id=response_id, tool_history=deepcopy(tool_history),
                            mcp_approval_requests=parent_proposals)
        self.decisions = deepcopy(mcp_decisions)
        self.proposals, self.approvals = None, {}
        self.selectors = dict(beta=beta, multi_agent=multi_agent)
        self.limit = limit
        self.ids, self.outputs = [], []
        self._check_prefix(confirmed_appends)

    def _confirmed(self, batches):
        # Earlier writes are complete receipts for this same conversation.
        # Never use the response input list alone to invent an earlier ACK.
        confirmed, entries = [], []
        if batches is None:
            return confirmed, entries
        if self.fixed or not isinstance(batches, list) or not 1 <= len(batches) <= len(self.before['items']):
            raise self.error
        for batch in batches:
            if (not isinstance(batch, dict)
                    or set(batch) != {'conversation', 'results', 'submitted', 'targets', 'receipt'}
                    or batch['conversation'] != self.owner):
                raise self.error
            page, targets = batch['receipt'], batch['targets']
            if (not isinstance(page, dict) or set(page) != {'object', 'data', 'first_id', 'last_id', 'has_more'}
                    or page['object'] != 'list' or page['has_more'] is not False
                    or not isinstance(targets, dict) or targets.keys() - {'call_ids', 'stored_items'}):
                raise self.error
            rows = page['data']
            if (not isinstance(rows, list) or not 1 <= len(rows) <= 20
                    or len(entries) + len(rows) > len(self.before['items'])
                    or not all(isinstance(row, dict) and responses._application_id(row.get('id')) for row in rows)
                    or page['first_id'] != rows[0]['id'] or page['last_id'] != rows[-1]['id']):
                raise self.error
            responses.verified_response_tool_submission(
                self.parent, batch['results'], batch['submitted'], **self.options,
                conversation_id=self.owner, partial_append=True, confirmed_call_ids=confirmed,
                submission_targets=dict(targets, resolved_items=rows))
            confirmed.extend(targets['call_ids'])
            # A custom result has status only in the Responses input view.
            entries.extend(_input_row(row, row) for row in rows)
        return confirmed, entries

    def _parent_targets(self, prefix):
        # ResolveFunctionOutputIds ran on the parent's own input too.
        # Check the saved target against the calls pending *at that slot*.
        # Only the private request copy used for validation may change.
        request, history = self.options['request'], self.options['tool_history']
        rows = request.get('input')
        if not isinstance(rows, list):
            return
        implicit = [i for i, row in enumerate(rows) if isinstance(row, dict)
                    and row.get('type') == 'function_call_output' and row.get('call_id') is None]
        if not implicit:
            return
        resolved = responses._tool_inputs(request, history, self.rid)
        start = len(resolved) - len(rows)
        if start < 0 or start + len(rows) > len(prefix):
            raise self.error
        for i in implicit:
            index = start + i
            saved = prefix[index]
            caller = saved.get('caller')
            if caller is not None and caller != {'type': 'direct'} and not (
                    isinstance(caller, dict) and set(caller) == {'type', 'caller_id'}
                    and caller['type'] == 'program' and responses._short_text(caller['caller_id'], 256)):
                raise self.error
            if (saved.get('type') != 'function_call_output'
                    or not responses._short_text(saved.get('call_id'), 256)):
                raise self.error
            if rows[i].get('id') is not None:
                # A previously saved target precedes pending-call inference.
                # The raw request still consumes its original on each read.
                if responses._field(resolved[index], 'call_id') != saved['call_id']:
                    raise self.error
                continue
            responses._check_pending_targets(prefix[:index], request, history, [saved], {0}, {}, self.rid)
            rows[i] = dict(rows[i], call_id=saved['call_id'])

    def _result_positions(self):
        # Approval IDs and function call IDs have separate namespaces. Bind
        # each decision to its independently reviewed proposal and exact slot.
        pending = {}
        if self.decisions is not None:
            targets = {}
            reviewed = responses._reviewed_decisions(
                self.parent, self.decisions, self.options['request'], self.options['response_id'], None,
                self.options['mcp_approval_requests'], self.options['tool_history'], approval_targets=targets)
            self.proposals = reviewed['mcp_approval_requests']
            responses._check_approval_targets(self.body, self.proposals, targets, self.rid, **self.registration)
            pending = {r['approval_request_id']: r for r in reviewed['input']}
        positions = []
        for index, row in enumerate(self.body['input']):
            if not isinstance(row, dict):
                raise self.error
            if row.get('type') != 'mcp_approval_response':
                positions.append(index)
                continue
            key = row.get('approval_request_id')
            if not isinstance(key, str) or key not in pending or row.get('id') is not None:
                raise self.error
            expected = dict(pending.pop(key), request_id=key)
            # The input list supplies both target names even when the write
            # omitted request_id. Preserve absent, null and empty reasons.
            if not _same(_input_row(row, {'id': None}), dict(expected, id=None)):
                raise self.error
            self.approvals[index] = expected
        if pending:
            raise self.error
        return positions

    def _check_prefix(self, batches):
        # Never identify a turn by a suffix of a newly read history. Bind its
        # entire pre-write snapshot, including the calls of the known parent.
        prefix = self.before['items']
        if not all(isinstance(r, dict) and responses._application_id(r.get('id')) for r in prefix):
            raise self.error
        if len({r['id'] for r in prefix}) != len(prefix):
            raise self.error
        self._parent_targets(prefix)
        positions = self._result_positions()
        self.confirmed, earlier = self._confirmed(batches)
        if positions:
            rows = responses.response_tool_outputs(self.parent, self.results, **self.options,
                                                   confirmed_call_ids=self.confirmed)
        else:
            if 'stored_items' in self.proof:
                raise self.error
            responses._verify_followup_submission(
                self.parent, self.results, self.body, **self.options, **self.registration, mcp_decisions=self.decisions,
                confirmed_call_ids=self.confirmed)
            rows = []
        keys = self.proof.get('call_ids')
        if (not isinstance(keys, list) or len(keys) != len(rows) or len(keys) != len(positions)
                or not all(isinstance(k, str) for k in keys) or set(keys) != {r['call_id'] for r in rows}):
            raise self.error
        # Every item between the original turn and this submission must
        # belong to one of the independently verified earlier writes.
        request, history = self.options['request'], self.options['tool_history']
        inherited = history.get('inherited') if isinstance(history, dict) else None
        # This is the parent's own incoming history. It can differ from the
        # selector used later to continue that response on a new branch.
        if request.get('conversation') is not None or request.get('previous_response_id') is not None:
            if not isinstance(inherited, dict):
                raise self.error
        elif not responses._fresh_input(request) or inherited is not None:
            raise self.error
        inputs = responses._tool_inputs(request, history, self.rid)
        if isinstance(inputs, str):
            inputs = [dict(type='message', role='user', content=inputs)]
        if inputs is None and 'input' not in request:
            inputs = []
        if not isinstance(inputs, (list, tuple)):
            raise self.error
        parent_rows = [*inputs, *self.parent['output']]
        if len(parent_rows) + len(earlier) != len(prefix) or not _same(prefix[len(parent_rows):], earlier):
            raise self.error
        for index, (original, saved) in enumerate(zip(parent_rows, prefix)):
            if not isinstance(original, dict) or original.get('id') not in (None, saved['id']):
                raise self.error
            # An inherited page is already in the input-list view. Never fill
            # a missing ID or restore a dropped field from the later page.
            expected = original if inherited and index < len(inherited['items']) else _input_row(original, saved)
            if not _same(responses._mcp_page_item(saved, self.rid), responses._mcp_page_item(expected, self.rid)):
                raise self.error

        # GET validation needs concrete program children and only those
        # originals that are actually referenced. Keep the submission intact
        # for the independent inference and page checks in accept().
        self.lookup = deepcopy(self.body)
        saved = self.proof.get('stored_items', [])
        if not isinstance(saved, list) or len(saved) > len(keys) or not all(
                isinstance(item, dict) and responses._application_id(item.get('id')) for item in saved):
            raise self.error
        by_id = {r['id']: r for r in saved}
        if len(by_id) != len(saved):
            raise self.error
        references = set()
        for pos, key in zip(positions, keys):
            item = self.lookup['input'][pos]
            if responses._item_reference(item):
                if not responses._application_id(item.get('id')):
                    raise self.error
                references.add(item['id'])
            elif item.get('type') == 'function_call_output' and item.get('call_id') is None:
                if item.get('id') is not None:
                    if not responses._application_id(item['id']):
                        raise self.error
                    original = responses._original_result(item, by_id.get(item['id']), self.rid)
                    if original['call_id'] != key:
                        raise self.error
                    # Program child ownership must also be visible to the
                    # unmodified key replay and the first checkpoint reader.
                    if responses._field(item.get('caller'), 'type') == 'program':
                        references.add(item['id'])
                        continue
                item['call_id'] = key
        if any(r['id'] in references for r in self.prompt_items):
            raise self.error
        submitted = [r for r in saved if r['id'] in references]
        self.history = dict(inherited=self.before, referenced_items=self.prompt_items + submitted)

    @staticmethod
    def _valid_id(rid):
        return responses._application_id(rid) and rid.startswith('resp_') and len(rid) > 5

    def _new_id(self, rid):
        return (self._valid_id(rid) and rid != self.options['response_id']
                and rid != self.options['request'].get('previous_response_id'))

    def bind_lookup(self, rid):
        if not self._new_id(rid):
            raise self.error from None
        self.rid = rid

    def check_lookup_error(self, error):
        # A conversation write omits the application parent on the wire.
        # Even a diagnostic from a committed first event must not reuse it.
        if isinstance(error, responses.ResponsePending):
            self.bind_lookup(error.response_id)
        elif error.response_id is not None and not self._new_id(error.response_id):
            error.response_id = None

    def bindings(self):
        local = dict(tool_history=deepcopy(self.history),
                     mcp_approval_requests=deepcopy(self.proposals))
        if self.prompt_version is not None:
            local['prompt_version'] = deepcopy(self.prompt_version)
        return local

    def request(self):
        return dict(response_id=self.rid, **self.bindings(), **self.selectors)

    def resume(self, checkpoint, key, scope):
        # Only the private cursor may advance before the final input page.
        cursor = responses.ResponseStreamCursor.from_checkpoint(
            checkpoint, key=key, scope=scope, response_id=self.rid)
        return dict(cursor=cursor, **self.bindings(), **self.selectors)

    def page(self, reply):
        previous = responses._field(reply, 'previous_response_id')
        if self.fixed:
            if previous != self.owner or responses._field(reply, 'conversation') is not None:
                raise self.error
        elif previous is not None or _owner(reply) != self.owner:
            raise self.error
        if (responses._field(reply, 'id') != self.rid
                or responses._field(reply, 'status') != 'completed'):
            raise self.error
        # Generated IDs were absent from the retained template. Verify
        # disjointness again once storage supplies those IDs on its pages.
        if not self.ids:
            self.new_calls = {responses._field(item, 'id') for item in responses._field(reply, 'output') or ()
                              if responses._field(item, 'type') in responses._CALL_TYPES}
        # A prewarm may complete without running approvals. Even a valid
        # input page cannot establish that the decision was processed.
        if self.proposals and not self.ids:
            pending = {row['id'] for row in self.proposals}
            for row in responses._field(reply, 'output') or ():
                key = responses._field(row, 'approval_request_id')
                if (responses._field(row, 'type') == 'mcp_call' and key in pending
                        and responses._field(row, 'status') in ('completed', 'failed')):
                    pending.remove(key)
            if pending:
                raise self.error
        return dict(processed_ids=list(self.ids), order='asc', limit=self.limit, **self.selectors)

    def accept(self, page):
        prefix = self.before['items']
        if len(page['data']) != min(self.limit, self.count - len(self.ids)):
            raise self.error
        for row in page['data']:
            if row['id'] in self.new_calls:
                raise self.error
            index = len(self.ids)
            if index < len(prefix):
                if not _same(responses._mcp_page_item(row, self.rid), responses._mcp_page_item(prefix[index], self.rid)):
                    raise self.error
            elif index < len(prefix) + len(self.template):
                expected = self.template[index - len(prefix)]
                if (expected.get('id') not in (None, row['id']) or
                        not _same(responses._mcp_page_item(row, self.rid), _input_row(expected, row))):
                    raise self.error
            elif index - len(prefix) - len(self.template) in self.approvals:
                expected = self.approvals[index - len(prefix) - len(self.template)]
                if not _same(row, dict(expected, id=row['id'])):
                    raise self.error
            else:
                self.outputs.append(row)
            self.ids.append(row['id'])
        if page['has_more'] != (len(self.ids) < self.count):
            raise self.error
        if page['has_more']:
            return False
        responses._verify_followup_submission(
            self.parent, self.results, self.body, **self.options, **self.registration,
            mcp_decisions=self.decisions, confirmed_call_ids=self.confirmed,
            submission_targets=dict(self.proof, resolved_items=self.outputs) if self.outputs else None)
        return True


def tool_followup_bindings(parent, results, submitted, **options):
    """Local history and approvals for the original terminal reader. No I/O."""
    return _Followup(parent, results, submitted, followup_id=_LOOKUP, **options).bindings()


def read_tool_followup(client, parent, results, submitted, **options):
    """GET only. Use the same static owner and saved endpoint for every read."""
    check = _Followup(parent, results, submitted, **options)
    scoped = _reader(client)
    reply = responses.retrieve_stored_response(scoped, check.lookup, **check.request())
    return _read_pages(scoped, check, reply)


def resume_tool_followup(client, parent, results, submitted, *, checkpoint,
                         checkpoint_key, checkpoint_scope, **options):
    """Resume one SSE GET privately, then verify every input page before returning."""
    check = _Followup(parent, results, submitted, **options)
    resume = check.resume(checkpoint, checkpoint_key, checkpoint_scope)
    scoped = _reader(client)
    # The checkpoint binds the submitted input, including omitted call IDs.
    reply = responses.resume_stored_response(scoped, check.body, **resume)
    return _read_pages(scoped, check, reply)


def recover_tool_followup(client, parent, results, submitted, *, key, capabilities, **options):
    """One replay-only lookup with the unmodified submission, then input GETs."""
    check = _Followup(parent, results, submitted, followup_id=_LOOKUP, **options)
    scoped = _reader(client)
    try:
        reply = responses.recover_stored_response(
            scoped, check.body, key=key, capabilities=capabilities, **check.request())
    except (responses.ResponsePending, responses.ResponseStreamError, responses.ResponseStreamProtocolError) as error:
        check.check_lookup_error(error)
        raise
    check.bind_lookup(responses._field(reply, 'id'))
    return _read_pages(scoped, check, reply)


def _read_pages(scoped, check, reply):
    for _ in range(check.pages):
        try:
            page = pages.read_response_input_page(scoped, check.rid, **check.page(reply))
        except pages._InputPageError as error:
            raise check.error from error
        if check.accept(page):
            return reply
    raise check.error


async def read_tool_followup_async(client, parent, results, submitted, **options):
    """No polling, implicit retry, generation, execution or cursor publication."""
    check = _Followup(parent, results, submitted, **options)
    scoped = _reader(client)
    reply = await responses.retrieve_stored_response_async(scoped, check.lookup, **check.request())
    return await _read_pages_async(scoped, check, reply)


async def resume_tool_followup_async(client, parent, results, submitted, *, checkpoint,
                                     checkpoint_key, checkpoint_scope, **options):
    """Async variant of resume_tool_followup. No writes or implicit retries."""
    check = _Followup(parent, results, submitted, **options)
    resume = check.resume(checkpoint, checkpoint_key, checkpoint_scope)
    scoped = _reader(client)
    reply = await responses.resume_stored_response_async(scoped, check.body, **resume)
    return await _read_pages_async(scoped, check, reply)


async def recover_tool_followup_async(client, parent, results, submitted, *, key, capabilities, **options):
    """No ordinary create, automatic retry or return before the final input page."""
    check = _Followup(parent, results, submitted, followup_id=_LOOKUP, **options)
    scoped = _reader(client)
    try:
        reply = await responses.recover_stored_response_async(
            scoped, check.body, key=key, capabilities=capabilities, **check.request())
    except (responses.ResponsePending, responses.ResponseStreamError, responses.ResponseStreamProtocolError) as error:
        check.check_lookup_error(error)
        raise
    check.bind_lookup(responses._field(reply, 'id'))
    return await _read_pages_async(scoped, check, reply)


async def _read_pages_async(scoped, check, reply):
    for _ in range(check.pages):
        try:
            page = await pages.read_response_input_page_async(scoped, check.rid, **check.page(reply))
        except pages._InputPageError as error:
            raise check.error from error
        if check.accept(page):
            return reply
    raise check.error
