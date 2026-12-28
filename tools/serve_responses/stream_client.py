"""Read final resources from OpenAI Responses and Assistants streams."""
import base64
import hashlib
import hmac
import json
import math
import re
import socket
import struct
import unicodedata
from datetime import date, timedelta
import sys
import urllib.parse
from collections import Counter, deque, namedtuple
from collections.abc import Mapping
from contextlib import contextmanager
from copy import copy, deepcopy
from decimal import Decimal, InvalidOperation
from functools import partial
from inspect import isawaitable, iscoroutinefunction
from urllib.parse import parse_qs, urlsplit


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


def _history_json(value, encoder, *, receipt=False):
    """Stream the same sorted JSON as the cursor, including exact numbers from read pages."""
    if receipt and type(value) is float:
        value = Decimal(str(value))
    if type(value) is Decimal:
        if not value.is_finite():
            raise ValueError
        # The page reader can expose an integral JSON decimal as an int.
        # The SDK can return the same MCP field as a float.
        if receipt and value.adjusted() <= 308 and value == value.to_integral_value():
            yield str(int(value))
            return
        # Reuse the old JSON spelling only when it preserves the entire
        # value. Never expand a large exponent or round via Decimal.normalize.
        number = float(value)
        if math.isfinite(number) and Decimal(str(number)) == value:
            yield str(number)
        else:
            yield str(value)
    elif isinstance(value, Mapping):
        yield '{'
        for index, key in enumerate(sorted(value)):
            if not isinstance(key, str):
                raise ValueError
            if index:
                yield ','
            yield encoder.encode(key)
            yield ':'
            yield from _history_json(value[key], encoder, receipt=receipt)
        yield '}'
    elif isinstance(value, (list, tuple)):
        yield '['
        for index, entry in enumerate(value):
            if index:
                yield ','
            yield from _history_json(entry, encoder, receipt=receipt)
        yield ']'
    elif value is None or isinstance(value, (str, int, float)):
        yield encoder.encode(value)
    else:
        yield from _history_json(encoder.default(value), encoder, receipt=receipt)


def _json_digest(value, rid, label, default=None, *, chunks=None):
    encoder = json.JSONEncoder(default=default, sort_keys=True, allow_nan=False,
                               ensure_ascii=False, separators=(',', ':'))
    digest = hashlib.sha256()
    try:
        for chunk in (encoder.iterencode(value) if chunks is None else chunks(value, encoder)):
            digest.update(chunk.encode())
    except (TypeError, ValueError, RecursionError, OverflowError, InvalidOperation):
        raise ResponseStreamProtocolError('Invalid ' + label, rid) from None
    return digest.digest()


def _prompt_signature(value, rid, *, resolved):
    """Retain only a digest of the ID and variables plus the selected version."""
    if value is None:
        return None
    fields = _supplied_fields(value, rid, 'prompt')
    key, version, variables = (fields.get(k) for k in ('id', 'version', 'variables'))
    if (set(fields) - {'id', 'version', 'variables'}
            or not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key)
            or ((resolved or version is not None) and (
                not isinstance(version, str) or not re.fullmatch(r'[1-9][0-9]{0,8}', version)))):
        raise ResponseStreamProtocolError('Invalid response prompt identity', rid)
    if variables is not None:
        if (not isinstance(variables, Mapping) or len(variables) > 64
                or any(not _short_text(k, 64) or re.search(r'[\x00-\x20\x7f{}]', k)
                       for k in variables)
                or any(not isinstance(v, str) and _field(v, 'type') not in (
                    'input_text', 'input_image', 'input_file') for v in variables.values())):
            raise ResponseStreamProtocolError('Invalid prompt variables', rid)

    def supplied(obj):
        return dict(_supplied_fields(obj, rid, 'prompt variable'))

    # SDKs can fill absent optional fields with None. Hash only supplied
    # fields, independent of object key order. Do not keep uploaded data.
    return _json_digest([key, variables], rid, 'prompt variables', supplied), version


def _match_prompt(requested, actual, rid):
    if requested is ... or requested == actual:
        return
    if requested and actual and requested[0] == actual[0] and requested[1] is None:
        return  # The registry chooses the default once, on the first snapshot.
    raise ResponseStreamProtocolError('Response prompt differs from request or stream', rid)


def _schema_numbers(value, rid):
    # CanonicalSchemaValue compares mathematical JSON numbers. Compare the
    # decimal an SDK can actually serialize, not int(1e23)'s binary expansion.
    def visit(item):
        if type(item) is float and item.is_integer():
            return int(Decimal(str(item)))
        if isinstance(item, Mapping):
            return {k: visit(v) for k, v in item.items()}
        if isinstance(item, (tuple, list)):
            return [visit(v) for v in item]
        return item
    try:
        return visit(value)
    except RecursionError:
        raise ResponseStreamProtocolError('Invalid schema nesting', rid) from None


def _text_signature(text, rid, requested=None, *, echo=False):
    """Pin only explicitly requested settings and keep schemas out of cursors."""
    fmt = _field(text, 'format')
    verbosity = _field(text, 'verbosity')
    if requested is not None:
        if requested[0] is None:
            fmt = None
        if requested[1] is None:
            verbosity = None
    if verbosity is not None and verbosity not in ('low', 'medium', 'high'):
        raise ResponseStreamProtocolError('Invalid response verbosity', rid)
    if fmt is None:
        return None, verbosity
    fields = _supplied_fields(fmt, rid, 'response format')
    # The Python SDK aliases the wire key "schema" to avoid a method of
    # the same name. Never serialize a model's synthesized optional fields.
    if not isinstance(fmt, Mapping) and 'schema_' in fields:
        if 'schema' in fields:
            raise ResponseStreamProtocolError('Ambiguous response format', rid)
        fields['schema'] = fields.pop('schema_')
    if echo and 'schema' in fields:
        fields = dict(fields, schema=_schema_numbers(fields['schema'], rid))
    return _json_digest(dict(fields), rid, 'response format'), verbosity


def _tool_digest(value, rid, *, chunks=None):
    # SDKs can construct nested selector objects with implicit optional fields.
    return _json_digest(value, rid, 'tool settings',
                        default=lambda v: dict(_supplied_fields(v, rid, 'tool settings')), chunks=chunks)


def _pin_json(values, encoder):
    # Only local history comes from the lossless page reader. Keep the
    # original SDK encoding rules for submitted requests and proposals.
    yield '{'
    for index, key in enumerate(sorted(values)):
        if index:
            yield ','
        yield encoder.encode(key)
        yield ':'
        if key == 'history':
            yield from _history_json(values[key], encoder)
        else:
            yield from encoder.iterencode(values[key])
    yield '}'


def _tool_pin(request, rid, history, proposals, prompt_scores):
    # Bind the submitted JSON, including nulls and options absent from the
    # response (e.g. seed). _posted already merged the Python SDK wrapper.
    # Keep local evidence separate from the body. Only the digest survives.
    body = dict(request)
    body.pop('extra_body', None)
    for key in (*_GENERATION_SETTINGS, 'seed', 'top_logprobs', 'max_tool_calls', 'request_timeout_ms'):
        value = body.get(key)
        # Node serializes integral generation values such as 0.0 as 0.
        if type(value) is float and value.is_integer():
            body[key] = int(value)
    values = {'request': body} if body else {}
    if history is not None:
        values['history'] = history
    if proposals is not None:
        values['proposals'] = proposals
    if prompt_scores is not None:
        values['prompt_scores'] = prompt_scores
    return _tool_digest(values, rid, chunks=_pin_json if history is not None else None)


def _indexed_declarations(tools, rid, *, request=False):
    # Preserve the slot and public fields of each search or action,
    # including the difference between omitted and explicit null options.
    if not isinstance(tools, (list, tuple)) or len(tools) > 128:
        raise ResponseStreamProtocolError('Invalid search declaration list', rid)

    def supplied(value):
        # SDK ranking weights and numeric filter values can surface as 1.0
        # for a JSON 1. Keep booleans and numeric strings distinct.
        if value is None or type(value) in (str, bool, int):
            return value
        if type(value) is float:
            # Compare the decimal sent by the SDK, not the full expansion
            # of a binary float (int(1e23) is not 10**23).
            return int(Decimal(str(value))) if value.is_integer() else value
        if isinstance(value, Decimal):
            if value.is_finite() and value.adjusted() <= 308:
                if value == value.to_integral_value():
                    return int(value)
                number = float(value)
                if Decimal(str(number)) == value:
                    return number
            raise ResponseStreamProtocolError('Invalid search declaration number', rid)
        if isinstance(value, (list, tuple)):
            return [supplied(v) for v in value]
        fields = _supplied_fields(value, rid, 'indexed tool declaration')
        # SDK 2.8.1 can use FunctionTool for tool_search, leaving execution
        # only in model_extra. Never interpret an arbitrary schema this way.
        if not isinstance(value, Mapping) and _field(value, 'type') in _COMPUTER_TOOLS:
            fields = _output_view(value, rid)
        if not isinstance(value, Mapping) and fields.get('type') == 'tool_search':
            extra = getattr(value, 'model_extra', None)
            if isinstance(extra, Mapping) and 'execution' in extra:
                fields.setdefault('execution', extra['execution'])
        return {k: supplied(v) for k, v in fields.items()}

    try:
        slots = []
        for i, tool in enumerate(tools):
            kind = _field(tool, 'type')
            if kind not in ('tool_search', 'file_search', *_WEB_SEARCH_TYPES, *_DIRECT_SELECTIONS):
                continue
            public = supplied(tool)
            if request and kind in ('code_interpreter', 'shell'):
                _write_public_tools([public])
            slots.append((i, _tool_digest(public, rid)))
        return tuple(slots)
    except RecursionError:
        raise ResponseStreamProtocolError('Invalid search declaration', rid) from None


def _wire_double(value, upper, invalid, *, signed=False):
    if (type(value) not in (int, Decimal) or (not signed and value < 0)
            or (upper is not None and value > upper)):
        raise invalid
    number = float(value)
    # OutputJson preserves the original token or renders a double using
    # max_digits10. Permit that rendering as well as shortest form.
    if (not math.isfinite(number) or
            value not in (Decimal(str(number)), Decimal(format(number, '.17g')))):
        raise invalid


def _check_search_numbers(item, rid):
    # The SDK models numeric attributes as floats, including JSON integers.
    if not isinstance(item, dict) or item.get('type') != 'file_search_call':
        return
    results = item.get('results')
    for result in results if isinstance(results, list) else ():
        if isinstance(result, dict) and 'score' in result:
            _wire_double(result['score'], 1, ResponseStreamProtocolError('Inexact file search score', rid))
        attrs = _field(result, 'attributes')
        if isinstance(attrs, dict):
            for value in attrs.values():
                if type(value) in (int, Decimal):
                    try:
                        if Decimal(str(float(value))) == value:
                            continue
                    except (OverflowError, InvalidOperation):
                        pass
                    raise ResponseStreamProtocolError('Inexact file search attribute', rid)


def _check_wire_settings(resource, rid):
    # Called only on a Responses resource, including sparse progress
    # snapshots. The event can omit both object and output.
    invalid = ResponseStreamProtocolError('Invalid recovery response settings or usage', rid)

    def count(row, name, lower=0, upper=2**53 - 1):
        if not isinstance(row, dict) or name not in row:
            return
        value = row[name]
        if type(value) not in (int, Decimal) or not lower <= value <= upper or int(value) != value:
            raise invalid

    def real(name, upper=None):
        value = resource.get(name)
        if value is not None:
            _wire_double(value, upper, invalid)

    _resolved_image(resource, rid)
    _check_tool_usage(resource, rid)
    for key in ('background', 'store'):
        if key in resource and type(resource[key]) is not bool:
            raise invalid
    for key in _OPERATION_TEXT:
        if key in resource and not _valid_operation_text(key, resource[key]):
            raise invalid
    if resource.get('max_output_tokens') is not None:
        count(resource, 'max_output_tokens', 1, 2**31 - 1)
    if resource.get('top_logprobs') is not None:
        count(resource, 'top_logprobs', 0, 20)
    real('temperature', 2)
    real('top_p', 1)
    real('created_at')
    real('completed_at')
    usage = resource.get('usage')
    if isinstance(usage, dict):
        for key in ('input_tokens', 'output_tokens', 'total_tokens'):
            count(usage, key)
        for key in ('cached_tokens', 'cache_write_tokens'):
            count(usage.get('input_tokens_details'), key)
        count(usage.get('output_tokens_details'), 'reasoning_tokens')
    cost = resource.get('q4t_moderation_usage')
    if isinstance(cost, dict):
        for key in ('input_tokens', 'output_tokens', 'total_tokens'):
            count(cost, key)
        count(cost, 'model_steps', 0, 2)


def _wire_position(row, key, rid):
    # Leave presence and actual text/array bounds to the typed reader.
    if key not in row:
        return
    value = row[key]
    if (type(value) not in (int, Decimal) or not 0 <= value <= 2**53 - 1 or int(value) != value):
        raise ResponseStreamProtocolError('Invalid recovery position', rid)


def _wire_annotation(ref, rid):
    if not isinstance(ref, dict):
        return ()
    if ref.get('type') in ('file_citation', 'file_path'):
        keys = ('index',)
    elif ref.get('type') in ('url_citation', 'container_file_citation'):
        keys = ('start_index', 'end_index')
    else:
        return ()
    for key in keys:
        _wire_position(ref, key, rid)
    return keys


def _wire_probabilities(source, rid):
    # The SDK can coerce strings and booleans, or reduce a nonzero
    # probability to zero. Ordinary nonzero double rounding is expected.
    rows = source.get('logprobs')
    if not isinstance(rows, list) or not rows:
        return
    invalid = ResponseStreamProtocolError('Invalid recovery token probability', rid)

    def token(row):
        if not isinstance(row, dict):
            raise invalid
        score = row.get('logprob')
        if type(score) not in (int, Decimal) or score > 0:
            raise invalid
        number = float(score)
        if not math.isfinite(number) or (score != 0 and number == 0):
            raise invalid
        raw = row.get('bytes')
        if raw is not None and (not isinstance(raw, list) or any(
                type(n) not in (int, Decimal) or not 0 <= n <= 255 or int(n) != n for n in raw)):
            raise invalid

    try:
        for row in rows:
            token(row)
            top = row.get('top_logprobs')
            if isinstance(top, list):
                for candidate in top:
                    token(candidate)
    except (OverflowError, InvalidOperation):
        raise invalid from None


def _wire_part(part, rid):
    if not isinstance(part, dict) or part.get('type') != 'output_text':
        return
    _wire_probabilities(part, rid)
    if isinstance(part.get('annotations'), list):
        for ref in part['annotations']:
            _wire_annotation(ref, rid)


def _wire_event_positions(event, rid):
    kind = event.get('type')
    if not isinstance(kind, str):
        return ()
    keys = ()
    if kind == 'response.output_text.annotation.added':
        _wire_position(event, 'content_index', rid)
        _wire_position(event, 'annotation_index', rid)
        keys = _wire_annotation(event.get('annotation'), rid)
    elif kind in ('response.content_part.added', 'response.content_part.done'):
        _wire_position(event, 'content_index', rid)
        _wire_part(event.get('part'), rid)
    elif kind in ('response.reasoning_summary_part.added', 'response.reasoning_summary_part.done'):
        _wire_position(event, 'summary_index', rid)
    elif kind in _TEXT_EVENTS:
        if _TEXT_EVENTS[kind][1] == 'output_text':
            _wire_probabilities(event, rid)
        _wire_position(event, 'summary_index' if _TEXT_EVENTS[kind][1] == 'summary_text' else 'content_index', rid)
    elif kind in _HOSTED_EVENTS and _HOSTED_EVENTS[kind][0] in ('shell_call', 'shell_call_output'):
        _wire_position(event, 'command_index', rid)
    elif (kind not in ('response.output_item.added', 'response.output_item.done')
          and kind not in _ARG_EVENTS and kind not in _HOSTED_EVENTS):
        return ()
    _wire_position(event, 'output_index', rid)
    return tuple((key, int(event['annotation'][key])) for key in keys
                 if isinstance(event['annotation'].get(key), Decimal))


def _check_wire_declarations(resource, rid, item=None, *, write_receipt=False, raw=None):
    # Check decimal/exponent tokens before conversion to float. Plain JSON
    # integers pass through Python exactly. Do not constrain unrelated data
    # such as scores, probabilities or the contents of result strings.
    invalid = ResponseStreamProtocolError('Invalid declaration in recovery response', rid)

    def inspect(value):
        if isinstance(value, Decimal):
            number = float(value)
            if not math.isfinite(number) or Decimal(str(number)) != value:
                raise invalid
        elif isinstance(value, (dict, list)):
            for child in value.values() if isinstance(value, dict) else value:
                inspect(child)

    def flags(obj, *names):
        # SDK field models can coerce 1 or "true" to True. Only check
        # actual declarations, never keys inside arbitrary JSON schemas.
        if isinstance(obj, dict) and any(obj.get(k) is not None and type(obj[k]) is not bool for k in names):
            raise invalid

    def declaration_flags(tools):
        if not isinstance(tools, list):
            return
        for tool in tools:
            family = _field(tool, 'type')
            if family == 'namespace':
                declaration_flags(tool.get('tools'))
            elif family in ('function', 'custom', 'tool_search', 'mcp'):
                flags(tool, 'async', 'async_', 'defer_loading')
                if family == 'function':
                    flags(tool, 'strict')

    def declarations(tools):
        # Conversation history can contain more families than the callable
        # registry. Check every numeric leaf even on a hosted declaration.
        inspect(tools)
        declaration_flags(tools)

    def audit_part(part):
        # Match the original without letting conversion hide a rewrite.
        # Historical positions and bytes need only be lossless here.
        if not isinstance(part, dict) or part.get('type') != 'output_text':
            return
        inspect(part.get('annotations'))

        def token(row):
            if not isinstance(row, dict):
                raise invalid
            inspect(row.get('bytes'))
            _wire_double(row.get('logprob'), None, invalid, signed=True)

        rows = part.get('logprobs')
        if isinstance(rows, list):
            for row in rows:
                token(row)
                top = row.get('top_logprobs')
                if isinstance(top, list):
                    for candidate in top:
                        token(candidate)

    def entry(row, *, audit=False):
        if isinstance(row, dict):
            # A keyed append receipt may reproduce legacy scores and
            # positions. _write_receipt must still match the original.
            if row.get('type') == 'message' and isinstance(row.get('content'), list):
                for part in row['content']:
                    if audit:
                        audit_part(part)
                    else:
                        _wire_part(part, rid)
            elif row.get('type') in ('additional_tools', 'tool_search_output'):
                declarations(row.get('tools'))
            elif row.get('type') == 'mcp_list_tools':
                inspect(row.get('tools'))
            elif row.get('type') == 'mcp_call':
                inspect(row.get('error'))
            elif row.get('type') == 'tool_search_call':
                inspect(row.get('arguments'))
            elif write_receipt and row.get('type') == 'computer_call':
                # A rounded coordinate can falsely match a saved action.
                inspect(row.get('action'))
                inspect(row.get('actions'))

    try:
        if isinstance(resource, dict):
            if not write_receipt:
                _check_wire_settings(resource, rid)
                inspect(resource.get('multi_agent'))
            elif resource.get('object') == 'chat.completion':
                # Check counters and token scores before SDK conversion.
                reader = _chat_reader()
                try:
                    reader._chat_numbers(resource, raw, receipt=True)
                except reader._TokenScoreError as error:
                    raise ResponseStreamProtocolError('Invalid recovery token probability', rid) from error
                except reader.ProtocolError as error:
                    raise ResponseStreamProtocolError('Invalid recovery position', rid) from error
            declarations(resource.get('tools'))
            flags(resource, 'parallel_tool_calls')
            limit = resource.get('max_tool_calls')
            if limit is not None:
                if type(limit) not in (int, Decimal) or not 1 <= limit <= 2**31 - 1 or int(limit) != limit:
                    raise invalid
            fmt = _field(resource.get('text'), 'format')
            flags(fmt, 'strict')
            inspect(_field(fmt, 'schema'))
            for name in ('output', 'data'):
                rows = resource.get(name)
                if isinstance(rows, list):
                    for row in rows:
                        entry(row, audit=write_receipt and name == 'data' and resource.get('object') == 'list')
        entry(item)
    except (RecursionError, OverflowError, InvalidOperation):
        raise invalid from None


def _check_wire_searches(resource, rid, searches):
    # An SDK can coerce a numeric string before constructing the typed tool.
    if not isinstance(resource, dict):
        return
    if searches is not None and 'tools' in resource:
        if _indexed_declarations(resource['tools'], rid) != searches:
            raise ResponseStreamProtocolError('Response search declaration, interpreter or computer tool differs from request', rid)
    if isinstance(resource.get('output'), list):
        for item in resource['output']:
            _check_search_numbers(item, rid)


def _tool_call_limit(request, rid):
    limit = _field(request, 'max_tool_calls')
    if limit is not None and (type(limit) not in (int, float) or not 1 <= limit <= 2**31 - 1
                              or int(limit) != limit):
        raise ResponseStreamProtocolError('Invalid native tool call limit', rid)
    return limit


def _agent_configuration(value, rid):
    """Keep omission, null and an explicitly disabled configuration distinct."""
    if value is None:
        return None
    fields = _wire_fields(value, rid, 'multi-agent configuration')
    invalid = ResponseStreamProtocolError('Invalid multi-agent configuration', rid)
    if type(fields.get('enabled')) is not bool or fields.keys() - {'enabled', 'max_concurrent_subagents'}:
        raise invalid
    if 'max_concurrent_subagents' in fields:
        count = fields['max_concurrent_subagents']
        # The native scheduler caps the effective count, not the submitted value.
        try:
            if (type(count) not in (int, float) or not math.isfinite(count)
                    or count < 0 or count != int(count)):
                raise invalid
        except OverflowError:
            raise invalid from None
    return dict(fields)


def _tool_settings(request, rid, *, stored=False):
    # A partial reader may not know the original settings. Even with a
    # complete submission a registered prompt can supply omitted fields.
    defaults = stored and request.get('prompt') is None
    choice = request.get('tool_choice', 'auto' if defaults else None)
    if stored and choice is None and 'tool_choice' in request:
        raise ResponseStreamProtocolError('Invalid null tool choice', rid)
    tools = request.get('tools')
    if stored and 'tools' in request and not isinstance(tools, (list, tuple)):
        raise ResponseStreamProtocolError('Invalid original tools', rid)
    empty_catalog = stored and not tools and (tools is not None or
        (defaults and request.get('session') is None and request.get('agent') is None))
    parallel = request.get('parallel_tool_calls')
    if parallel is None and (defaults or 'parallel_tool_calls' in request):
        parallel = True
    if parallel is not None and type(parallel) is not bool:
        raise ResponseStreamProtocolError('Invalid parallel tool setting', rid)
    limit = _tool_call_limit(request, rid)
    # ResponsesExecution and the wire projector use a required singleton
    # for these explicit choices. Keep the original shape pinned on resume.
    public = choice
    if _field(choice, 'type') in ('local_shell', 'web_search', 'web_search_2025_08_26'):
        public = dict(type='allowed_tools', mode='required', tools=[choice])
    return dict(agent=_agent_configuration(request['multi_agent'], rid) if 'multi_agent' in request else ...,
                choice=_tool_digest(public, rid) if public is not None else None,
                parallel=parallel, limit=limit, stored=stored, empty_catalog=empty_catalog,
                prompt_tools={} if request.get('prompt') is not None else None,
                inherit_text='text' not in request,
                selection=_cache_selection(request, rid, complete=defaults),
                may_prewarm='prompt_cache_options' not in request,
                check_limit=defaults or 'max_tool_calls' in request)


def _tool_policy(request, rid, cursor, history, proposals, stored, prompt_scores, catalog):
    original = request
    if catalog is not None:
        request = {**catalog[0], **request}
    pin = None
    if cursor is not None:
        # Keep the submitted JSON distinct from the inherited settings.
        profile = (*prompt_scores, catalog) if catalog is not None else prompt_scores
        pin = _tool_pin(original, rid, history, proposals, profile)
        if cursor._tool_pin is not None and cursor._tool_pin != pin:
            raise ResponseStreamProtocolError('Input, generation options, reader mode or tool settings changed on resume', rid)
    settings = _tool_settings(request, rid, stored=stored)
    if cursor is not None and settings['prompt_tools'] is not None:
        settings['prompt_tools'].update(cursor._prompt_tools)
    client_tools = None
    searches = ()
    if isinstance(request.get('tools'), (list, tuple)):
        client_tools = []
        _tool_rows(request['tools'], rid, client_tools=client_tools)
        searches = _indexed_declarations(request['tools'], rid, request=True)
    return dict(settings, pin=pin, client_tools=client_tools, searches=searches)


def _check_agent_echo(resource, rid, expected, stored):
    # Native responses omit this option. SDKs may keep it only as an extra,
    # outside model_fields_set. A literal JSON key "model_extra" is unrelated.
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    if isinstance(extra, Mapping) and 'multi_agent' in extra:
        value = extra['multi_agent']
    elif _progress_has(resource, 'multi_agent'):
        value = _field(resource, 'multi_agent')
    else:
        return
    echoed = _agent_configuration(value, rid)
    if (stored or expected is not ...) and (
            expected is ... or not _write_value_matches(echoed, expected)):
        raise ResponseStreamProtocolError('Response multi-agent configuration differs from request', rid)


def _check_tool_settings(resource, rid, policy):
    choice, parallel, limit = policy['choice'], policy['parallel'], policy['limit']
    native = _progress_has(resource, 'created_at')
    _check_agent_echo(resource, rid, policy['agent'], policy['stored'])
    selection = _check_selection(resource, rid, policy, native)
    # The public catalog contains the original definitions. Later discovery
    # and additional_tools change the active catalog, not this snapshot.
    if policy['empty_catalog'] and (native or _progress_has(resource, 'tools')):
        if _field(resource, 'tools') != []:
            raise ResponseStreamProtocolError('Expected empty initial tool catalog', rid)
    # A prompt can supply the initial options, but those options cannot
    # change during this response. The echo never grants dispatch rights.
    seen = policy['prompt_tools']
    if seen is not None:
        if policy['inherit_text']:
            text = (_supplied_fields(_field(resource, 'text'), rid, 'prompt text')
                    if _progress_has(resource, 'text') else {})
            if 'format' in text:
                fmt = _field(text['format'], 'type')
                if fmt not in ('text', 'json_schema', 'json_object'):
                    raise ResponseStreamProtocolError('Invalid prompt text format', rid)
                if seen.setdefault('format', fmt) != fmt:
                    raise ResponseStreamProtocolError('Prompt tool setting changed during response', rid)
            elif native and 'format' in seen:
                raise ResponseStreamProtocolError('Missing prompt text format', rid)
        for key in ('tool_choice', 'parallel_tool_calls', 'max_tool_calls'):
            if not _progress_has(resource, key):
                if native and policy['stored']:
                    raise ResponseStreamProtocolError('Missing prompt tool setting', rid)
                continue
            value = _field(resource, key)
            if key == 'tool_choice':
                if value not in ('none', 'auto', 'required') and not isinstance(_field(value, 'type'), str):
                    raise ResponseStreamProtocolError('Invalid prompt tool choice', rid)
                # Bind resolved access along with the resolved tool choice.
                # Only the digest is retained, including across a restart.
                value = _tool_digest([value, selection] if selection else value, rid)
            elif key == 'parallel_tool_calls':
                if type(value) is not bool:
                    raise ResponseStreamProtocolError('Invalid prompt tool parallelism', rid)
            else:
                value = _tool_call_limit(resource, rid)
            if key in seen and seen[key] != value:
                raise ResponseStreamProtocolError('Prompt tool setting changed during response', rid)
            seen[key] = value
    if choice is not None and (native or _progress_has(resource, 'tool_choice')):
        if _tool_digest(_field(resource, 'tool_choice'), rid) != choice:
            raise ResponseStreamProtocolError('Response tool choice differs from request', rid)
    # Item-only readers can apply a local budget stricter than the projection.
    # Stored readers instead have the complete original submission.
    local = not native and policy.get('local_budget', False)
    if not native and not policy.get('projected_limits', policy['stored']):
        return native
    if parallel is not None and (native or _progress_has(resource, 'parallel_tool_calls')):
        actual = _field(resource, 'parallel_tool_calls')
        if actual is not parallel and not (local and parallel is False and actual is True):
            raise ResponseStreamProtocolError('Response tool limits differ from request', rid)
    if policy['check_limit'] and (native or _progress_has(resource, 'max_tool_calls')):
        actual = _field(resource, 'max_tool_calls')
        tighter = local and limit is not None and (actual is None or limit < _tool_call_limit(resource, rid))
        if (not _progress_has(resource, 'max_tool_calls') or (actual != limit and not tighter)
                or (limit is not None and actual is not None and type(actual) not in (int, float))):
            raise ResponseStreamProtocolError('Response tool limits differ from request', rid)
    return native


def _check_tool_policy(resource, rid, policy):
    native = _check_tool_settings(resource, rid, policy)
    _check_client_tool_echo(resource, rid, policy['client_tools'], policy['searches'], native)


def _check_client_tool_echo(resource, rid, client_tools, searches, native):
    # ResponsesExecution publishes the initial declarations. Discovery
    # and additional_tools alter the active set used to check calls.
    supplied = _progress_has(resource, 'tools')
    if client_tools is not None and (supplied or (native and (client_tools or searches))):
        returned = []
        tools = _field(resource, 'tools')
        _tool_rows(tools, rid, client_tools=returned, echo=True)
        if _indexed_declarations(tools, rid) != searches:
            raise ResponseStreamProtocolError('Response search declaration, interpreter or computer tool differs from request', rid)
        reason = 'Response client tool declaration differs from request'
        if len(returned) != len(client_tools):
            raise ResponseStreamProtocolError(reason, rid)
        for (actual, target), (expected, bound) in zip(returned, client_tools):
            if not _matches_projection(actual, expected, native) or (bound is not None and target != bound):
                raise ResponseStreamProtocolError(reason, rid)


_GENERATION_SETTINGS = ('max_output_tokens', 'temperature', 'top_p', 'instructions')


def _check_generation_settings(resource, original, response_id, *, snapshot=False):
    for name in _GENERATION_SETTINGS:
        expected = original.get(name)
        if expected is None or (snapshot and not _progress_has(resource, name)
                                and not _progress_has(resource, 'created_at')):
            continue
        value = _field(resource, name)
        types = (str,) if name == 'instructions' else (int, float)
        if type(value) not in types or type(expected) not in types or value != expected:
            raise ResponseStreamProtocolError('Response differs from original settings', response_id)


def _inference_settings(request, rid):
    # These explicit choices also apply to partial projections.
    expected = {}
    if 'model' in request and (not _short_text(request['model'], 256)
                               or re.search(r'[\x00-\x20\x7f]', request['model'])):
        raise ResponseStreamProtocolError('Invalid request model', rid)
    tier = request.get('service_tier')
    if tier is not None and tier not in ('auto', 'default', 'flex', 'scale', 'priority', 'fast', 'ultrafast'):
        raise ResponseStreamProtocolError('Invalid service tier preference', rid)
    text = request.get('text')
    if (('text' in request and text is None) or
            (_progress_has(text, 'format') and _field(text, 'format') is None)):
        raise ResponseStreamProtocolError('Invalid null response text settings', rid)
    if text is not None:
        _supplied_fields(text, rid, 'response text')
    for name in _GENERATION_SETTINGS:
        value = request.get(name)
        if value is None:
            continue
        if name == 'instructions':
            valid = type(value) is str and len(value) <= 16 << 20
        elif type(value) not in (float, int):
            valid = False
        elif name == 'max_output_tokens':
            valid = 1 <= value <= 2147483647 and int(value) == value
        else:
            valid = 0 <= value <= (2 if name == 'temperature' else 1)
        if not valid:
            raise ResponseStreamProtocolError('Invalid generation option', rid)
        expected.setdefault('generation', {})[name] = value
    truncation = request.get('truncation')
    if truncation is not None:
        if truncation not in ('auto', 'disabled'):
            raise ResponseStreamProtocolError('Invalid truncation option', rid)
        expected['truncation'] = truncation
    value = request.get('reasoning')
    if value is None:
        return expected
    fields = _supplied_fields(value, rid, 'reasoning')
    if fields.keys() - {'effort', 'mode', 'context', 'summary', 'generate_summary'}:
        raise ResponseStreamProtocolError('Invalid reasoning option', rid)
    reasoning = {}
    for key, choices in (
            ('effort', ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')),
            ('mode', ('standard', 'pro')),
            ('context', ('auto', 'current_turn', 'all_turns')),
            ('summary', ('auto', 'concise', 'detailed')),
            ('generate_summary', ('auto', 'concise', 'detailed'))):
        option = fields.get(key)
        if option is None and (key != 'mode' or key not in fields):
            continue
        if option not in choices:
            raise ResponseStreamProtocolError('Invalid reasoning option', rid)
        if key == 'generate_summary':
            key = 'summary'
        if key == 'context' and option == 'auto':
            option = 'all_turns'
        if reasoning.setdefault(key, option) != option:
            raise ResponseStreamProtocolError('Conflicting reasoning summaries', rid)
    if reasoning:
        expected['reasoning'] = reasoning
    return expected


_OPERATION_TEXT = ('user', 'safety_identifier', 'personality')


def _valid_operation_text(key, value):
    # Readers also recover accepted tasks from before the 128-character
    # safety_identifier limit. They never submit a new creation.
    return (isinstance(value, str) and len(value) <= 4096
            and not re.search(r'[\ud800-\udfff]', value)
            and (key != 'personality' or value in ('friendly', 'pragmatic')))


def _operation_text(request, rid, complete):
    expected = {}
    for key in _OPERATION_TEXT:
        if key not in request:
            if complete:
                expected[key] = None
            continue
        value = request[key]
        if (key == 'personality' or value is not None) and not _valid_operation_text(key, value):
            raise ResponseStreamProtocolError('Invalid original Response field: ' + key, rid)
        # StringOption omits null identifiers but preserves empty strings.
        expected[key] = value
    return expected


def _image_selection(request, rid, complete, prefix):
    # ParseResponsesEnvelope runs after prompt expansion but before resolving
    # item references, previous turns, conversation state or tool results.
    explicit = 'image' in request
    if explicit:
        fields = _wire_fields(request['image'], rid, 'image options')
        policy = fields.get('context_compression', 'auto')
        if fields.keys() - {'context_compression'} or policy not in ('auto', 'enabled', 'disabled'):
            raise ResponseStreamProtocolError('Invalid request image policy', rid)
        if policy != 'auto':
            return (policy,)
    partial = not explicit and not complete

    count = 0
    for rows in (prefix, request.get('input')):
        if not isinstance(rows, (list, tuple)):
            continue
        for row in rows:
            parts = _field(row, 'content')
            if _field(row, 'role') != 'user' or not isinstance(parts, (list, tuple)):
                continue
            for part in parts:
                if _field(part, 'type') == 'input_image':
                    count += 1
                    if count >= 2:
                        # An omitted setting in a partial request could hide an
                        # explicit override. Both choices still publish a mode.
                        return ('enabled', 'disabled') if partial else ('enabled',)
    if partial:
        return (None, 'enabled', 'disabled')
    # No option was posted: auto only publishes a field when it is enabled.
    single = 'disabled' if explicit else None
    if ((request.get('prompt') is not None and prefix is None)
            or request.get('agent') is not None or request.get('session') is not None
            or not complete and 'input' not in request):
        return (single, 'enabled')
    return (single,)


def _resolved_image(resource, rid):
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    if isinstance(extra, Mapping) and 'image' in extra:
        value = extra['image']
    elif _progress_has(resource, 'image'):
        value = _field(resource, 'image')
    else:
        return None
    fields = _wire_fields(value, rid, 'response image')
    if set(fields) != {'context_compression'} or fields['context_compression'] not in ('enabled', 'disabled'):
        raise ResponseStreamProtocolError('Invalid resolved image policy', rid)
    return fields['context_compression']


def _queue_agent_wait(queues, row, key, rid):
    if _field(row, 'action') != 'wait_agent' or not isinstance(key, str):
        return
    agent = _field(row, 'agent')
    parent = _field(agent, 'agent_name') if agent is not None else 'root'
    target = _json_object(_field(row, 'arguments'), rid, 'agent arguments').get('target')
    if (isinstance(parent, str) and parent and isinstance(target, str)
            and target.startswith(parent + '/') and len(target) > len(parent) + 1):
        queues.setdefault(target, deque()).append(key)


def _consume_wait_child(queues, waiting, row):
    # An open wait consumes at most one child message, in call order.
    # Only the corresponding call output settles the wait.
    if (_field(row, 'type') in ('message', None) and _field(row, 'role') == 'assistant'
            and _field(row, 'status') in ('completed', 'incomplete')):
        name = _field(_field(row, 'agent'), 'agent_name')
        queue = queues.get(name) if isinstance(name, str) else None
        while queue:
            if queue.popleft() in waiting:
                return True
    return False


def _turn_sources(request, complete, template, history, rid):
    # Previous turns can supply a prefix. A reference can stand for one
    # unknown item, but cannot turn an unrelated ID into a removal.
    context = _field(request.get('reasoning'), 'context')
    prompt = request.get('prompt') is not None and template is None
    managed = request.get('agent') is not None or request.get('session') is not None
    implicit = managed or (prompt and 'reasoning' not in request)
    if context != 'current_turn' and (context is not None or complete and not implicit):
        return False
    if not _fresh_input(request) and not _creation_source(request):
        return None
    # The tool reader validates the original ID bindings separately. Use
    # only public rows. A sealed prefix never grants a visible removal ID.
    def items(value):
        return value if isinstance(value, (list, tuple)) and len(value) <= 4096 else ()

    prior = _field(_field(history, 'inherited'), 'items')
    inherited = items(prior)
    refs = {_field(r, 'id'): r for r in items(_field(history, 'referenced_items'))
            if _application_id(_field(r, 'id'))}
    tail = request.get('input')
    if isinstance(tail, str):
        tail = [dict(role='user')]
    rows = [*inherited, *items(template), *items(tail)]
    # Unknown originals may supply IDs only at the matching position.
    missing = prior is None and any(request.get(k) is not None
                                    for k in ('previous_response_id', 'conversation'))
    gap = len(inherited) if prompt else (0 if missing or managed else -1)
    sealed = items(_field(_field(history, 'sealed_prefix'), 'items'))
    known = {_field(r, 'id') for r in sealed if _application_id(_field(r, 'id'))}
    queues, waiting, children = {}, set(), set()
    for i, row in enumerate(rows):
        key = _field(row, 'id')
        if _application_id(key):
            known.add(key)
            if _item_reference(row):
                rows[i] = row = refs.get(key, row)
        kind, call = _field(row, 'type'), _field(row, 'call_id')
        if kind == 'multi_agent_call' and isinstance(call, str):
            waiting.add(call)
            _queue_agent_wait(queues, row, call, rid)
        elif kind == 'multi_agent_call_output' and isinstance(call, str):
            waiting.discard(call)
        elif _consume_wait_child(queues, waiting, row):
            children.add(i)

    required, eligible = set(), {}
    boundary = possible = compacted = False
    anonymous = []
    for i in reversed(range(len(rows))):
        if i + 1 == gap:
            possible = True
        if i in children:
            continue
        row = rows[i]
        key = _field(row, 'id')
        kind = _field(row, 'type')
        if _item_reference(row):
            if possible and _application_id(key):
                eligible[key] = i
            possible = True
        elif kind == 'compaction':
            possible = compacted = True
        elif kind == 'mcp_approval_response':
            # The decision is user input. The proposal is assistant output.
            boundary = possible = True
        elif kind in ('message', None):
            if _field(row, 'role') == 'user':
                boundary = possible = True
            elif (_field(row, 'agent') is not None
                  and _field(_field(row, 'agent'), 'agent_name') != 'root'):
                possible = True
        elif possible and kind == 'reasoning':
            content = _field(row, 'content')
            active = bool(_field(row, 'summary')) or (
                isinstance(content, (list, tuple)) and any(_field(p, 'text') for p in content))
            if active or _field(row, 'encrypted_content') is not None:
                if key is None:
                    anonymous.append((i, active and boundary and not compacted))
                elif _application_id(key):
                    eligible[key] = i
                    if active and boundary and not compacted:
                        required.add(key)
    return gap, known, required, eligible, anonymous


def _turn_ids(resource, rid, policy=None):
    if not _speech_has(resource, 'input_transformations'):
        return None
    invalid = ResponseStreamProtocolError('Invalid response input transformations', rid)
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    rows = (extra['input_transformations'] if isinstance(extra, Mapping) and 'input_transformations' in extra
            else _field(resource, 'input_transformations'))
    reasoning = _field(resource, 'reasoning')
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 4096 or policy is False
            or _progress_has(reasoning, 'context') and _field(reasoning, 'context') != 'current_turn'):
        raise invalid
    ids, seen = [], set()
    for row in rows:
        fields = _wire_fields(row, rid, 'input transformation')
        key = fields.get('id')
        if (not _application_id(key) or key in seen or set(fields) != {'id', 'action', 'type', 'reason'}
                or fields['type'] != 'reasoning' or fields['action'] != 'removed'
                or fields['reason'] != 'turn_boundary'):
            raise invalid
        ids.append(key)
        seen.add(key)
    if policy is not None:
        gap, known, required, eligible, anonymous = policy
        if not required <= seen:
            raise invalid
        # Only the server can name an anonymous item. Match the number
        # of generated IDs between each pair of visible anchors in order.
        last, pending, remaining = -1, [], len(anonymous)
        for key in [*ids, None]:
            if key is not None and key not in eligible:
                if key in known:
                    raise invalid
                pending.append(key)
                continue
            limit = eligible.get(key, math.inf)
            if limit <= last:
                raise invalid
            need = slots = 0
            while remaining and anonymous[remaining - 1][0] < limit:
                remaining -= 1
                slots += 1
                need += int(anonymous[remaining][1])
            visible = pending
            if last < gap <= limit:
                # The supplied history cannot identify this segment.
                visible = pending[-need:] if need else []
            if not need <= len(visible) <= slots or any(
                    not re.fullmatch(r'item_[0-9a-f]{32}', k) for k in visible):
                raise invalid
            last, pending = limit, []
    return ids


def _create_controls(request, rid, complete):
    if 'input_transformations' in request or 'tool_usage' in request:
        raise ResponseStreamProtocolError('Output field in original request', rid)
    # These options are not part of a public Response. Validate the stored
    # original before a lookup, and never include caller values in errors.
    stream = request.get('stream')
    if stream is not None and type(stream) is not bool:
        raise ResponseStreamProtocolError('Invalid original stream flag', rid)
    options = request.get('stream_options')
    if options is not None:
        if ((complete or 'stream' in request) and stream is not True
                or not isinstance(options, Mapping)
                or options.keys() - {'include_obfuscation'}
                or 'include_obfuscation' in options and type(options['include_obfuscation']) is not bool):
            raise ResponseStreamProtocolError('Invalid original stream_options', rid)

    # Long windows require background work, even if a partial projection
    # omitted that flag. A full stored request must have opted in explicitly.
    extended = False
    if 'background_options' in request:
        background = request['background_options']
        if (not isinstance(background, Mapping)
                or background.keys() - {'completion_window', 'continuation_id'}):
            raise ResponseStreamProtocolError('Invalid original background options', rid)
        hint = background.get('continuation_id', '')
        window = background.get('completion_window', 'soonest')
        if (not isinstance(hint, str) or re.search(r'[\ud800-\udfff]', hint)
                or window not in ('soonest', '2h', '8h')):
            raise ResponseStreamProtocolError('Invalid original background options', rid)
        extended = window != 'soonest'
        if extended and (stream is True or options is not None
                         or (complete or 'background' in request) and request.get('background') is not True
                         or request.get('service_tier') not in (None, 'auto', 'default')):
            raise ResponseStreamProtocolError('Incompatible original background window', rid)

    if 'q4t_audio' in request:
        audio = request['q4t_audio']
        if (not isinstance(audio, Mapping) or audio.keys() != {'format', 'voice'}
                or audio['format'] != 'pcm16'):
            raise ResponseStreamProtocolError('Invalid original speech options', rid)
        voice = audio['voice']
        if isinstance(voice, Mapping) and voice.keys() == {'id'}:
            voice = voice['id']
        # The service resolves names and authorizes custom voices. Count
        # Unicode scalars, not bytes, as in ParseSpeechRequest.
        if (not isinstance(voice, str) or not 1 <= len(voice) <= 256
                or '\0' in voice or not _short_text(voice, 4 * 256)):
            raise ResponseStreamProtocolError('Invalid original speech voice', rid)

    # SignedSeed checks the actual JSON decimal. float(-2**63) serializes
    # below INT64_MIN, while an integer spelling of INT64_MIN is exact.
    seed = request.get('seed')
    if seed is not None:
        exact = (type(seed) is int and -(2**63) <= seed < 2**63 or
                 type(seed) is float and seed.is_integer() and -(2**63) < seed < 2**63)
        if not exact:
            raise ResponseStreamProtocolError('Invalid original seed', rid)
    timeout = request.get('request_timeout_ms')
    if timeout is not None and (type(timeout) not in (int, float)
                                or not 1 <= timeout <= 10800000 or timeout != int(timeout)):
        raise ResponseStreamProtocolError('Invalid original request_timeout_ms', rid)
    if 'request_id' in request or 'cancel_token' in request:
        key, token = request.get('request_id'), request.get('cancel_token')
        if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key)
                or key.startswith(('chatcmpl-auto-', 'cmpl-auto-'))
                or not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token)):
            raise ResponseStreamProtocolError('Invalid original cancellation fields', rid)
    return extended


def _operation_settings(request, rid, *, stored=False, prefix=None, history=None):
    # A general reader can have only a subset of the request. A stored
    # lookup has the entire operation and must also enforce omitted defaults.
    extended = _create_controls(request, rid, stored)
    expected = _operation_text(request, rid, stored)
    expected['turns'] = _turn_sources(request, stored, prefix, history, rid)
    if stored or 'q4t_audio' in request:
        expected['q4t_audio'] = 'q4t_audio' in request
    expected['image'] = _image_selection(request, rid, stored, prefix)
    for key, default in (('background', False), ('store', True)):
        if stored or key in request:
            value = request.get(key)
            if value is not None and type(value) is not bool:
                raise ResponseStreamProtocolError('Invalid operation flag', rid)
            expected[key] = default if value is None else value
    if extended:
        expected.update(background=True, service_tier='default')
    if stored or 'metadata' in request:
        tags = request.get('metadata')
        if tags is None:
            tags = {}
        if (not isinstance(tags, Mapping) or len(tags) > 16 or
                any(not isinstance(k, str) or len(k) > 64 or not isinstance(v, str) or len(v) > 512
                    for k, v in tags.items())):
            raise ResponseStreamProtocolError('Invalid operation metadata', rid)
        expected['metadata'] = dict(tags)
    return expected


def _check_queue(phase, background, rid):
    # A projected response.queued event can omit the status field.
    if phase == 'queued' and background is False:
        raise ResponseStreamProtocolError('Queued Response differs from original operation', rid)


def _carries_output(resource):
    # A projected result can retain calls or an answer without a timestamp.
    output = _field(resource, 'output')
    return isinstance(output, (list, tuple)) and bool(output)


def _check_operation(resource, expected, rid, *, stored=False):
    # SDKs can retain store in model_extra without listing it in
    # model_fields_set. A wire key named "model_extra" has no such meaning.
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    if not isinstance(extra, Mapping):
        extra = {}
    full = stored or 'created_at' in extra or _progress_has(resource, 'created_at')
    _check_queue(_field(resource, 'status'), expected.get('background'), rid)
    for key, value in expected.items():
        if key == 'turns':
            _turn_ids(resource, rid, value)
            continue
        if key == 'service_tier':
            # Minimal tool projections can omit generation settings.
            if key in extra or _progress_has(resource, key):
                actual = extra[key] if key in extra else _field(resource, key)
                if actual != value:
                    raise ResponseStreamProtocolError('Response tier conflicts with background window', rid)
            continue
        if key == 'q4t_audio':
            if not value and (key in extra or _progress_has(resource, key)):
                raise ResponseStreamProtocolError('Unexpected speech receipt', rid)
            continue
        if key == 'image':
            actual = _resolved_image(resource, rid)
            terminal = (_field(resource, 'object') == 'response'
                        and _field(resource, 'status') in _TERMINALS.values())
            if actual is None and not (full or terminal or _carries_output(resource)):
                continue
            if actual not in value:
                raise ResponseStreamProtocolError('Response image policy differs from request', rid)
            # A resolved prompt may be the first proof of the effective mode.
            expected[key] = (actual,)
            continue
        if key in _OPERATION_TEXT:
            supplied = key in extra or _progress_has(resource, key)
            if supplied:
                actual = extra[key] if key in extra else _field(resource, key)
                if not isinstance(actual, str) or actual != value:
                    raise ResponseStreamProtocolError('Response differs from original field: ' + key, rid)
            elif value is not None and (full or _carries_output(resource)):
                raise ResponseStreamProtocolError('Missing original Response field: ' + key, rid)
            continue
        if key in extra:
            actual = extra[key]
        elif full or _progress_has(resource, key):
            actual = _field(resource, key)
        else:
            continue
        if key == 'metadata':
            if not isinstance(actual, Mapping) or actual != value:
                raise ResponseStreamProtocolError('Response metadata differs from original operation', rid)
        elif actual is not value:
            raise ResponseStreamProtocolError('Response flag differs from original operation', rid)


def _creation_source(request):
    return any(request.get(k) is not None for k in
               ('input', 'instructions', 'previous_response_id', 'conversation', 'prompt'))


def _fresh_input(request):
    return (request.get('input') is not None or (
        'input' not in request and request.get('instructions') is not None)) and all(
        request.get(k) is None for k in ('prompt', 'previous_response_id', 'conversation', 'agent', 'session'))


def _queued_settings(request, snapshot, rid):
    """Pin a trusted pre-upgrade queued resource. Never infer it from a new reply."""
    invalid = ResponseStreamProtocolError('Invalid legacy queued Response', rid)
    if (not isinstance(snapshot, Mapping) or not isinstance(rid, str)
            or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', rid)
            or snapshot.get('id') != rid or snapshot.get('object') != 'response'
            or snapshot.get('status') != 'queued' or snapshot.get('output') != []
            or snapshot.get('background') is not True or snapshot.get('store') is not True
            or _field(snapshot.get('reasoning'), 'effort') != 'xhigh'
            or request.get('background') is not True or request.get('store') is False
            or not _creation_source(request)
            or any(request.get(k) is not None for k in ('agent', 'session'))
            or any(snapshot.get(k) is not None for k in ('completed_at', 'error', 'incomplete_details'))
            or _field(request.get('reasoning'), 'effort') is not None):
        raise invalid
    model, created, limit = (snapshot.get(k) for k in ('model', 'created_at', 'max_output_tokens'))
    if (not isinstance(model, str) or not model or request.get('model', model) != model
            or not _valid_sequence(created) or type(limit) is not int or not 1 <= limit <= 2**31 - 1
            or request.get('max_output_tokens') not in (None, limit)):
        raise invalid
    _check_operation(snapshot, _operation_settings(request, rid, stored=True), rid, stored=True)
    return {'reasoning.effort': 'xhigh', 'id': rid, 'created_at': created,
            'model': model, 'max_output_tokens': limit}


def _native_defaults(request, rid, legacy_queue=None):
    """Defaults from ResponsesPlan, only for whole create bodies."""
    queued = _queued_settings(request, legacy_queue, rid) if legacy_queue is not None else {}
    if not _creation_source(request):
        return {}
    # ResponsesExecution reports the actual tier. Output budgets vary
    # with deployment settings and client quotas.
    defaults = {'service_tier': 'default'}
    if request.get('agent') is not None or request.get('session') is not None:
        return defaults

    # PromptRegistry replaces whole options, including explicit nulls.
    def supplied(key):
        return request.get('prompt') is None or key in request

    for key, default in (('temperature', 1), ('top_p', 1), ('instructions', None),
                         ('truncation', 'disabled')):
        if supplied(key) and request.get(key) is None:
            defaults[key] = default
    if supplied('reasoning'):
        reasoning = request.get('reasoning')
        for key, default in (('effort', 'medium'), ('context', 'all_turns'),
                             ('mode', 'standard'), ('summary', None)):
            if key == 'summary' and _field(reasoning, 'generate_summary') is not None:
                continue
            if _field(reasoning, key) is None:
                defaults['reasoning.' + key] = default
    if supplied('text'):
        text = request.get('text')
        if _field(text, 'verbosity') is None:
            defaults['text.verbosity'] = 'medium'
        if _field(text, 'format') is None:
            defaults['text.format'] = {'type': 'text'}
    defaults.update(queued)
    return defaults


def _check_native_defaults(resource, defaults, rid):
    # A projected tool receipt can have a timestamp without generation settings.
    if 'id' not in defaults and not (_progress_has(resource, 'created_at') and
            (_progress_has(resource, 'model') or _progress_has(resource, 'max_output_tokens'))):
        return
    for path, expected in defaults.items():
        parent, _, name = path.rpartition('.')
        obj = _field(resource, parent) if parent else resource
        extra = None if isinstance(obj, Mapping) else getattr(obj, 'model_extra', None)
        if isinstance(extra, Mapping) and name in extra:
            actual = extra[name]
        elif _progress_has(obj, name):
            actual = _field(obj, name)
        else:
            raise ResponseStreamProtocolError('Missing native Response setting: ' + path, rid)
        if path == 'text.format':
            actual = _supplied_fields(actual, rid, 'response format')
        if actual != expected or type(actual) is bool:
            raise ResponseStreamProtocolError('Response differs from native default: ' + path, rid)


_LOCAL_HISTORY_KEYS = {'program_dispatches', 'programDispatches', 'tool_history', 'toolHistory',
                       'referenced_items', 'referencedItems', 'followup_prompt_items', 'followupPromptItems',
                       'prompt_version', 'promptVersion', 'parent_prompt_version', 'parentPromptVersion',
                       'parent_mcp_approval_requests', 'parentMcpApprovalRequests',
                       'followup_prompt_version', 'followupPromptVersion',
                       'partial_append', 'partialAppend', 'confirmed_appends', 'confirmedAppends',
                       'confirmed_call_ids', 'confirmedCallIds',
                       'submission_targets', 'submissionTargets', 'call_ids', 'stored_items', 'resolved_items'}


_REGISTERED_OPTIONS = (*_GENERATION_SETTINGS, 'model', 'truncation', 'reasoning',
                       'moderation', 'prompt_cache_options', 'prompt_cache_key',
                       'prompt_cache_retention', 'context_management', 'access_programs')


_ACCESS_PROGRAMS = ('standard', 'daybreak_blue', 'daybreak_red')


def _cache_selection(request, rid, *, complete=False):
    # An unexpanded prompt or partial request can supply only explicit constraints.
    key = request.get('prompt_cache_key')
    retention = request.get('prompt_cache_retention')
    if (key is not None and (not isinstance(key, str) or len(key) > 512 or key and not _short_text(key, 2048))
            or retention not in (None, 'in-memory', 'in_memory', '24h')):
        raise ResponseStreamProtocolError('Invalid prompt cache key or retention', rid)
    cache = {}
    if 'prompt_cache_options' in request:
        cache = _supplied_fields(request['prompt_cache_options'], rid, 'prompt cache')
        comparison = cache.get('comparison_response_id')
        if (cache.keys() - {'mode', 'ttl', 'prewarm', 'comparison_response_id'}
                or cache.get('mode', 'implicit') not in ('implicit', 'explicit')
                or cache.get('ttl', '30m') not in ('30m', '12h')
                or type(cache.get('prewarm', False)) is not bool
                or comparison is not None and not _application_id(comparison)):
            raise ResponseStreamProtocolError('Invalid prompt cache options', rid)
    result = {}
    if complete or 'prompt_cache_key' in request:
        result['key'] = key
    if complete or 'prompt_cache_retention' in request:
        result['retention'] = '24h' if retention == '24h' else 'in_memory'
        result['explicit_retention'] = 'prompt_cache_retention' in request
    if complete or 'prompt_cache_options' in request:
        result['cache_explicit'] = 'prompt_cache_options' in request
        # Prewarm controls execution and is absent from PublicPromptCacheOptions.
        public = dict(mode=cache.get('mode', 'implicit'), ttl=cache.get('ttl', '30m'))
        if cache.get('comparison_response_id') is not None:
            public['comparison_response_id'] = cache['comparison_response_id']
        result['cache'] = public
    return result


def _registered_selection(request, rid, *, complete=False):
    """Local constraints only. The server determines the actual access policy."""
    result = _cache_selection(request, rid, complete=complete)
    invalid = ResponseStreamProtocolError('Invalid registered access or context settings', rid)
    access = _supplied_fields(request.get('access_programs', {}), rid, 'access programs')
    if access and (set(access) != {'cyber'} or access['cyber'] not in _ACCESS_PROGRAMS):
        raise invalid
    # The compaction policy is bound by the original request and inherited
    # settings in the cursor. It has no corresponding public response field.
    context = request.get('context_management')
    if context is not None:
        if not isinstance(context, (list, tuple)) or len(context) > 1:
            raise invalid
        for item in context:
            row = _supplied_fields(item, rid, 'context policy')
            threshold = row.get('compact_threshold')
            if (row.keys() - {'type', 'compact_threshold'} or row.get('type') != 'compaction'
                    or threshold is not None and (type(threshold) not in (int, float)
                        or not 1 <= threshold <= 2**31 - 1 or int(threshold) != threshold)):
                raise invalid
    if complete or 'access_programs' in request:
        result['access'] = access.get('cyber')
    return result


def _check_selection(resource, rid, policy, native):
    settings = policy.get('selection')
    if not settings:
        return None
    output = _carries_output(resource)
    # 2.x and 3.x expose different subsets of these fields in model_extra.
    # A raw JSON object never grants special meaning to a "model_extra" key.
    if not isinstance(resource, Mapping) and isinstance(getattr(resource, 'model_extra', None), Mapping):
        resource = _wire_fields(resource, rid, 'response')
    # Missing timestamps cannot turn a stored response into an ID notification.
    modern = _progress_has(resource, 'prompt_cache_options')
    retained = _progress_has(resource, 'prompt_cache_retention')
    native = native or modern or retained or any(
        _progress_has(resource, key) for key in ('store', 'usage', 'completed_at'))
    # Early Responses snapshots omitted both public cache fields.
    require_cache = native or output
    if 'cache' in settings and (modern or require_cache and (settings['cache_explicit'] or retained)):
        echo = _wire_fields(_field(resource, 'prompt_cache_options'), rid, 'prompt cache')
        if echo != settings['cache']:
            raise ResponseStreamProtocolError('Response cache settings differ from prompt', rid)
    has_key = _progress_has(resource, 'prompt_cache_key')
    if 'key' in settings and (require_cache or has_key) and _field(resource, 'prompt_cache_key') != settings['key']:
        raise ResponseStreamProtocolError('Response cache key differs from prompt', rid)
    if 'retention' in settings and (retained or require_cache and (modern or settings['explicit_retention'])):
        value = _field(resource, 'prompt_cache_retention')
        if ('in_memory' if value == 'in-memory' else value) != settings['retention']:
            raise ResponseStreamProtocolError('Response cache retention differs from prompt', rid)
    has_access = _progress_has(resource, 'access_programs')
    has_receipt = _progress_has(resource, 'q4t_access_program')
    if 'access' not in settings or not (native or has_access or has_receipt):
        return None
    invalid = ResponseStreamProtocolError('Response access selection differs from prompt', rid)
    # The cursor records this selection with the public tool choice.
    if not has_access or not _progress_has(resource, 'tool_choice'):
        raise invalid
    selection = _field(resource, 'access_programs')
    actual = None
    if selection is not None:
        row = _wire_fields(selection, rid, 'access selection')
        if set(row) != {'cyber'} or row['cyber'] not in _ACCESS_PROGRAMS:
            raise invalid
        actual = row['cyber']
    requested = settings['access']
    # Default standard access is returned as null. Explicit standard is echoed.
    if (requested is not None and actual != requested) or (requested is None and actual == 'standard'):
        raise invalid
    specialized = actual not in (None, 'standard')
    receipt = None
    if has_receipt:
        receipt = _wire_fields(_field(resource, 'q4t_access_program'), rid, 'access receipt')
        model = receipt.get('backend_model')
        digest = receipt.get('policy_sha256')
        treatment = 'operator_system_instructions' if specialized else 'standard'
        # The public request model can be an alias of the configured backend.
        if (set(receipt) != {'authority', 'policy_sha256', 'backend_model', 'treatment'}
                or receipt['authority'] != 'q4t-local' or receipt['treatment'] != treatment
                or not _short_text(model, 256) or re.search(r'[\x00-\x20\x7f]', model)
                or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)):
            raise invalid
    elif specialized:
        raise invalid
    return [actual, receipt] if actual is not None or receipt is not None else None



def _registered_options(request, version, rid):
    """Render local comparison fields. Never change the request or inherit transport options."""
    if version is None:
        return {}, None
    definition = version['definition']
    prefix, rendered = _render_registered_template(request, definition, rid, partial=True)
    settings = {key: rendered[key] for key in _REGISTERED_OPTIONS if key in rendered}
    # Registration validates the template before any explicit replacement.
    _inference_settings(settings, rid)
    _review_policy(settings, rid)
    _registered_selection(settings, rid)
    if 'variables' in definition:
        # Only a complete definition proves omission. The selected deployment
        # still determines its own model and client-specific output budget.
        for name in ('instructions', 'top_p', 'temperature', 'reasoning', 'truncation'):
            settings.setdefault(name, None)
    options = {key: value for key, value in settings.items() if key not in request}
    return options, prefix if 'variables' in definition else None


def _check_input_message(row, invalid, *, rendered=False, projected=False):
    """Check the wire source before a saved page can mask fields or add IDs."""
    shape = _COMPACT_AGENT_SHAPES['message'] if _agent_history_row(row) else _APPEND_MESSAGE_SHAPE
    if (not _conversation_shape(row, shape, (list, tuple))
            or row.get('role') != 'assistant' and row.get('phase') is not None
            or 'id' in row and not _application_id(row['id'])):
        raise invalid
    if isinstance(row['content'], str):
        return
    for part in row['content']:
        # Rendering already checked each original and each bound media value.
        if not rendered and part['type'] in ('input_image', 'input_file'):
            mask = projected and part.get('image_url') is None
            if not _reference_media(part, mask):
                raise invalid
        # The input union checks identities and nonnegative integral offsets
        # (including 1.0). Event sequence numbers have a stricter contract.
        if part['type'] == 'output_text':
            length = len(part['text'])
            for ref in part['annotations']:
                if 'index' in ref:
                    if ref['index'] > length:
                        raise invalid
                elif not ref['start_index'] < ref['end_index'] <= length:
                    raise invalid


def _visible_item_id(row):
    key = _field(row, 'id')
    if key is None and _field(row, 'type') == 'compaction':
        return _compaction_id(row)
    return key


def _message_ids(rows, rid, history=None):
    # Item IDs share one namespace after prompt expansion. Tool call IDs
    # and legacy result aliases are checked separately by the call reader.
    seen = {}
    for row in rows:
        key = _visible_item_id(row)
        if not isinstance(key, str):
            continue
        message = _field(row, 'type') == 'message' or (
            _field(row, 'type') is None and _has_field(row, 'role'))
        if key in seen and (message or seen[key]):
            detail = ' in local tool history' if history is not None else ''
            raise ResponseStreamProtocolError('Repeated Responses message ID' + detail, rid)
        seen[key] = message


def _valid_result_media(value, *, function_input=False):
    # The caller has checked the part union. Unlike message images, tool
    # result images keep their source even on the default public page.
    return isinstance(value, str) or all(
        _reference_media(part, False, function_input)
        for part in value if part['type'] in ('input_image', 'input_file'))


def _check_result_content(value, kind, rid, *, strict=False, program=False):
    # Conversation appends and returned results use the stricter union.
    # A Responses creation naming a conversation still uses the input union.
    function_input = kind == 'function_call_output' and not strict
    shape = (_FUNCTION_RESULT_SHAPE if function_input else
             _CONVERSATION_NODES[_CONVERSATION_SHAPES[kind]]['properties']['output'])
    if (not _conversation_shape(value, shape) or not _stored_tool_json(value)
            or not _valid_result_media(value, function_input=function_input)):
        reason = 'Invalid program child result' if program else 'Invalid tool result content'
        raise ResponseStreamProtocolError(reason, rid)


def _check_input_result(item, kind, rid, *, retained):
    if kind == 'computer_call_output':
        # A previously read screenshot can be projected to its type alone.
        shot = _field(item, 'output')
        if shot is not None:
            shot = _supplied_fields(shot, rid, 'historical tool result screenshot')
        if not _screenshot_source(shot, allow_hidden=retained):
            raise ResponseStreamProtocolError('Invalid historical tool result screenshot', rid)
    elif kind in ('function_call_output', 'custom_tool_call_output'):
        # Preserve omitted SDK fields and leave opaque tool text untouched.
        value = _field(item, 'output')
        program = _field(_field(item, 'caller'), 'type') == 'program'
        if isinstance(value, (list, tuple)):
            try:
                value = [_supplied_fields(part, rid, 'tool result part') for part in value]
            except ResponseStreamProtocolError:
                if program:
                    raise ResponseStreamProtocolError('Invalid program child result', rid) from None
                raise
        _check_result_content(value, kind, rid, program=program)


def _submitted_parts(request, rid, history):
    """Check submitted messages and tool results before looking up any projection."""
    rows = request.get('input')
    # PromptRegistry normalizes a null tail to no additional rows. An
    # ordinary Responses creation rejects an explicitly null input.
    if 'input' not in request or isinstance(rows, str) or rows is None and request.get('prompt') is not None:
        return
    if rows is None and history is not None:
        raise ResponseStreamProtocolError('Invalid input for local tool history', rid)
    invalid = ResponseStreamProtocolError('Invalid submitted Responses message', rid)
    if not isinstance(rows, (list, tuple)) or len(rows) > 4096:
        raise invalid
    _message_ids(rows, rid, history)
    for item in rows:
        kind = _field(item, 'type')
        message = (kind == 'message' or _has_field(item, 'role') and kind != 'additional_tools'
                   or kind is None and _has_field(item, 'content'))
        if not message:
            if kind is None and not _has_field(item, 'id'):
                raise invalid
            _check_input_result(item, kind, rid, retained=False)
            continue
        row = _supplied_fields(item, rid, 'input message')
        content = row.get('content')
        if isinstance(content, (list, tuple)) and any(not isinstance(part, Mapping) for part in content):
            row = dict(row, content=[_supplied_fields(part, rid, 'message part') for part in content])
        _check_input_message(row, invalid)


def _render_registered_template(request, definition, rid, *, partial=False):
    """Render a private comparison copy. Resolved items and values stay literal."""
    invalid = ResponseStreamProtocolError('Invalid registered prompt template', rid)
    settings = dict(definition['request'])
    types = definition.get('variables')
    supplied = _field(request['prompt'], 'variables')
    if partial and 'variables' not in definition:
        # A historical record cannot prove which variables were declared.
        types, supplied = {}, {}
    if supplied is None:
        supplied = {}
    if (not isinstance(types, Mapping) or not isinstance(supplied, Mapping)
            or types.keys() != supplied.keys() or len(types) > 64):
        raise invalid
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(',', ':'))

    def size(value):
        try:
            return sum(len(chunk.encode()) for chunk in _history_json(value, encoder))
        except (TypeError, ValueError, RecursionError, OverflowError):
            raise invalid from None

    def check_part(part):
        if not _conversation_shape(dict(role='user', content=[part]), _APPEND_MESSAGE_SHAPE):
            raise invalid
        if part['type'] in ('input_image', 'input_file') and not _reference_media(part, False):
            raise invalid

    variables = {}
    for name, kind in types.items():
        value = supplied[name]
        if kind == 'string':
            if not isinstance(value, str):
                raise invalid
        else:
            if kind not in ('input_text', 'input_image', 'input_file'):
                raise invalid
            value = dict(_supplied_fields(value, rid, 'prompt variable'))
            if value.get('type') != kind:
                raise invalid
            check_part(value)
        variables[name] = value
    if size(variables) > 96 << 20:
        raise invalid

    # Charge each occurrence, serializing a repeated media value only once.
    # Check both the renderer's parts budget and the final expanded request.
    bound = 192 << 20
    remaining = bound
    used = {}

    def expand(text):
        if not isinstance(text, str):
            raise invalid
        parts = []

        def append(value, name=None):
            nonlocal remaining
            if name is not None and name in used:
                entry = used[name]
            else:
                part = dict(type='input_text', text=value) if isinstance(value, str) else value
                entry = part, size(part)
                if name is not None:
                    used[name] = entry
            remaining -= entry[1]
            if remaining < 0 or len(parts) >= 1024:
                raise invalid
            parts.append(entry)

        start = 0
        while start < len(text):
            opening = text.find('{{', start)
            if opening < 0:
                append(text[start:])
                break
            if opening > start:
                append(text[start:opening])
            closing = text.find('}}', opening + 2)
            if closing < 0:
                raise invalid
            name = text[opening+2:closing].strip(' ')
            if name not in variables:
                raise invalid
            append(variables[name], name)
            start = closing + 2
        if not parts:
            append('')
        return parts

    # Count unchanged fields and delimiters once. Avoid constructing large
    # strings which the submitted request replaces, even with explicit null.
    skeleton = dict(settings)
    extra = 0
    instructions = settings.get('instructions')
    if instructions is not None:
        rendered = expand(instructions)
        overhead = size(dict(type='input_text', text=''))
        skeleton['instructions'] = ''
        for part, width in rendered:
            if part['type'] != 'input_text' or 'prompt_cache_breakpoint' in part:
                raise invalid
            extra += width - overhead
        if 'instructions' not in request:
            if sum(len(part['text']) for part, _ in rendered) > 16 << 20:
                raise invalid
            settings['instructions'] = ''.join(part['text'] for part, _ in rendered)

    items = settings.get('input')
    if isinstance(items, str):
        items = [dict(role='user', content=items)]
    if items is None:
        items = []
    else:
        skeleton['input'] = []
    if not isinstance(items, list) or len(items) > 512:
        raise invalid
    result = []
    for row in items:
        extra += int(bool(result))  # comma
        if not isinstance(row, dict):
            raise invalid
        if _item_reference(row) or row.get('type') in _REGISTERED_LITERALS or row.get('type') == 'additional_tools':
            # These items are validated by the catalog and history readers.
            if _item_reference(row) and (row.keys() - {'id', 'type'} or not _application_id(row.get('id'))):
                raise invalid
            if row.get('type') == 'additional_tools' and (
                    row.get('role') != 'developer' or row.keys() - {'type', 'id', 'role', 'tools'}):
                raise invalid
            extra += size(row)
            result.append(row)
            continue
        content = row.get('content')
        if isinstance(content, str):
            content = [dict(type='input_text', text=content)]
        if row.get('type', 'message') != 'message' or not isinstance(content, list):
            raise invalid
        parts = []
        extra += size(dict(row, content=[]))
        for part in content:
            if not isinstance(part, dict):
                raise invalid
            if part.get('type') == 'input_text':
                check_part(part)  # No extra fields may disappear during substitution.
                expanded = expand(part['text'])
                if 'prompt_cache_breakpoint' in part:
                    boundary = part['prompt_cache_breakpoint']
                    last, width = expanded[-1]
                    if 'prompt_cache_breakpoint' in last:
                        if last['prompt_cache_breakpoint'] != boundary:
                            raise invalid
                    else:
                        width += size(dict(prompt_cache_breakpoint=boundary)) - 1
                        expanded[-1] = dict(last, prompt_cache_breakpoint=boundary), width
            else:
                if part.get('type') in ('input_image', 'input_file'):
                    check_part(part)
                expanded = [(part, size(part))]
            if len(parts) + len(expanded) > 1024:
                raise invalid
            for value, width in expanded:
                extra += width + int(bool(parts))
                parts.append(value)
        message = dict(row, content=parts)
        _check_input_message(message, invalid, rendered=True)
        result.append(message)
    if used.keys() != types.keys() or extra + size(skeleton) > bound:
        raise invalid
    return result, settings


def _with_prompt_text(request, version):
    """Expand one whole option on a private view, never on the submitted body."""
    if version is None or 'text' in request:
        return request
    definition = version['definition']
    settings = definition['request']
    if 'text' in settings:
        return dict(request, text=settings['text'])
    if isinstance(definition.get('variables'), Mapping):
        # A complete registration can also prove native defaults. A partial
        # score-only record says nothing about the omitted response format.
        return dict(request, text={})
    return request


def _check_prompt_text(text, rid, *, active):
    invalid = ResponseStreamProtocolError('Invalid registered text settings', rid)
    if (not isinstance(text, dict) or text.keys() - {'format', 'verbosity'}
            or text.get('verbosity') not in (None, 'low', 'medium', 'high')):
        raise invalid
    if 'format' not in text:
        return
    fmt = text['format']
    if not isinstance(fmt, dict):
        raise invalid
    if fmt.get('type') in ('json_object', 'text'):
        if set(fmt) != {'type'}:
            raise invalid
        return
    if (fmt.get('type') != 'json_schema' or fmt.keys() - {'type', 'name', 'schema', 'strict', 'description'}
            or not _tool_name(fmt.get('name')) or not isinstance(fmt.get('schema'), dict)
            or fmt.get('strict') is not None and type(fmt['strict']) is not bool
            or 'description' in fmt and not isinstance(fmt['description'], str)):
        raise invalid
    # Registration checks the envelope. Only the expanded request resolves references.
    if active:
        _answer_format(dict(text=text), rid)


def _request_context(request, response_id, cursor=None, history=None, proposals=None, *, stored=False,
                     legacy_queue=None, prompt_version=None):
    """Pin immutable identifiers before iterating or looking up the resource."""
    if _LOCAL_HISTORY_KEYS & request.keys():
        raise ResponseStreamProtocolError('Local history in posted request', response_id)
    # Fresh submissions have no implicit history. With a reference, preserve
    # partial options unless the SDK request also supplies its model.
    fresh = _fresh_input(request)
    complete = (stored or fresh or legacy_queue is not None or prompt_version is not None
                or (request.get('model') is not None and _creation_source(request)))
    profile = _prompt_scores(request, prompt_version, response_id)
    # Bind the local catalog separately from the original submitted JSON.
    # Keep the original signature for partial, score-only version records.
    catalog = _prompt_catalog(prompt_version, response_id)
    effective = _with_prompt_text(request, prompt_version)
    if prompt_version is not None and 'text' in prompt_version['definition']['request']:
        _check_prompt_text(prompt_version['definition']['request']['text'], response_id,
                           active=effective is not request)
    # Keep explicit and inherited options distinct on resumption. Bind the
    # inherited format even before an event echoes any text settings.
    inherited, prefix = _registered_options(request, prompt_version, response_id)
    if effective is not request and effective['text']:
        inherited['text'] = effective['text']
    pin_profile = (*profile, inherited) if inherited else profile
    expected = {'tool_policy': _tool_policy(request, response_id, cursor, history, proposals,
                                            complete, pin_profile, catalog)}
    _submitted_parts(request, response_id, history)
    request = {**effective, **inherited} if inherited else effective
    registered = prompt_version is not None and 'variables' in prompt_version['definition']
    expected['tool_policy']['review'] = _review_policy(request, response_id, registered=registered)
    if prompt_version is not None:
        expected['tool_policy']['selection'] = _registered_selection(request, response_id, complete=registered)
    if registered:
        expected['tool_policy']['may_prewarm'] = False
    if profile is not None:
        expected['prompt_scores'] = profile
    # Input-only item projections can carry unrelated server limits.
    projected = stored or (fresh and ('input' not in request or 'model' in request))
    expected['tool_policy'].update(projected_limits=projected, local_budget=not stored)
    expected['operation'] = _operation_settings(request, response_id, stored=complete, prefix=prefix, history=history)
    if cursor is not None and 'image' in cursor._progress_identity:
        seen = cursor._progress_identity['image']
        if seen not in expected['operation']['image']:
            raise ResponseStreamProtocolError('Changed image policy on resume', response_id)
        expected['operation']['image'] = (seen,)
    expected.update(_inference_settings(request, response_id))
    if complete:
        expected['native_defaults'] = _native_defaults(request, response_id, legacy_queue)
    pinned = cursor._prompt if cursor is not None else ...
    pinned_text = cursor._text if cursor is not None else None
    text = _text_signature(request.get('text'), response_id)
    if pinned_text is not None and pinned_text != text:
        raise ResponseStreamProtocolError('Request text settings changed on resume', response_id)
    if text != (None, None):
        expected['text'] = text
        # Keep the existing request and checkpoint signatures byte-for-byte.
        expected['tool_policy']['text_echo'] = _text_signature(request.get('text'), response_id, echo=True)
    if complete or 'prompt' in request or 'input' in request:
        expected['prompt'] = _prompt_signature(request.get('prompt'), response_id, resolved=False)
        if profile is not None:
            expected['prompt'] = (expected['prompt'][0], profile[0])
    if pinned is not ...:
        _match_prompt(expected.get('prompt', ...), pinned, response_id)
        expected['prompt'] = pinned
    if 'model' in request:
        expected['model'] = request['model']
    if complete or any(key in request for key in ('input', 'previous_response_id', 'conversation')):
        previous = request.get('previous_response_id')
        conversation = request.get('conversation')
        if conversation is not None and not isinstance(conversation, str):
            conversation = _field(conversation, 'id')
            if conversation is None:
                raise ResponseStreamProtocolError('Invalid conversation', response_id)
        if ((previous is not None and conversation is not None)
                or any(v is not None and (not isinstance(v, str) or not v)
                       for v in (previous, conversation))):
            raise ResponseStreamProtocolError('Invalid request context', response_id)
        expected.update(previous_response_id=previous, conversation=conversation)
    if legacy_queue is not None:
        # This is a retained full resource, never an ID-only notification.
        _check_context(legacy_queue, response_id, expected)
    return expected


def _progress_has(resource, key):
    # SDK projections synthesize absent fields as None. Avoid invoking
    # computed properties such as output_text on an ID-only notification.
    if not isinstance(resource, Mapping):
        supplied = getattr(resource, 'model_fields_set', None)
        if supplied is None:
            supplied = getattr(resource, '__fields_set__', None)
        if isinstance(supplied, (set, frozenset)):
            return key in supplied
    return _has_field(resource, key)


def _wire_text(resource):
    # Python SDKs expose a computed property with the same name as the
    # legacy wire field. Check the retained field before any descriptor.
    if not isinstance(resource, Mapping):
        extra = getattr(resource, 'model_extra', None)
        if isinstance(extra, Mapping) and 'output_text' in extra:
            return extra['output_text']
    return _field(resource, 'output_text') if _progress_has(resource, 'output_text') else None


def _message_phase(item, rid):
    phase = _field(item, 'phase')
    if phase not in (None, 'commentary', 'final_answer'):
        raise ResponseStreamProtocolError('Invalid assistant message phase', rid)
    return phase


def _refusal_marker(part):
    # With no discriminator the SDK may retain refusal only as a model extra.
    return _field(part, 'type') == 'refusal' or _has_field(part, 'refusal')


def _progress_marker(item):
    # Legacy projections can carry a message marker, never a refusal.
    parts = _field(item, 'content')
    return (_field(item, 'type') in (None, 'message')
            and not (_field(item, 'type') is None and _field(item, 'phase') is not None)
            and (parts is None or isinstance(parts, list) and not any(map(_refusal_marker, parts))))


def _speech_has(resource, key):
    # Some SDKs retain unknown wire fields only in model_extra.
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    return _progress_has(resource, key) or isinstance(extra, Mapping) and key in extra


def _check_context(resource, response_id, expected, *, snapshot=False, history=None):
    if ((snapshot or _field(resource, 'status') != 'completed')
            and _speech_has(resource, 'q4t_audio')):
        raise ResponseStreamProtocolError('Unexpected speech receipt before completion', response_id)
    # Pending GETs may expose partial work. SSE lifecycle events precede it.
    if snapshot:
        items = _field(resource, 'output')
        if (_wire_text(resource)
                or (isinstance(items, list) and items and (
                    _progress_has(resource, 'created_at') or _field(resource, 'object') == 'response' or
                    not all(_progress_marker(i) for i in items)))):
            raise ResponseStreamProtocolError('Output in response progress event', response_id)
    # Older SDKs expose completed_at through model_extra but omit it from
    # model_fields_set. A raw dictionary's "model_extra" is ordinary data.
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    for name in ('created_at', 'completed_at'):
        if isinstance(extra, Mapping) and name in extra:
            value = extra[name]
        elif _progress_has(resource, name):
            value = _field(resource, name)
        else:
            continue
        if name == 'completed_at' and value is None:
            continue
        if type(value) is not int and (type(value) is not float or not math.isfinite(value)):
            raise ResponseStreamProtocolError('Invalid response timestamp', response_id)
    output = _field(resource, 'output')
    completed = _field(resource, 'status') == 'completed'
    if completed and _progress_has(resource, 'output') and not isinstance(output, list):
        raise ResponseStreamProtocolError('Invalid response output', response_id)
    if isinstance(output, list):
        if len(output) > 512:
            raise ResponseStreamProtocolError('Response output limit exceeded', response_id)
        seen = set()
        # A bare stream notification may contain only untyped diagnostic
        # fragments. It cannot authorize dispatch or a structured answer.
        check_items = (snapshot or completed) and (
            _field(resource, 'object') == 'response' or any(_field(i, 'type') is not None for i in output))
        results, outstanding = set(), set()
        owners, aliases, prior_ids = history if history is not None else ((), (), ())
        local_aliases = set(aliases)
        running = history is not None and _field(resource, 'status') in ('queued', 'in_progress')
        compacted = False
        for item in output:
            kind = _field(item, 'type')
            if ((check_items and _other_output(item, response_id) and completed)
                    or (not snapshot and _returned_client_result(item))):
                view = _output_view(item, response_id)
                if (not _short_text(view.get('id'), 1024)
                        or not _conversation_shape(view, _OUTPUT_SHAPES[kind])
                        or (kind == 'mcp_approval_response' and view['request_id'] != view['approval_request_id'])):
                    raise ResponseStreamProtocolError('Invalid supplemental response output', response_id)
                if kind in ('function_call_output', 'custom_tool_call_output') and not _valid_result_media(view['output']):
                    raise ResponseStreamProtocolError('Invalid returned tool result media', response_id)
                if kind == 'compaction':
                    if compacted or not view.get('encrypted_content') or 'status' in view:
                        raise ResponseStreamProtocolError('Invalid completed compaction', response_id)
                    compacted = True
                if kind in _CLIENT_RESULTS:
                    field = 'approval_request_id' if kind == 'mcp_approval_response' else 'call_id'
                    key = view.get(field)
                    # A projected function result may omit its owner. A supplied
                    # owner must identify the action that received the result.
                    if field in view and not _client_key(kind, key):
                        raise ResponseStreamProtocolError('Invalid client result ID', response_id)
                    if key in results:
                        raise ResponseStreamProtocolError('Duplicate client result', response_id)
                    results.add(key)
            if (check_items and _awaits_client(item)) or (running and _visible_client_id(item)):
                call = _field(item, 'id' if kind == 'mcp_approval_request' else 'call_id')
                if kind == 'computer_call' and (not _client_key(kind, call) or not _application_id(_field(item, 'id'))):
                    raise ResponseStreamProtocolError('Invalid computer call ID', response_id)
                if isinstance(call, str):
                    if call in outstanding:
                        raise ResponseStreamProtocolError('Duplicate client call ID', response_id)
                    # An MCP proposal's ID is also its item ID. Even an
                    # unresolved input reference exposes that identifier.
                    if kind in (*_CALL_TYPES, 'computer_call') and _field(item, 'id') in prior_ids:
                        raise ResponseStreamProtocolError('Client item ID already in history', response_id)
                    if call in owners or kind == 'mcp_approval_request' and call in prior_ids:
                        raise ResponseStreamProtocolError('Client call ID already in history', response_id)
                    if kind == 'local_shell_call':
                        identifier = _field(item, 'id')
                        # LocalShellHistory registers both at once. A single
                        # command may use the same value for both identifiers.
                        if (not isinstance(identifier, str) or identifier in local_aliases or call in local_aliases):
                            raise ResponseStreamProtocolError('Repeated local shell identity', response_id)
                        local_aliases.update((identifier, call))
                    outstanding.add(call)
            identifier = _field(item, 'id')
            if (kind in ('message', 'reasoning') and _progress_has(item, 'id')
                    and not _short_text(identifier, 1024)):
                raise ResponseStreamProtocolError('Invalid message ID', response_id)
            if isinstance(identifier, str):
                if identifier in seen:
                    raise ResponseStreamProtocolError('Duplicate output item ID', response_id)
                seen.add(identifier)
            if _field(item, 'type') == 'message':
                _message_phase(item, response_id)
        if outstanding and any(not key or key in outstanding for key in results):
            raise ResponseStreamProtocolError('Client action conflicts with result', response_id)
    # A projected ID-only notification may omit context. A native snapshot
    # always reflects the resolved reference, including its concrete version.
    if not snapshot or _progress_has(resource, 'prompt') or _progress_has(resource, 'created_at'):
        actual = _prompt_signature(_field(resource, 'prompt'), response_id, resolved=True)
        _match_prompt(expected.get('prompt', ...), actual, response_id)
        expected['prompt'] = actual
    for key, requested in expected.items():
        if key == 'prompt':
            continue
        if key == 'prompt_scores':
            _check_prompt_top(resource, requested, response_id)
            continue
        if key == 'native_defaults':
            _check_native_defaults(resource, requested, response_id)
            continue
        if key == 'tool_policy':
            _check_tool_policy(resource, response_id, requested)
            continue
        if key == 'operation':
            _check_operation(resource, requested, response_id)
            continue
        if key == 'text':
            if _progress_has(resource, key) or _progress_has(resource, 'created_at'):
                actual = _text_signature(_field(resource, key), response_id, requested, echo=True)
                if actual != expected['tool_policy']['text_echo']:
                    raise ResponseStreamProtocolError('Response format differs from request', response_id)
            continue
        if key == 'generation':
            _check_generation_settings(resource, requested, response_id, snapshot=snapshot)
            continue
        if key in ('reasoning', 'truncation'):
            if snapshot and not (_progress_has(resource, key) or _progress_has(resource, 'created_at')):
                continue
            observed = _field(resource, key)
            if key == 'reasoning':
                actual = _supplied_fields(observed, response_id, key)
                if any(actual.get(k) != v for k, v in requested.items()):
                    raise ResponseStreamProtocolError('Response reasoning differs from request', response_id)
            elif observed != requested:
                raise ResponseStreamProtocolError('Response truncation differs from request', response_id)
            continue
        _check_context_field(resource, response_id, key, requested, snapshot)


def _check_context_field(resource, response_id, key, requested, snapshot):
    if snapshot and not _progress_has(resource, key):
        return
    observed = _field(resource, key)
    if key == 'conversation' and observed is not None:
        observed = _field(observed, 'id')
        if observed is None:
            raise ResponseStreamProtocolError('Invalid response conversation', response_id)
    if observed != requested:
        raise ResponseStreamProtocolError('Response context differs from request', response_id)


def _check_tool_usage(resource, rid):
    # Billed web requests need not correspond one-to-one to output items.
    # An absent report or cache breakdown means unknown, not zero.
    if not _speech_has(resource, 'tool_usage'):
        return
    invalid = ResponseStreamProtocolError('Invalid hosted tool usage', rid)
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    value = (extra['tool_usage'] if isinstance(extra, Mapping) and 'tool_usage' in extra
             else _field(resource, 'tool_usage'))

    def fields(row, required, optional=()):
        data = _wire_fields(row, rid, 'hosted tool usage')
        if not required <= set(data) <= required.union(optional):
            raise invalid
        return data

    def count(n):
        # Raw JSON keeps Decimal until validation. Older SDKs can expose
        # integral floats in untyped extras. Never coerce bool or strings.
        if (type(n) not in (int, float, Decimal) or type(n) is Decimal and not n.is_finite()
                or not 0 <= n <= 2**53 - 1 or int(n) != n):
            raise invalid
        return int(n)

    def split(row, prefix=''):
        text, image = prefix + 'text_tokens', prefix + 'image_tokens'
        data = fields(row, {text, image})
        return count(data[text]), count(data[image])

    usage = fields(value, {'image_gen', 'web_search'})
    count(fields(usage['web_search'], {'num_requests'})['num_requests'])
    image = fields(usage['image_gen'], {'input_tokens', 'input_tokens_details', 'output_tokens', 'total_tokens'},
                   {'cached_tokens', 'cached_tokens_details', 'output_tokens_details'})
    inputs, outputs = count(image['input_tokens']), count(image['output_tokens'])
    text, images = split(image['input_tokens_details'])
    if text + images != inputs or inputs + outputs != count(image['total_tokens']):
        raise invalid
    if 'output_tokens_details' in image and sum(split(image['output_tokens_details'])) != outputs:
        raise invalid
    cached = count(image['cached_tokens']) if 'cached_tokens' in image else None
    if cached is not None and cached > inputs:
        raise invalid
    if 'cached_tokens_details' in image:
        ct, ci = split(image['cached_tokens_details'], 'cached_')
        if ct > text or ci > images or cached is not None and ct + ci != cached:
            raise invalid


def _check_usage(resource, response_id):
    """Check business tokens separately from moderation and other auxiliary work."""
    _check_tool_usage(resource, response_id)
    usage = _field(resource, 'usage')
    cache_options = any(_speech_has(resource, key)
                        for key in ('prompt_cache_options', 'prompt_cache_retention'))
    if usage is None:
        # ID/item projections can omit the whole envelope. Native resources
        # carry creation time, including incomplete responses without an end time.
        if (_field(resource, 'status') in ('completed', 'incomplete') and
                (cache_options or any(_progress_has(resource, key)
                                      for key in ('usage', 'created_at', 'completed_at')))):
            raise ResponseStreamProtocolError('Missing response usage', response_id)
        return

    inputs = _field(usage, 'input_tokens')
    outputs = _field(usage, 'output_tokens')
    total = _field(usage, 'total_tokens')
    details = _field(usage, 'input_tokens_details')
    cached = _field(details, 'cached_tokens')
    reasoning = _field(_field(usage, 'output_tokens_details'), 'reasoning_tokens')
    if (not all(_valid_sequence(n) for n in (inputs, outputs, total, cached, reasoning))
            or total != inputs + outputs or cached > inputs or reasoning > outputs):
        raise ResponseStreamProtocolError('Inconsistent response usage', response_id)
    # Older SDK wire without cache controls reports only cached_tokens.
    if cache_options or _speech_has(details, 'cache_write_tokens'):
        # Python SDK 2.x leaves this extension untyped. A wire integer
        # such as 0.0 remains a float in model_extra. Never cast strings,
        # booleans or fractions, or change the caller's resource.
        extra = None if isinstance(details, Mapping) else getattr(details, 'model_extra', None)
        if isinstance(extra, Mapping) and 'cache_write_tokens' in extra:
            written = extra['cache_write_tokens']
            if type(written) is float and written.is_integer():
                written = int(written)
        else:
            written = _field(details, 'cache_write_tokens')
        if not _valid_sequence(written) or written > inputs - cached:
            raise ResponseStreamProtocolError('Invalid response cache writes', response_id)


def _review_policy(request, response_id, *, registered=False):
    options = request.get('moderation')
    if options is None:
        # An incomplete projection cannot prove a policy was disabled.
        return False if registered or 'moderation' in request else None
    options = _supplied_fields(options, response_id, 'moderation')
    policy = options.get('policy')
    policy = {} if policy is None else _supplied_fields(policy, response_id, 'moderation policy')
    if (options.keys() - {'model', 'policy'} or not _short_text(options.get('model'), 256)
            or re.search(r'[\x00-\x20\x7f]', options['model']) or policy.keys() - {'input', 'output'}):
        raise ResponseStreamProtocolError('Invalid moderation policy', response_id)
    modes = []
    for direction in ('input', 'output'):
        rule = policy.get(direction)
        rule = {'mode': 'score'} if rule is None else _supplied_fields(rule, response_id, 'moderation rule')
        if set(rule) != {'mode'} or rule['mode'] not in ('score', 'block'):
            raise ResponseStreamProtocolError('Invalid moderation mode', response_id)
        modes.append(rule['mode'])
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
        if policy and status in ('completed', 'incomplete'):
            raise ResponseStreamProtocolError('Missing requested moderation receipt', response_id)
        return resource
    if policy is False:
        raise ResponseStreamProtocolError('Unexpected moderation receipt', response_id)
    # The 2.x SDK keeps the wire dictionary. The 3.x SDK builds typed reports.
    if hasattr(reports, 'model_dump'):
        reports = reports.model_dump(exclude_unset=True)
    if (not isinstance(reports, Mapping) or set(reports) != {'input', 'output'}
            or not all(_valid_report(r) for r in reports.values())):
        raise ResponseStreamProtocolError('Invalid moderation reports', response_id)
    models = [r['model'] for r in reports.values() if r['type'] == 'moderation_result']
    # Like cache_write_tokens, this extension has no SDK integer model.
    # Work on a private copy after the wire check, without casting flags.
    if isinstance(cost, Mapping) and len(cost) == 4:
        cost = {k: int(v) if type(v) is float and v.is_integer() else v for k, v in cost.items()}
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
                or _field(resource, 'q4t_audio') is not None or _wire_text(resource)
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


def _canonical_bytes(encoded, limit, response_id, label='audio'):
    if isinstance(encoded, str) and 0 < len(encoded) <= limit:
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            pass
        else:
            if base64.b64encode(data).decode('ascii') == encoded:
                return data
    raise ResponseStreamProtocolError('Invalid canonical ' + label + ' data', response_id)


def _matches_segment(observed, expected, *, begins, ends):
    # A caller may enter on a suffix and/or finish via a stored GET.
    if begins and ends:
        return observed == expected
    if begins:
        return expected.startswith(observed)
    if ends:
        return expected.endswith(observed)
    return observed in expected


def _pcm_window(observed, expected):
    # Native PCM chunks start at Base64 quartet boundaries. If the first
    # match is unaligned, mark group starts and search once more, even for
    # highly repetitive recordings. Both strings are canonical ASCII.
    pos = expected.find(observed)
    if pos < 0 or pos % 4 == 0:
        return pos >= 0

    def marked(value):
        data = bytearray(value, 'ascii')
        data[::4] = data[::4].translate(bytes(i | 128 for i in range(256)))
        return data
    return marked(observed) in marked(expected)


class _Speech:
    """Check only the native opt-in. A saved cursor can start inside the audio."""

    def __init__(self, suffix=False, *, requested=True, streaming=False):
        self.suffix = suffix
        self.requested = requested
        self.phase = 0
        self.data = []
        self.transcript = None
        self.pcm_bytes = 0
        self.streaming = streaming
        self.outside_text = streaming and not suffix
        self.answer_start = False
        self.answer_hash = None
        self.answer_size = 0
        self.size = 0

    def check_answer(self, text, identifier):
        # Synthesis starts after the last text byte. Even if the stream
        # stops during PCM, a GET cannot add text to the visible part.
        if self.answer_hash is None:
            return
        if self.answer_size and _short_text(text, _AUDIO_LIMIT):
            raw = text.encode()
            if (self.answer_size <= len(raw) and (not self.answer_start or self.answer_size == len(raw))
                    and hashlib.sha256(raw[-self.answer_size:]).digest() == self.answer_hash.digest()):
                return
        raise ResponseStreamProtocolError('Speech started before the answer was complete', identifier)

    def accept(self, kind, event, identifier):
        if not kind.startswith('response.audio.'):
            # A projected stream may omit the beginning of the answer.
            # Enforce every boundary we actually see on the parent message.
            if self.streaming and kind in ('response.created', 'response.queued', 'response.in_progress'):
                self.outside_text = True
            if _field(event, 'agent') is None:
                delta = kind in ('response.output_text.delta', 'response.refusal.delta')
                item = _field(event, 'item')
                parent = _field(item, 'type') == 'message' and _field(item, 'agent') is None
                part = _field(_field(event, 'part'), 'type') in ('output_text', 'refusal')
                start = (kind == 'response.content_part.added' and part
                         or kind == 'response.output_item.added' and parent)
                end = (kind in ('response.output_text.done', 'response.refusal.done')
                       or kind == 'response.content_part.done' and part
                       or kind == 'response.output_item.done' and parent)
                if self.phase and (start or delta):
                    raise ResponseStreamProtocolError('Answer changed after speech began', identifier)
                if delta:
                    self.outside_text = False
                    if self.requested is not False:
                        value = _field(event, 'delta')
                        if self.answer_hash is None:
                            self.answer_hash = hashlib.sha256()
                        if not _short_text(value, _AUDIO_LIMIT):
                            self.answer_size = _AUDIO_LIMIT + 1
                        else:
                            raw = value.encode()
                            self.answer_hash.update(raw)
                            self.answer_size += len(raw)
                elif start or end:
                    self.outside_text = True
                    if not self.phase:
                        self.answer_start = start
                        self.answer_hash = None
                        self.answer_size = 0
            if not self.phase and kind in ('response.created', 'response.in_progress',
                                            'response.output_text.delta', 'response.refusal.delta'):
                self.suffix = False
            return
        if self.outside_text:
            raise ResponseStreamProtocolError('Speech outside the open answer', identifier)
        field = kind[len('response.audio.'):]
        # AudioProgress binds speech to the final answer, never an item.
        if self.requested is False or any(_speech_has(event, k) for k in (
                'response', 'item', 'agent', 'output_index', 'item_id', 'content_index')):
            raise ResponseStreamProtocolError('Unexpected speech event or owner', identifier)
        if field.endswith('done') and _speech_has(event, 'delta'):
            raise ResponseStreamProtocolError('Unexpected speech payload on done', identifier)
        if self.suffix and not self.phase:
            self.phase = {'done': 1, 'transcript.delta': 2, 'transcript.done': 3}.get(field, 0)
        if field == 'delta' and self.phase in (0, 1):
            if self.data and self.data[-1].endswith('='):
                raise ResponseStreamProtocolError('Speech data after padding', identifier)
            value = _field(event, 'delta')
            self.pcm_bytes += len(_canonical_bytes(value, 64 * 1024, identifier))
            self.data.append(value)
            self.phase = 1
        elif field == 'done' and self.phase == 1:
            if not self.suffix and self.pcm_bytes % 2:
                raise ResponseStreamProtocolError('Incomplete speech sample', identifier)
            self.phase = 2
            return
        elif field == 'transcript.delta' and self.phase == 2:
            value = _field(event, 'delta')
            if not _short_text(value, _AUDIO_LIMIT):
                raise ResponseStreamProtocolError('Invalid speech transcript', identifier)
            self.transcript = value
            self.phase = 3
        elif field == 'transcript.done' and self.phase == 3:
            self.phase = 4
            return
        else:
            raise ResponseStreamProtocolError('Unexpected audio event order', identifier)
        self.size += len(value.encode())
        if self.size > _AUDIO_LIMIT or len(self.data) + (self.transcript is not None) > _AUDIO_LIMIT // 256:
            raise ResponseStreamProtocolError('Audio event capacity exceeded', identifier)

    def matches(self, audio, stored):
        if not self.phase:
            return stored or self.suffix
        if not stored and self.phase != 4:
            return False
        # The native writer emits one complete transcript, even on a
        # suffix read or a disconnect before transcript.done.
        if self.transcript is not None and self.transcript != audio['transcript']:
            return False
        observed = ''.join(self.data)
        if self.suffix and self.phase == 1:
            return _pcm_window(observed, audio['data'])
        return _matches_segment(observed, audio['data'], begins=not self.suffix, ends=self.phase >= 2)


def _audio(resource, identifier, speech, *, stored):
    audio = _field(resource, 'q4t_audio')
    if audio is None and _speech_has(resource, 'q4t_audio'):
        raise ResponseStreamProtocolError('Null speech receipt', identifier)
    if speech is not None and not speech.requested and not speech.phase:
        speech = None
    if speech is None and audio is None:
        return resource
    status = _field(resource, 'status')
    completed = status == 'completed'
    # CompleteAudio publishes its closing events together. A fallback
    # read can follow a transport cut anywhere in a cancelled/failed stream.
    if not completed and speech is not None and speech.phase:
        prefix = speech.phase == 1 and not speech.data[-1].endswith('=')
        if not prefix and (status == 'incomplete' or (not stored and speech.phase != 4)):
            raise ResponseStreamProtocolError('Invalid interrupted speech ending', identifier)
        answer = _speech_text(resource, identifier) if speech.answer_hash or speech.transcript else ''
        speech.check_answer(answer, identifier)
        if speech.transcript is not None and speech.transcript != answer:
            raise ResponseStreamProtocolError('Interrupted speech transcript differs from answer', identifier)
    text = _speech_text(resource, identifier) if completed else ''
    if completed and speech is not None and speech.phase:
        speech.check_answer(text, identifier)
    if not text:
        if audio is not None or (completed and speech is not None and speech.phase):
            raise ResponseStreamProtocolError('Unexpected speech without an answer', identifier)
        return resource  # Cancellation or budget exhaustion can retain partial events.
    if (not isinstance(audio, Mapping) or len(audio) != 6 or audio.get('format') != 'pcm16'
            or audio.get('sample_rate_hz') != 24000 or type(audio.get('channels')) is not int
            or audio['channels'] != 1 or audio.get('transcript') != text
            or not _short_text(text, _AUDIO_LIMIT)):
        raise ResponseStreamProtocolError('Missing or inconsistent speech receipt', identifier)
    data = _canonical_bytes(audio.get('data'), _AUDIO_LIMIT, identifier)
    if len(data) % 2 or audio.get('sha256') != hashlib.sha256(data).hexdigest():
        raise ResponseStreamProtocolError('Invalid speech samples or digest', identifier)
    if speech is not None and not speech.matches(audio, stored):
        raise ResponseStreamProtocolError('Stream differs from speech receipt', identifier)
    return resource


_TEXT_EVENTS = {'response.' + tag + '.' + action: (action, family)
                for tag, family in (('output_text', 'output_text'), ('refusal', 'refusal'),
                                    ('reasoning_text', 'reasoning_text'),
                                    ('reasoning_summary_text', 'summary_text'))
                for action in ('delta', 'done')}


_SCORE_INCLUDE = 'message.output_text.logprobs'


def _score_selectors(options, rid):
    if options is None:
        return ()
    if not isinstance(options, (list, tuple)) or not all(isinstance(k, str) for k in options):
        raise ResponseStreamProtocolError('Invalid include selectors', rid)
    return tuple(sorted(set(options)))


def _score_options(request, rid, defaults=None):
    # PromptRegistry replaces the whole field, including an explicit null.
    defaults = defaults or {}
    top = request.get('top_logprobs', defaults.get('top_logprobs'))
    if top is None:
        top = 0
    if type(top) not in (int, float) or not 0 <= top <= 20 or int(top) != top:
        raise ResponseStreamProtocolError('Invalid top_logprobs', rid)
    return int(top), _score_selectors(request.get('include', defaults.get('include')), rid)


def _prompt_scores(request, source, rid):
    """Derive score settings only from an independently retained registry version."""
    if source is None:
        return None
    ref = request.get('prompt')
    selected = _prompt_signature(ref, rid, resolved=False)
    definition = _field(source, 'definition')
    defaults = _field(definition, 'request')
    version = _field(source, 'version')
    if (not selected or not isinstance(source, Mapping) or source.get('object') != 'prompt.version'
            or source.get('id') != _field(ref, 'id') or not isinstance(version, str)
            or not re.fullmatch(r'[1-9][0-9]{0,8}', version) or selected[1] not in (None, version)
            or not isinstance(definition, Mapping) or definition.get('api', 'responses') != 'responses'
            or not isinstance(defaults, Mapping)):
        raise ResponseStreamProtocolError('Invalid registered prompt version', rid)
    top, selectors = _score_options(request, rid, defaults)
    if not _RETRIEVAL_FIELDS.issuperset(selectors):
        raise ResponseStreamProtocolError('Invalid registered prompt selectors', rid)
    return version, top, selectors


def _check_prompt_top(resource, profile, rid):
    if profile is None or not (_progress_has(resource, 'created_at') or _progress_has(resource, 'top_logprobs')):
        return
    top = _field(resource, 'top_logprobs')
    if type(top) not in (int, float) or top != profile[1]:
        raise ResponseStreamProtocolError('Response top_logprobs differs from prompt', rid)


class _Probabilities:
    """Compare visible score rows without deriving token bytes from displayed text."""

    @classmethod
    def for_request(cls, request, retrieval_include, rid, profile):
        if request is None and retrieval_include is not None:
            raise ResponseStreamProtocolError('GET projection requires the original request', rid)
        return cls(request, retrieval_include, rid, profile) if request is not None else None

    def __init__(self, request, retrieval_include, rid, profile):
        self.top, self.include = profile[1:] if profile is not None else _score_options(request, rid)
        selected = _SCORE_INCLUDE in self.include
        scored = selected or self.top > 0
        # An initial background stream subscribes via GET after prompt expansion.
        if retrieval_include is not None:
            self.visible = _SCORE_INCLUDE in _score_selectors(retrieval_include, rid) and scored
        elif request.get('background') is True and request.get('stream') is True:
            self.visible = selected
        else:
            self.visible = scored
        self.rows = {}
        self.remaining = 32 * 1024 * 1024

    def _snapshot(self, source, rid, *, full):
        values = _field(source, 'logprobs')
        if values is None and not self.visible:
            return '', ()
        if not isinstance(values, list) or (values and not self.visible):
            raise ResponseStreamProtocolError('Missing or unexpected logprobs', rid)
        pieces, octets = [], []

        def token(row):
            text, score = _field(row, 'token'), _field(row, 'logprob')
            if (not isinstance(text, str) or len(text) > self.remaining or type(score) not in (int, float)
                    or not -sys.float_info.max <= score <= 0):
                raise ResponseStreamProtocolError('Invalid token or logprob', rid)
            raw = _field(row, 'bytes')
            if full:
                if (not isinstance(raw, list) or len(raw) > self.remaining
                        or any(type(v) is not int or not 0 <= v <= 255 for v in raw)):
                    raise ResponseStreamProtocolError('Invalid probability token bytes', rid)
                octets.append(bytes(raw))
                self.remaining -= len(raw)
            elif raw is not None:
                raise ResponseStreamProtocolError('Unexpected event token bytes', rid)
            return text, float(score) if score else 0

        for row in values:
            top = _field(row, 'top_logprobs')
            if not isinstance(top, list) or len(top) > self.top:
                raise ResponseStreamProtocolError('Invalid top_logprobs candidates', rid)
            # One canonical line per sampled token. Newlines inside tokens are
            # escaped, so a suffix comparison never starts inside a candidate.
            data = token(row), [token(t) for t in top]
            line = json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n'
            try:
                self.remaining -= 64 + len(line.encode())
            except UnicodeError:
                raise ResponseStreamProtocolError('Invalid probability token encoding', rid) from None
            if self.remaining < 0:
                raise ResponseStreamProtocolError('Probability receipt capacity exceeded', rid)
            pieces.append(line)
        return ''.join(pieces), tuple(octets)

    def accept(self, index, key, source, rid):
        action = key[0]
        if action == 'open':
            return
        if action == 'close':
            for n, part in enumerate(_field(source, 'content')):
                self.accept(index, ('end', n, _field(part, 'type')), part, rid)
            return
        if key[2] != 'output_text':
            if _field(source, 'logprobs') not in (None, []):
                raise ResponseStreamProtocolError('Unexpected refusal logprobs', rid)
            return
        state = self.rows.setdefault((index, key[1]), {})
        rows = self._snapshot(source, rid, full=action in ('start', 'end'))
        if action == 'delta':
            state.setdefault('delta', []).append(rows[0])
        elif action == 'start':
            if rows[0]:
                raise ResponseStreamProtocolError('Nonempty initial logprobs', rid)
            state['start'] = True
        elif state.setdefault(action, rows) != rows:
            raise ResponseStreamProtocolError('Conflicting probability snapshots', rid)

    def check_top(self, resource, rid):
        top = _field(resource, 'top_logprobs')
        if ((top is not None or self.top) and
                (type(top) not in (int, float) or top != self.top)):
            raise ResponseStreamProtocolError('Response top_logprobs differs from request', rid)

    def verify(self, resource, rid):
        status = _field(resource, 'status')
        if status != 'completed' and not self.rows:
            # A diagnostic may omit scores. Validate any actual rows even
            # when no message events were received before the interruption.
            output = _field(resource, 'output')
            for item in output if isinstance(output, list) else ():
                content = _field(item, 'content')
                if _field(item, 'type') != 'message' or not isinstance(content, list):
                    continue
                for part in content:
                    if _field(part, 'logprobs') in (None, []):
                        continue
                    if _field(part, 'type') != 'output_text':
                        raise ResponseStreamProtocolError('Unexpected non-text logprobs', rid)
                    self.check_top(resource, rid)
                    self._snapshot(part, rid, full=True)
            return
        self.check_top(resource, rid)
        output = _field(resource, 'output')
        if not isinstance(output, list):
            if self.visible:
                raise ResponseStreamProtocolError('Missing probability output', rid)
            return
        for index, item in enumerate(output):
            if _field(item, 'type') != 'message':
                continue
            parts = _field(item, 'content')
            if not isinstance(parts, list):
                if self.visible:
                    raise ResponseStreamProtocolError('Invalid probability message', rid)
                continue
            for n, part in enumerate(parts):
                if _field(part, 'type') != 'output_text':
                    if _field(part, 'logprobs') not in (None, []):
                        raise ResponseStreamProtocolError('Unexpected non-text logprobs', rid)
                    continue
                rows = self._snapshot(part, rid, full=True)
                text = _field(part, 'text')
                if self.visible and (not isinstance(text, str) or bool(text) != bool(rows[0])):
                    raise ResponseStreamProtocolError('Logprobs do not match visible content', rid)
                state = self.rows.get((index, n), {})
                if (('end' in state and state['end'] != rows)
                        or ('done' in state and state['done'][0] != rows[0])
                        or ('delta' in state and not _matches_segment(
                            '\n' + ''.join(state['delta']), '\n' + rows[0],
                            begins='start' in state, ends='done' in state))):
                    raise ResponseStreamProtocolError('Stream differs from terminal logprobs', rid)


class _OutputText:
    """One contiguous interval of deltas and citations in an output_text part."""

    def __init__(self):
        self.fragments = []
        self.characters = 0
        self.references = []

    def append(self, key, value):
        if key[0] == 'delta':
            self.fragments.append(value)
            self.characters += len(value)
        else:
            self.references.append((key[3], value, self.characters))

    def matches(self, text, annotations, *, begins, ends):
        seen = ''.join(self.fragments)
        if not _matches_segment(seen, text, begins=begins, ends=ends):
            return False
        if not annotations:
            return not self.references
        # A cursor may omit earlier citations. A stored GET may supply the
        # unseen tail. Only the visible interval must be contiguous in both.
        first = self.references[0][0] if self.references else (len(annotations) if ends else 0)
        stop = first + len(self.references)
        if (begins and first) or stop > len(annotations) or (ends and stop != len(annotations)):
            return False
        # If both ends are missing, the last matching occurrence allows the
        # largest possible prefix. Every citation must fit even that bound.
        prefix = 0 if begins else text.rfind(seen)
        if any(annotations[i][3] > prefix for i in range(first)):
            return False
        return all(number == i and ref == annotations[i] and ref[3] <= prefix + length
                   for i, (number, ref, length) in enumerate(self.references, first))


_SANDBOX_ROOT = 'sandbox:/mnt/data/'
_SANDBOX_DELIMITERS = ")>\x60\"' \t\r\n"


def _check_sandbox_links(text, annotations, rid):
    """Bind q4t's container annotations to complete, once-decoded sandbox URLs."""
    paths, files = {}, {}
    last = 0
    for kind, identity, start, end in annotations:
        if kind != 'container_file_citation':
            continue
        # The producer emits these links in text order. Bound work even for
        # overlapping spans or a very long text containing many references.
        if (start < last or not text.startswith(_SANDBOX_ROOT, start, end)
                or end - start > len(_SANDBOX_ROOT) + 3 * 1024
                or (end < len(text) and text[end] not in _SANDBOX_DELIMITERS)):
            raise ResponseStreamProtocolError('Invalid sandbox citation span', rid)
        last = end
        raw = text[start + len(_SANDBOX_ROOT):end]
        if any(c in raw for c in _SANDBOX_DELIMITERS) or re.search(r'%(?![0-9A-Fa-f]{2})', raw):
            raise ResponseStreamProtocolError('Invalid sandbox citation URL', rid)
        try:
            path = urllib.parse.unquote(raw, errors='strict')
        except UnicodeError:
            raise ResponseStreamProtocolError('Invalid sandbox citation encoding', rid) from None
        parts = path.split('/')
        if (len(path.encode()) > 1024 or re.search(r'[\\:\x00-\x1f\x7f]', path)
                or any(p in ('', '.', '..') for p in parts) or parts[-1] != identity[2]
                or paths.setdefault(path, identity) != identity or files.setdefault(identity[:2], path) != path):
            raise ResponseStreamProtocolError('Container file differs from sandbox URL', rid)


def _shell_source(item):
    env = _field(item, 'environment')
    caller = _field(item, 'caller')
    parent = _field(caller, 'caller_id') if _field(caller, 'type') == 'program' else None
    owner = _field(env, 'container_id') if _field(env, 'type') == 'container_reference' else None
    return parent, owner


def _shell_limit(n):
    return n is None or (type(n) in (int, float) and 0 <= n <= 2**31 - 1 and int(n) == n)


def _shell_contract(item):
    # Freeze only the constraints needed for a result, never the command text.
    parent, owner = _shell_source(item)
    action = _field(item, 'action')
    commands = _field(action, 'commands')
    limit, timeout = _field(action, 'max_output_length'), _field(action, 'timeout_ms')
    if (not _short_text(owner, 1024) or not isinstance(commands, (tuple, list))
            or not 1 <= len(commands) <= 64 or _field(item, 'status') not in (None, 'completed')
            or not all(c == '' or _short_text(c, 65536) for c in commands)
            or not _shell_limit(limit) or not _shell_limit(timeout)):
        return None
    return parent, owner, len(commands), limit, timeout is not None


def _shell_workspace(workspaces, parent, owner, rid):
    # A program uses a single sealed environment even after a result is consumed.
    if parent is not None and (not _short_text(parent, 256) or workspaces.setdefault(parent, owner) != owner):
        raise ResponseStreamProtocolError('Program shell workspace changed', rid)


def _shell_environment(catalog, parent, owner, rid):
    if catalog.shell_env is None:
        return
    local, container = catalog.shell_env
    if catalog.registered_context and not local:
        if not _application_id(owner) or not owner.startswith('cntr_'):
            raise ResponseStreamProtocolError('Invalid shell container', rid)
        # Direct calls share a container per turn. Program workspaces have
        # their own lifetime and are checked by _shell_workspace.
        if parent is None and container is None:
            if catalog.shell_container is None:
                catalog.shell_container = owner
            container = catalog.shell_container
    if (local != (owner is None) or (container is not None and container != owner)
            or (parent is not None and 'programmatic' not in catalog.actions['shell'])):
        raise ResponseStreamProtocolError('Shell environment differs from request', rid)


def _shell_result(item, source, rid, *, historical=False, partial=False):
    parent, _ = _shell_source(item)
    if source is None or source[0] != parent:
        raise ResponseStreamProtocolError('Invalid hosted shell pairing', rid)
    _, _, count, limit, timed = source
    rows = _field(item, 'output')
    if historical:
        # An input result may omit its status or nullable budget.
        if _field(item, 'status') not in (None, 'completed'):
            raise ResponseStreamProtocolError('Uncommitted program shell result', rid)
        if _progress_has(item, 'max_output_length'):
            _shell_output(item, rid)
        else:
            _shell_output(dict(output=rows, status='completed', max_output_length=limit), rid)
    if (len(rows) > count or (not partial and len(rows) != count)
            or ((not historical or _progress_has(item, 'max_output_length'))
                and _field(item, 'max_output_length') != limit)
            or (not timed and any(_field(_field(r, 'outcome'), 'type') == 'timeout' for r in rows))):
        raise ResponseStreamProtocolError('Shell output conflicts with command', rid)


class _ShellHistory:
    """Track only what an ordered, possibly partial input proves."""

    def __init__(self, items, opaque_prefix, rid):
        self.workspaces = {}
        self.calls, self.pending = {}, {}
        self.other, self.visible = set(), set()
        if not isinstance(items, (list, tuple)):
            return
        declared = {_field(t, 'call_id') for t in items if _field(t, 'type') == 'program'
                    and isinstance(_field(t, 'call_id'), str)}
        opened, ended, parents = set(), set(), {}
        for index, item in enumerate(items):
            if _opaque_tools(item, index):
                # A gap can contain a result or an extra child for prior
                # programs, never a child of a program declared later.
                opaque_prefix = True
                self.visible.clear()
                self.pending.clear()
                continue
            kind, call = _field(item, 'type'), _field(item, 'call_id')
            if not isinstance(call, str):
                if kind in ('shell_call', 'shell_call_output'):
                    raise ResponseStreamProtocolError('Missing historical shell identity', rid)
                continue
            if kind == 'program':
                self.visible.add(call)
                opened.add(call)
            elif kind == 'program_output':
                ended.add(call)
            elif kind in ('shell_call', 'shell_call_output'):
                parent, owner = _shell_source(item)
                if (not _short_text(call, 256) or
                        (_field(_field(item, 'caller'), 'type') == 'program' and
                         (not _short_text(parent, 256) or parent in ended or
                          (parent not in opened and (parent in declared or not opaque_prefix))))):
                    raise ResponseStreamProtocolError('Invalid historical shell identity', rid)
                if kind == 'shell_call':
                    if call in self.calls:
                        raise ResponseStreamProtocolError('Repeated historical shell call', rid)
                    # ProgramShellEnvironment resolves even an automatic
                    # declaration. Only a direct archive can omit the field.
                    env = _field(item, 'environment')
                    if parent is not None:
                        fields = _supplied_fields(env, rid, 'program shell environment')
                        if fields != {'type': 'local'} and (not _short_text(owner, 1024)
                                or set(fields) != {'type', 'container_id'}):
                            raise ResponseStreamProtocolError('Invalid program shell environment', rid)
                    _shell_workspace(self.workspaces, parent, owner, rid)
                    source = _shell_contract(item)
                    if _field(env, 'type') == 'container_reference' and not source:
                        raise ResponseStreamProtocolError('Invalid historical shell contract', rid)
                    parents[call] = parent  # Visible local calls have no hosted budget.
                    self.calls[call] = source
                    if source and parent:
                        self.pending[call] = parent
                    continue
                if call in self.calls:
                    if call not in parents or parents.pop(call) != parent:
                        raise ResponseStreamProtocolError('Invalid historical shell result', rid)
                    if self.calls[call] is not None:
                        _shell_result(item, self.calls[call], rid, historical=True)
                elif not opaque_prefix or parent in self.visible:
                    raise ResponseStreamProtocolError('Missing historical shell call', rid)
                self.calls[call] = None
                self.pending.pop(call, None)
            else:
                self.other.add(call)


def _check_shell_pairs(output, catalog, declared, rid, interrupted, events):
    history = catalog.shells
    if not history.pending and not any(_field(t, 'type') in ('shell_call', 'shell_call_output') for t in output):
        return
    current, consumed = {}, set()
    workspaces = history.workspaces.copy()
    ended = set(catalog.ended_programs)
    pending = {}
    for call, parent in history.pending.items():
        pending.setdefault(parent, set()).add(call)
    reserved = history.other | catalog.prior_programs | ended | declared
    # Only programs declared in this response are known to use this
    # turn's automatic shell declaration. A prior program may be sealed.
    automatic = catalog.registered_context and catalog.shell_env == (False, None)
    assigned = set()
    for item in output:
        kind, call = _field(item, 'type'), _field(item, 'call_id')
        if automatic and kind == 'program' and isinstance(call, str):
            program = _field(item, 'id')
            if not _application_id(program):
                raise ResponseStreamProtocolError('Invalid shell program ID', rid)
            # ProgramShellEnvironment binds the workspace to the item ID.
            workspace = 'cntr_' + hashlib.sha256((program + '/shell').encode()).hexdigest()[:32]
            _shell_workspace(workspaces, call, workspace, rid)
            assigned.add(workspace)
        if kind not in ('shell_call', 'shell_call_output') and isinstance(call, str):
            reserved.add(call)
        parent, _ = _shell_source(item)
        if isinstance(parent, str):
            reserved.add(parent)
    for index, item in enumerate(output):
        kind, call = _field(item, 'type'), _field(item, 'call_id')
        if kind == 'program_output' and isinstance(call, str):
            if _field(item, 'status') == 'completed' and pending.get(call):
                raise ResponseStreamProtocolError('Program completed before shell result', rid)
            ended.add(call)
        if kind not in ('shell_call', 'shell_call_output'):
            continue
        partial = interrupted and _field(item, 'status') == 'incomplete'
        if not partial and _field(item, 'status') != 'completed':
            raise ResponseStreamProtocolError('Invalid hosted shell pairing', rid)
        if not _short_text(call, 256) or call in consumed or call in reserved:
            raise ResponseStreamProtocolError('Invalid hosted shell pairing', rid)
        if kind == 'shell_call':
            if call in current or call in history.calls:
                raise ResponseStreamProtocolError('Duplicate hosted shell call', rid)
            if partial:
                current[call] = None  # A proposal cannot authorize a result.
                continue
            parent, owner = _shell_source(item)
            if parent is None and isinstance(owner, str) and owner in assigned:
                raise ResponseStreamProtocolError('Direct call used a program workspace', rid)
            _shell_workspace(workspaces, parent, owner, rid)
            _shell_environment(catalog, parent, owner, rid)
            current[call] = _shell_contract(item)
            if parent and owner:
                pending.setdefault(parent, set()).add(call)
            continue
        consumed.add(call)
        parent, _ = _shell_source(item)
        if parent in ended:
            raise ResponseStreamProtocolError('Shell result after program end', rid)
        if parent in history.other or parent in history.calls:
            raise ResponseStreamProtocolError('Invalid hosted shell parent', rid)
        if call in current:
            source = current.pop(call)
        else:
            # Only ExecuteProgramShell can resume without republishing its
            # dispatch. A new or already ended parent cannot own such a result.
            if not parent or parent in declared:
                raise ResponseStreamProtocolError('Missing hosted shell call', rid)
            if call not in history.calls and not catalog.closed and parent not in history.visible:
                # A hidden dispatch must still be possible in the known workspace.
                if parent in workspaces:
                    if workspaces[parent] is None:
                        raise ResponseStreamProtocolError('Unexpected hosted shell result', rid)
                    _shell_environment(catalog, parent, workspaces[parent], rid)
                elif catalog.shell_env and (catalog.shell_env[0] or 'programmatic' not in catalog.actions['shell']):
                    raise ResponseStreamProtocolError('Unexpected hosted shell result', rid)
                continue  # Unavailable prior turn, e.g. previous_response_id.
            source = history.calls.get(call)
            if source is not None:
                _shell_environment(catalog, parent, source[1], rid)
        _shell_result(item, source, rid, partial=partial)
        if partial:
            phases = events.get(index, {}).get('phases')
            if phases and phases[-1]['index'] >= source[2]:
                raise ResponseStreamProtocolError('Unexpected unfinished shell command', rid)
            continue  # An interrupted result cannot settle its parent.
        if parent in pending:
            pending[parent].discard(call)
    if not interrupted and any(current.values()):
        raise ResponseStreamProtocolError('Missing hosted result', rid)


def _check_container_owners(resource, rid, history):
    output = _field(resource, 'output')
    if not isinstance(output, list) or _field(resource, 'status') not in ('completed', 'incomplete'):
        return
    shells = {k: v[:2] if v else (None, None) for k, v in history.items()}
    owners = set()
    programs = set()
    projected = {}
    unknown = set()
    slots = 0
    for item in output:
        kind = _field(item, 'type')
        call = _field(item, 'call_id')
        if kind == 'program' and isinstance(call, str):
            programs.add(call)
        elif kind == 'shell_call' and isinstance(call, str):
            shells[call] = _shell_source(item)
        elif kind == 'shell_call_output' and isinstance(call, str) and _field(item, 'status') == 'completed':
            caller = _field(item, 'caller')
            parent = _field(caller, 'caller_id') if _field(caller, 'type') == 'program' else None
            expected, owner = shells.get(call, (None, None))
            if isinstance(owner, str) and expected == parent:
                owners.add(owner)
            elif call not in shells and _short_text(parent, 256) and parent not in programs:
                projected.setdefault(parent, set()).add(call)
        elif kind == 'program_output' and isinstance(call, str) and _field(item, 'status') == 'completed':
            # A GET without the original shell call cannot identify its
            # container. Each recovered result can explain at most one owner.
            slots += len(projected.pop(call, ()))
        elif kind == 'code_interpreter_call' and _field(item, 'status') in ('completed', 'failed'):
            owner = _field(item, 'container_id')
            if isinstance(owner, str):
                owners.add(owner)
        elif kind == 'message':
            parts = _field(item, 'content')
            for part in parts if isinstance(parts, list) else ():
                refs = _field(part, 'annotations')
                for ref in refs if isinstance(refs, list) else ():
                    if _field(ref, 'type') == 'container_file_citation':
                        owner = _field(ref, 'container_id')
                        if owner not in owners:
                            unknown.add(owner)
                            if len(unknown) > slots:
                                raise ResponseStreamProtocolError('Unmatched container citation owner', rid)


_Supplement = namedtuple('_Supplement', 'tag identifier digest done running')


class _Messages:
    """Compare received message and reasoning intervals with their terminal parts."""

    def __init__(self, suffix, probabilities=None, include=None, retrieval_include=None):
        self.probabilities = probabilities
        self.suffix = suffix
        selector = 'reasoning.encrypted_content'
        self.sealed = (selector in (include or ())
                       and (retrieval_include is None or selector in retrieval_include))
        self.rows = {}
        self.size = 0
        self.phases = {}
        self.other = {}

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

    def _speaker(self, value, rid):
        name = _agent_owner(value, rid)
        return None if name is None else self._value(name, rid)

    def remember_output(self, index, item, rid, event, projection):
        running = _field(event, 'type') == 'response.compaction.compacting'
        if not running and not _other_output(item, rid):
            return self.remember_phase(index, item, rid, event)
        done = _field(event, 'type') == 'response.output_item.done'
        tag = 'compaction' if running else _field(item, 'type')
        identifier = _field(event, 'item_id') if running else _field(item, 'id')
        if not _valid_sequence(index) or index >= 512 or not _short_text(identifier, 1024):
            raise ResponseStreamProtocolError('Invalid supplemental output event', rid)
        prior = self.other.get(index)
        if prior and (prior.done or prior.tag != tag or prior.identifier != identifier or
                      (not running and not done) or (running and prior.running)):
            raise ResponseStreamProtocolError('Invalid supplemental output event', rid)
        # Compaction is progressive. Other supplemental results and approvals
        # are already complete when added, including the action they settle.
        view = None if running else _output_view(item, rid)
        # A finished result must carry its payload. Leave unfinished notices
        # eligible for recovery, but reject visible conflicts before EOF.
        if tag in ('function_call_output', 'custom_tool_call_output', 'computer_call_output'):
            present = 'output' in view
            if not present and (done or view.get('status') == 'completed'):
                raise ResponseStreamProtocolError('Missing tool result output', rid)
            if present and tag == 'computer_call_output':
                _check_returned_screenshot(view['output'], projection, rid)
            elif present:
                _check_result_content(view['output'], tag, rid, strict=True)
        if tag == 'compaction':
            if running:
                valid = prior is not None or self.suffix
            elif done:
                valid = prior.running if prior else self.suffix or isinstance(self, _ProjectedAnnotations)
                valid = (valid and isinstance(view.get('encrypted_content'), str)
                         and view['encrypted_content'] and 'status' not in view)
            else:
                valid = view == dict(type=tag, id=identifier, encrypted_content='')
            if not valid:
                raise ResponseStreamProtocolError('Invalid compaction event', rid)
        digest = (None if tag == 'compaction' and not done else
                  _json_digest(view, rid, 'output item'))
        if prior and prior.digest and prior.digest != digest:
            raise ResponseStreamProtocolError('Supplemental output changed in stream', rid)
        self.other[index] = _Supplement(tag, identifier, digest, done, running)
        return True

    def remember_phase(self, index, item, rid, event=None):
        if _field(item, 'type') != 'message':
            return False
        phase = _message_phase(item, rid)
        outer, nested = self._speaker(event, rid), self._speaker(item, rid)
        if outer and nested and outer != nested:
            raise ResponseStreamProtocolError('Message agent differs from event', rid)
        speaker = nested or outer
        if phase is None and speaker is None:
            return False
        identifier = _field(item, 'id')
        if not _valid_sequence(index) or index >= 512 or not _short_text(identifier, 1024):
            raise ResponseStreamProtocolError('Invalid phased message identity', rid)
        previous = self.phases.get(index)
        if previous and (previous[:2] != (identifier, speaker) or
                         (previous[2] and phase and previous[2] != phase)):
            raise ResponseStreamProtocolError('Message phase or owner changed in stream', rid)
        self.phases[index] = (identifier, speaker, phase or (previous and previous[2]))
        return True

    def verify_phases(self, output, rid, *, complete):
        if complete and not self.suffix and not isinstance(self, _ProjectedAnnotations) and isinstance(output, list):
            if any(_field(item, 'type') == 'compaction' and i not in self.other for i, item in enumerate(output)):
                raise ResponseStreamProtocolError('Missing compaction event', rid)
        for index, (tag, identifier, digest, done, _) in self.other.items():
            item = output[index] if isinstance(output, list) and index < len(output) else None
            if (_field(item, 'type') != tag or _field(item, 'id') != identifier or (complete and not done) or
                    (digest and _json_digest(_output_view(item, rid), rid, 'output item') != digest)):
                raise ResponseStreamProtocolError('Supplemental output changed at terminal', rid)
        for index, expected in self.phases.items():
            item = output[index] if isinstance(output, list) and index < len(output) else None
            if (_field(item, 'type') != 'message' or
                    (_field(item, 'id'), self._speaker(item, rid)) != expected[:2] or
                    (expected[2] and _field(item, 'phase') != expected[2])):
                raise ResponseStreamProtocolError('Message phase or owner changed at terminal', rid)

    def _annotation(self, ref, rid, limit=None):
        kind = _field(ref, 'type')
        if kind == 'url_citation':
            fields = ('url', 'title')
        elif kind == 'container_file_citation':
            fields = ('container_id', 'file_id', 'filename')
        elif kind in ('file_citation', 'file_path'):
            fields = ('file_id', 'filename') if kind == 'file_citation' else ('file_id',)
        else:
            raise ResponseStreamProtocolError('Invalid text annotation type', rid)
        names = tuple(self._value(_field(ref, k), rid) for k in fields)
        if any(not s and k != 'title' for k, s in zip(fields, names)):
            raise ResponseStreamProtocolError('Missing annotation identity', rid)
        if kind == 'container_file_citation':
            if (not all(re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key) for key in names[:2])
                    or names[2] in ('.', '..') or len(names[2].encode()) > 1024
                    or re.search(r'[\\:/\x00-\x1f\x7f]', names[2])):
                raise ResponseStreamProtocolError('Invalid container file identity', rid)
        if kind == 'url_citation':
            url = names[0]
            if (len(url.encode()) > 8192 or not re.match(r'[A-Za-z][A-Za-z0-9+.-]*:', url)
                    or re.search(r'[\x00-\x20\x7f]', url)):
                raise ResponseStreamProtocolError('Invalid citation URI', rid)
        if kind in ('file_citation', 'file_path'):
            start, end = None, _field(ref, 'index')
        else:
            start, end = _field(ref, 'start_index'), _field(ref, 'end_index')
            if not _valid_sequence(start):
                raise ResponseStreamProtocolError('Invalid annotation start', rid)
        if (not _valid_sequence(end) or (start is not None and start >= end)
                or (limit is not None and end > limit)):
            raise ResponseStreamProtocolError('Invalid annotation range', rid)
        return kind, names, start, end

    def _annotations(self, part, text, rid):
        refs = _field(part, 'annotations')
        if refs is None:
            return ()
        if not isinstance(refs, list) or (refs and _field(part, 'type') != 'output_text'):
            raise ResponseStreamProtocolError('Invalid text annotations', rid)
        annotations = tuple(self._annotation(ref, rid, len(text)) for ref in refs)
        if annotations:
            _check_sandbox_links(text, annotations, rid)
        return annotations

    def _content(self, item, rid):
        parts = _field(item, 'content')
        if _field(item, 'role') != 'assistant' or not isinstance(parts, list):
            raise ResponseStreamProtocolError('Invalid message snapshot', rid)
        values = []
        for part in parts:
            family = _field(part, 'type')
            if family not in ('output_text', 'refusal') or (family == 'output_text' and _refusal_marker(part)):
                raise ResponseStreamProtocolError('Unexpected message part', rid)
            key = 'text' if family == 'output_text' else 'refusal'
            text = self._value(_field(part, key), rid)
            values.append((family, text, self._annotations(part, text, rid)))
        return tuple(values)

    def _snapshot(self, item, rid):
        if _field(item, 'type') == 'message':
            return 'message', _field(item, 'status'), None, self._content(item, rid)
        # Native summaries can have no content array. SDKs may insert None.
        parts = []
        for field, family in (('content', 'reasoning_text'), ('summary', 'summary_text')):
            values = _field(item, field)
            if field == 'content' and values is None:
                continue
            if not isinstance(values, list):
                raise ResponseStreamProtocolError('Invalid reasoning snapshot', rid)
            for part in values:
                if _field(part, 'type') != family:
                    raise ResponseStreamProtocolError('Invalid reasoning part', rid)
                parts.append((family, self._value(_field(part, 'text'), rid), ()))
        opaque = _field(item, 'encrypted_content')
        if opaque is not None and not self._value(opaque, rid):
            raise ResponseStreamProtocolError('Empty encrypted reasoning', rid)
        return 'reasoning', _field(item, 'status'), opaque, tuple(parts)

    def accept(self, kind, event, rid):
        item, part = _field(event, 'item'), _field(event, 'part')
        if (kind in ('response.content_part.added', 'response.content_part.done')
                and _refusal_marker(part) and _field(part, 'type') != 'refusal'):
            raise ResponseStreamProtocolError('Invalid refusal part type', rid)
        if kind in ('response.output_item.added', 'response.output_item.done'):
            item_type = _field(item, 'type')
            if item_type not in ('message', 'reasoning'):
                return False
            identifier = _field(item, 'id')
            key = ('open' if kind.endswith('.added') else 'close',)
            source = item
            value = self._snapshot(item, rid)
        elif kind == 'response.output_text.annotation.added':
            identifier = _field(event, 'item_id')
            position, number = _field(event, 'content_index'), _field(event, 'annotation_index')
            if not _valid_sequence(position) or not _valid_sequence(number):
                raise ResponseStreamProtocolError('Invalid annotation position', rid)
            key = ('annotation', position, 'output_text', number)
            value = self._annotation(_field(event, 'annotation'), rid)
            item_type = 'message'
        else:
            if kind in _TEXT_EVENTS:
                action, family = _TEXT_EVENTS[kind]
                source = event
            elif (kind in ('response.content_part.added', 'response.content_part.done')
                  and _field(part, 'type') in ('output_text', 'refusal', 'reasoning_text')):
                action = 'start' if kind.endswith('.added') else 'end'
                family, source = _field(part, 'type'), part
            elif kind in ('response.reasoning_summary_part.added', 'response.reasoning_summary_part.done'):
                if _field(part, 'type') != 'summary_text':
                    raise ResponseStreamProtocolError('Invalid reasoning summary part', rid)
                action = 'start' if kind.endswith('.added') else 'end'
                family, source = 'summary_text', part
            else:
                return False
            item_type = 'message' if family in ('output_text', 'refusal') else 'reasoning'
            identifier = _field(event, 'item_id')
            position = _field(event, 'summary_index' if family == 'summary_text' else 'content_index')
            if not _valid_sequence(position):
                raise ResponseStreamProtocolError('Invalid content position', rid)
            key = (action, position, family)
            field = 'delta' if action == 'delta' else 'refusal' if family == 'refusal' else 'text'
            value = self._value(_field(source, field), rid)
            if action in ('start', 'end'):
                value = value, self._annotations(source, value, rid)
                if action == 'end' and family == 'summary_text':
                    value += (_field(event, 'status'),)
        index = _field(event, 'output_index')
        if not _valid_sequence(index) or index >= 512 or not _short_text(identifier, 1024):
            raise ResponseStreamProtocolError('Invalid message position or ID', rid)
        self._value(identifier, rid)  # Also bound snapshots with empty content.
        speaker = self._speaker(event, rid)
        if key[0] in ('open', 'close') and self._speaker(item, rid) != speaker:
            raise ResponseStreamProtocolError('Message agent differs from event', rid)
        owner, events = self.rows.setdefault(index, ((identifier, speaker), []))
        if owner != (identifier, speaker):
            raise ResponseStreamProtocolError('Message ID or agent changed in stream', rid)
        if item_type == 'message' and key[0] != 'annotation' and self.probabilities is not None:
            self.probabilities.accept(index, key, source, rid)
        if key[0] in ('delta', 'annotation') and key[2] == 'output_text':
            group = ('body', key[1], 'output_text')
            if not events or events[-1][0] != group:
                events.append((group, _OutputText()))
            events[-1][1].append(key, value)
        elif key[0] == 'delta':
            if not events or events[-1][0] != key:
                events.append((key, []))
            events[-1][1].append(value)
        else:
            events.append((key, value))
        return True

    def verify(self, resource, rid, *, stored):
        state = _field(resource, 'status')
        # Fail() leaves open parts without done events. A cancelled lookup
        # can also stop mid-item. Both must preserve the observed interval.
        interrupted = bool(self.rows) and (state == 'failed' or (stored and state == 'cancelled'))
        partial = interrupted or state == 'incomplete'
        if not partial and state != 'completed':
            return
        # Older notifications can stop mid-part. Native budget exhaustion
        # closes every visible text item before publishing the terminal.
        native = _progress_has(resource, 'created_at')
        prefix = stored or interrupted or (partial and not native)
        if partial and prefix and not self.rows:
            return _ProjectedAnnotations(False).verify(resource, rid, stored=stored)
        output = _field(resource, 'output')
        if not isinstance(output, list):
            raise ResponseStreamProtocolError('Missing message output', rid)
        seen, matched = set(), set()
        for index, item in enumerate(output):
            item_type = _field(item, 'type')
            if item_type not in ('message', 'reasoning'):
                continue
            # Older item projections can contain a type-only marker.
            if (item_type == 'reasoning' and not _progress_has(resource, 'created_at')
                    and not any(_progress_has(item, k) for k in
                                ('id', 'content', 'summary', 'status', 'encrypted_content'))):
                continue
            identifier = _field(item, 'id')
            if not _short_text(identifier, 1024) or identifier in seen:
                raise ResponseStreamProtocolError('Invalid or repeated message ID', rid)
            seen.add(identifier)
            snapshot = self._snapshot(item, rid)
            _, status, opaque, parts = snapshot
            initial = 'in_progress' if status is not None else None
            if interrupted:
                projected = state == 'failed' and not native and not _progress_has(item, 'status')
                if not projected and status not in ('in_progress', 'incomplete', 'completed'):
                    raise ResponseStreamProtocolError(f'Invalid {state} item status', rid)
            elif item_type == 'reasoning':
                if not parts or status not in (('completed', 'incomplete') if partial else ('completed',)):
                    raise ResponseStreamProtocolError('Invalid terminal reasoning', rid)
                if not partial and self.sealed != (opaque is not None):
                    raise ResponseStreamProtocolError('Unexpected reasoning projection', rid)
            owner = (identifier, self._speaker(item, rid))
            if index not in self.rows and (self.suffix or prefix):
                continue
            if index not in self.rows or self.rows[index][0] != owner:
                raise ResponseStreamProtocolError('Missing or different message', rid)
            matched.add(index)
            events = self.rows[index][1]
            expected = [(('open',), (item_type, initial, None, ()))]
            positions = [0, 0]  # content_index and summary_index advance independently.
            for family, value, annotations in parts:
                slot = int(family == 'summary_text')
                n = positions[slot]
                positions[slot] += 1
                expected.append((('start', n, family), ('', ())))
                if family == 'output_text' and (value or annotations):
                    expected.append((('body', n, family), (value, annotations)))
                elif value:
                    expected.append((('delta', n, family), value))
                final = (value, annotations)
                if family == 'summary_text':
                    final += ('incomplete' if status == 'incomplete' else None,)
                expected.extend(((('done', n, family), value), (('end', n, family), final)))
            expected.append((('close',), snapshot))
            offset = next((i for i, (key, _) in enumerate(expected) if key == events[0][0]), -1)
            end = offset + len(events)
            if (offset < 0 or (offset and not self.suffix) or end > len(expected)
                    or (not prefix and end != len(expected))):
                raise ResponseStreamProtocolError('Missing or extra message event', rid)
            for i, (key, value) in enumerate(events):
                wanted, text = expected[offset + i]
                if key != wanted:
                    raise ResponseStreamProtocolError('Unexpected message event or position', rid)
                if key[0] == 'body':
                    if value.matches(*text, begins=i != 0, ends=i + 1 < len(events)):
                        continue
                elif key[0] == 'delta':
                    if _matches_segment(''.join(value), text, begins=i != 0, ends=i + 1 < len(events)):
                        continue
                elif value == text:
                    continue
                raise ResponseStreamProtocolError('Stream differs from message text', rid)
        if matched != self.rows.keys():
            raise ResponseStreamProtocolError('Message missing from terminal', rid)


class _ProjectedAnnotations(_Messages):
    """Bind visible citations and refusals without requiring complete text."""

    def __init__(self, suffix):
        super().__init__(suffix)
        self.refusals = {}

    def _remember_refusal(self, index, position, owner, rid):
        if (not _valid_sequence(index) or index >= 512 or not _valid_sequence(position)
                or not _short_text(owner, 1024)):
            # An unpositioned diagnostic must never authorize a tool.
            self.refusals[None] = None
            return
        speaker = self.phases.get(index, (None, None))[1]
        value = self._value(owner, rid), speaker
        if self.refusals.setdefault((index, position), value) != value:
            self.refusals[None] = None

    def _parts(self, parts, rid):
        if isinstance(parts, list):
            for n, part in enumerate(parts):
                refs = _field(part, 'annotations')
                if refs is None or refs == []:
                    continue
                text = self._value(_field(part, 'text'), rid)
                yield n, self._annotations(part, text, rid)

    def accept(self, kind, event, rid):
        index = _field(event, 'output_index')
        position = _field(event, 'content_index')
        owner = _field(event, 'item_id')
        if (_field(event, 'agent') is not None and
                kind.startswith(('response.output_text.', 'response.refusal.', 'response.content_part.'))):
            self.remember_phase(index, dict(type='message', id=owner), rid, event)
        if kind in ('response.refusal.delta', 'response.refusal.done'):
            self._remember_refusal(index, position, owner, rid)
            return True
        if kind == 'response.output_text.annotation.added':
            number = _field(event, 'annotation_index')
            ref = self._annotation(_field(event, 'annotation'), rid)
            pairs = [(position, number, ref)]
        elif kind in ('response.content_part.added', 'response.content_part.done'):
            if _refusal_marker(_field(event, 'part')):
                self._remember_refusal(index, position, owner, rid)
            pairs = ((position, n, ref) for _, refs in self._parts([_field(event, 'part')], rid)
                     for n, ref in enumerate(refs))
        elif kind in ('response.output_item.added', 'response.output_item.done'):
            item = _field(event, 'item')
            if _field(item, 'type') != 'message':
                return False
            owner = _field(item, 'id')
            content = _field(item, 'content')
            if isinstance(content, list):
                for p, part in enumerate(content):
                    if _refusal_marker(part):
                        self._remember_refusal(index, p, owner, rid)
            pairs = ((p, n, ref) for p, refs in self._parts(_field(item, 'content'), rid)
                     for n, ref in enumerate(refs))
        else:
            return bool(self.phases)
        for part, number, ref in pairs:
            if (not _valid_sequence(index) or index >= 512 or not _valid_sequence(part)
                    or not _valid_sequence(number) or not _short_text(owner, 1024)):
                raise ResponseStreamProtocolError('Invalid projected citation position', rid)
            key = (index, part, number)
            # Older projections omit the speaker. Never forget an explicit one.
            speaker = self._speaker(event, rid)
            if kind in ('response.output_item.added', 'response.output_item.done'):
                nested = self._speaker(item, rid)
                if nested and speaker and nested != speaker:
                    raise ResponseStreamProtocolError('Conflicting citation speakers', rid)
                speaker = nested or speaker
            value = (self._value(owner, rid), ref)
            previous, known = self.rows.get(key, (value, None))
            if previous != value or (known and speaker and known != speaker):
                raise ResponseStreamProtocolError('Conflicting projected citations', rid)
            self.rows[key] = value, known or speaker
        return bool(self.rows or self.phases or self.refusals)

    def verify(self, resource, rid, *, stored):
        if _field(resource, 'status') not in ('completed', 'incomplete') and not self.rows:
            return
        output = _field(resource, 'output')
        matched = 0
        items = output if isinstance(output, list) else ()
        handoff = _field(resource, 'status') == 'completed' and any(_awaits_client(item) for item in items)
        if handoff:
            if None in self.refusals:
                raise ResponseStreamProtocolError('Unbound projected refusal', rid)
            for (index, position), (owner, speaker) in self.refusals.items():
                item = items[index] if index < len(items) else None
                parts = _field(item, 'content')
                if (_field(item, 'type') != 'message' or _field(item, 'id') != owner
                        or self._speaker(item, rid) != speaker or not isinstance(parts, list)
                        or position >= len(parts) or _field(parts[position], 'type') != 'refusal'):
                    raise ResponseStreamProtocolError('Projected refusal lost or changed', rid)
        for i, item in enumerate(items):
            if (_field(item, 'type') == 'reasoning' and _field(resource, 'status') == 'completed'
                    and (handoff or any(_progress_has(item, k) for k in ('summary', 'encrypted_content', 'status', 'id')))):
                if not _progress_has(item, 'summary'):
                    item = dict(type='reasoning', content=_field(item, 'content'), summary=[],
                                encrypted_content=_field(item, 'encrypted_content'))
                self._snapshot(item, rid)
            if _field(item, 'type') != 'message':
                continue
            if handoff:
                self._content(dict(role=_field(item, 'role') if _progress_has(item, 'role') else 'assistant',
                                   content=_field(item, 'content') if _progress_has(item, 'content') else []), rid)
            for p, refs in self._parts(_field(item, 'content'), rid):
                for n, ref in enumerate(refs):
                    expected = self.rows.get((i, p, n))
                    if expected is not None:
                        value, speaker = expected
                        if (value != (_field(item, 'id'), ref)
                                or (speaker and self._speaker(item, rid) != speaker)):
                            raise ResponseStreamProtocolError('Projected citation changed', rid)
                        matched += 1
        if matched != len(self.rows):
            raise ResponseStreamProtocolError('Projected citation missing from terminal', rid)


_CALL_TYPES = ('function_call', 'custom_tool_call')
_ARG_EVENTS = {
    'response.' + tag + '.' + action: (kind, action)
    for kind, tag in zip(_CALL_TYPES, ('function_call_arguments', 'custom_tool_call_input'))
    for action in ('delta', 'done')
}


# These IDs and names are reserved by the session, automation and subagent
# writers. An ordinary client function can legitimately share the same name.
_MANAGED_PREFIXES = ('agentop_root_', 'agentop_child_', 'agentskill_', 'agentauto_')
_AGENT_LIFECYCLE = ('multi_agent_close_subagent', 'multi_agent_resume_subagent')


def _managed_prefix(item):
    if _field(item, 'type') in ('function_call', 'function_call_output'):
        identifier = _field(item, 'id')
        if isinstance(identifier, str):
            return next((p for p in _MANAGED_PREFIXES if identifier.startswith(p)), None)


def _managed_snapshot(item, prefix, rid):
    name, identifier, call = (_field(item, k) for k in ('name', 'id', 'call_id'))
    kind = _field(item, 'type')
    payload = _field(item, 'arguments' if kind == 'function_call' else 'output')
    if prefix == 'agentskill_':
        variant = re.fullmatch(r'read_skill_file_([1-9][0-9]{0,4})', name) if isinstance(name, str) else None
        valid = name == 'read_skill_file' or (variant and 2 <= int(variant[1]) <= 65535)
    elif prefix == 'agentauto_':
        valid = name == 'manage_automation'
    else:
        valid = name in _AGENT_LIFECYCLE
    if (not valid or not _short_text(identifier, 256) or identifier == prefix or not _short_text(call, 256)
            or _field(item, 'status') != 'completed' or not isinstance(payload, str)
            or any(_field(item, key) is not None for key in ('caller', 'namespace', 'async', 'async_'))):
        raise ResponseStreamProtocolError('Invalid managed function item', rid)
    return kind, identifier, prefix, name, call, payload


def _managed_charge(prefix, text, rid):
    result = _json_object(text, rid, 'managed result')
    if prefix.startswith('agentop_'):
        owner = result.get('owner')
        if (not _short_text(owner, _AGENT_PATH_BYTES) or (owner == 'root') != (prefix == 'agentop_root_')
                or not re.fullmatch(r'root(?:/[A-Za-z0-9_-]{1,64}){0,512}', owner)
                or not isinstance(result.get('result'), dict)):
            raise ResponseStreamProtocolError('Invalid managed agent result', rid)
        result = result['result']
    return int(result != {'error': 'tool_call_budget_exhausted'})


def _tool_name(value):
    # Match ValidInputName, including the UTF-8 byte limit on history input.
    return _short_text(value, 256) and not re.search(r'[\x00-\x1f\x7f<>]', value)


def _call_async(item, response_id, default=False):
    # SDK objects synthesize absent optional fields. Only values actually
    # present on the wire participate in the history contract.
    wire_async = _call_field(item, 'async')
    sdk_async = _call_field(item, 'async_')
    # New SDKs can move a second, colliding key into model_extra under
    # the very same name as the declared Python attribute.
    extra = item if isinstance(item, Mapping) else getattr(item, 'model_extra', None)
    if sdk_async is not ...:
        if wire_async is not ... or isinstance(extra, Mapping) and 'async_' in extra:
            raise ResponseStreamProtocolError('Ambiguous tool async flag', response_id)
        return sdk_async
    return default if wire_async is ... else wire_async


def _call_field(value, key):
    # Some SDK projections retain extensions only in model_extra. In a raw
    # Mapping the literal key "model_extra" is itself an unrelated extension.
    if isinstance(value, Mapping):
        return value.get(key, ...)
    extra = getattr(value, 'model_extra', None)
    if isinstance(extra, Mapping) and key in extra:
        return extra[key]
    return _field(value, key) if _progress_has(value, key) else ...


def _check_call_origin(value, rid):
    if any(_call_field(value, key) is not ... for key in ('agent', 'action', 'role')):
        raise ResponseStreamProtocolError('Unexpected owner on a client tool call', rid)


def _call_owner(caller, rid):
    fields = {'type': 'direct'} if caller is None else _wire_fields(caller, rid, 'tool caller')
    owner, parent = fields.get('type'), fields.get('caller_id')
    if ((owner == 'direct' and set(fields) == {'type'}) or
            (owner == 'program' and set(fields) == {'type', 'caller_id'} and _short_text(parent, 256))):
        return owner, parent
    raise ResponseStreamProtocolError('Invalid tool call identity or payload', rid)


def _call_event_identity(row, event, rid):
    # A replay can begin inside the argument stream. Keep every supplied
    # identity field until the final item even when later events omit it.
    _check_call_origin(event, rid)
    echo = row.setdefault('echo', {})
    for index, key in ((1, 'item_id'), (2, 'call_id'), (3, 'name'), (4, 'namespace')):
        value = _call_field(event, key)
        if value is ...:
            continue
        valid = (_short_text(value, 256) if index < 3 else
                 _tool_name(value) or (key == 'namespace' and value is None))
        if not valid or echo.setdefault(index, value) != value:
            raise ResponseStreamProtocolError('Conflicting tool event identity', rid)
    asynchronous = _call_async(event, rid, default=...)
    if asynchronous is not ...:
        if type(asynchronous) is not bool or echo.setdefault(5, asynchronous) != asynchronous:
            raise ResponseStreamProtocolError('Conflicting tool event async flag', rid)
    caller = _call_field(event, 'caller')
    if caller is not ...:
        for index, value in enumerate(_call_owner(caller, rid), 6):
            if echo.setdefault(index, value) != value:
                raise ResponseStreamProtocolError('Conflicting tool event caller', rid)
    current = row.get('start') or (row['done'][0] if 'done' in row else None)
    if current and any(current[i] != value for i, value in echo.items()):
        raise ResponseStreamProtocolError('Conflicting tool event identity', rid)


def _call_item(item, response_id):
    _check_call_origin(item, response_id)
    kind = _field(item, 'type')
    identifier, call_id, name = (_field(item, k) for k in ('id', 'call_id', 'name'))
    namespace, caller = _field(item, 'namespace'), _field(item, 'caller')
    owner, parent = _call_owner(caller, response_id)
    status = _field(item, 'status')
    asynchronous = _call_async(item, response_id)
    data = _field(item, 'arguments' if kind == 'function_call' else 'input')
    if (not _short_text(identifier, 256) or not _short_text(call_id, 256) or not _tool_name(name)
            or (_progress_has(item, 'status') and status not in ('in_progress', 'completed', 'incomplete'))
            or not isinstance(data, str)
            or _progress_has(item, 'input' if kind == 'function_call' else 'arguments')
            or (namespace is not None and not _tool_name(namespace))
            or type(asynchronous) is not bool
            or (owner == 'program' and status not in (None, 'completed'))):
        raise ResponseStreamProtocolError('Invalid tool call identity or payload', response_id)
    identity = (kind, identifier, call_id, name, namespace, bool(asynchronous), owner, parent)
    return identity, data, status


_SEARCH_TYPES = ('tool_search_call', 'tool_search_output')
_PROGRAM_TYPES = ('program', 'program_output')
_COMPUTER_TOOLS = ('computer', 'computer_use_preview')
_ACTION_TYPES = ('apply_patch_call', 'local_shell_call', 'computer_call')
_DIRECT_TOOLS = ('function', 'custom', 'apply_patch', 'local_shell') + _COMPUTER_TOOLS
_HOSTED_SEARCH = ('file_search_call', 'web_search_call')
_WEB_SEARCH_TYPES = ('web_search', 'web_search_2025_08_26',
                     'web_search_preview', 'web_search_preview_2025_03_11')
_HOSTED_RUNNING = _HOSTED_SEARCH + ('mcp_call', 'code_interpreter_call', 'shell_call', 'shell_call_output')
_MCP_TYPES = ('mcp_list_tools', 'mcp_approval_request', 'mcp_call')
_HOSTED_TYPES = _HOSTED_RUNNING + ('mcp_list_tools', 'mcp_approval_request',
                                   'multi_agent_call', 'multi_agent_call_output')
_SNAPSHOT_TYPES = _SEARCH_TYPES + _PROGRAM_TYPES + _HOSTED_TYPES + _ACTION_TYPES
_DISPATCH_TYPES = _CALL_TYPES + _SNAPSHOT_TYPES
_HISTORY_CALLS = _CALL_TYPES + _ACTION_TYPES
_HISTORY_RESULTS = tuple(kind + '_output' for kind in _HISTORY_CALLS)
_CLIENT_RESULTS = _HISTORY_RESULTS + ('mcp_approval_response',)


def _application_id(key):
    return isinstance(key, str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}', key) is not None


def _client_key(kind, key):
    if kind in ('computer_call', 'computer_call_output'):
        return _application_id(key)
    return _short_text(key, 1024 if kind == 'mcp_approval_response' else 256)


def _returned_client_result(item):
    # A response can stop after a client result has already settled.
    # Leave unfinished markers alone. A denied approval is a decision,
    # and a failed patch need not have an output field.
    kind = _field(item, 'type')
    if kind not in _CLIENT_RESULTS or _managed_prefix(item):
        return False
    field = 'approve' if kind == 'mcp_approval_response' else 'output'
    return (_receipt_field(item, field) is not ...
            or _field(item, 'status') in ('completed', 'failed'))


def _visible_client_id(item):
    # A partial call reserves its visible ID even before its arguments
    # are complete. An absent ID in a diagnostic proves no collision.
    kind = _field(item, 'type')
    if kind == 'mcp_approval_request':
        key = _field(item, 'id')
    elif ((kind in _HISTORY_CALLS and not _managed_prefix(item))
          or (kind == 'tool_search_call' and _field(item, 'execution') == 'client')
          or (kind == 'shell_call' and _field(_field(item, 'environment'), 'type') == 'local')):
        key = _field(item, 'call_id')
    else:
        return None
    return key if isinstance(key, str) and key else None


def _visible_client_ids(output):
    for item in output:
        if (key := _visible_client_id(item)) is not None:
            yield key


def _other_output(item, rid):
    """Keep the dedicated validators for dispatch, message and reasoning projections."""
    tag = _field(item, 'type')
    if not isinstance(tag, str) or (tag not in _OUTPUT_SHAPES
                                   and tag not in ('multi_agent_call', 'multi_agent_call_output')):
        raise ResponseStreamProtocolError('Invalid response output item type', rid)
    return tag not in _DISPATCH_TYPES and not _managed_prefix(item) and tag not in ('message', 'reasoning')


def _output_view(item, rid):
    if isinstance(item, dict):
        return item
    try:
        view = item.model_dump(mode='json', by_alias=True, exclude_unset=True)
    except (AttributeError, TypeError, ValueError, RecursionError):
        raise ResponseStreamProtocolError('Invalid SDK output item', rid) from None
    if not isinstance(view, dict):
        raise ResponseStreamProtocolError('Invalid SDK output item', rid)
    return view




_HOSTED_PHASES = {
    'file_search_call': ('in_progress', 'searching', 'completed'),
    'web_search_call': ('in_progress', 'searching', 'completed'),
    'mcp_call': ('in_progress', 'completed', 'failed'),
    'mcp_list_tools': ('in_progress', 'completed', 'failed'),
    'code_interpreter_call': ('in_progress', 'interpreting', 'completed'),
}
_HOSTED_EVENTS = {'response.' + tool + '.' + step: (tool, step)
                  for tool, steps in _HOSTED_PHASES.items() for step in steps}
_HOSTED_EVENTS.update({'response.' + tag + '.' + step: (tool, step)
                       for tool, tag in (('mcp_call', 'mcp_call_arguments'),
                                         ('code_interpreter_call', 'code_interpreter_call_code'),
                                         ('shell_call', 'shell_call_command'),
                                         ('shell_call_output', 'shell_call_output_content'))
                       for step in ('delta', 'done')})
_HOSTED_EVENTS['response.shell_call_command.added'] = ('shell_call', 'added')


def _mcp_directory(item, rid):
    """Freeze the public listing, including nested schema and annotation values."""
    error, tools = _field(item, 'error'), _field(item, 'tools')
    if (not isinstance(tools, list) or len(tools) > 256
            or (error is not None and (not isinstance(error, str) or tools))):
        raise ResponseStreamProtocolError('Invalid MCP listing', rid)
    entries = {}
    for tool in tools:
        name, schema = _field(tool, 'name'), _field(tool, 'input_schema')
        description, hints = _field(tool, 'description'), _field(tool, 'annotations')
        if (not _short_text(name, 256) or name in entries
                or not isinstance(schema, Mapping) or schema.get('type') != 'object'
                or (description is not None and not isinstance(description, str))
                or (hints is not None and not isinstance(hints, Mapping))):
            raise ResponseStreamProtocolError('Invalid MCP tool definition', rid)
        flags = hints or {}
        for key in ('readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint'):
            if key in flags and type(flags[key]) is not bool:
                raise ResponseStreamProtocolError('Invalid MCP tool hint', rid)
        try:
            encoder = json.JSONEncoder(sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(',', ':'))
            definition = ''.join(_history_json(_schema_numbers([schema, description, hints], rid), encoder))
        except (TypeError, ValueError, RecursionError, OverflowError, InvalidOperation):
            raise ResponseStreamProtocolError('Invalid MCP tool JSON', rid) from None
        entries[name] = (flags.get('readOnlyHint', False), definition)
    return error, tuple((name, *entry) for name, entry in entries.items())


def _mcp_has_result(item):
    # A stored projection may omit status while keeping a visible result.
    return (_field(item, 'type') == 'mcp_call' and
            (_field(item, 'status') in ('completed', 'failed') or
             _field(item, 'status') is None and any(_field(item, k) is not None for k in ('output', 'error'))))


def _mcp_page_item(item, rid):
    """Older SDK views serialize an MCP error. Never write it into a new template."""
    if isinstance(item, dict) and item.get('type') == 'mcp_call' and isinstance(item.get('error'), str):
        if item.get('status') not in ('failed', None) or not _short_text(item['error'], 4 << 20):
            raise ResponseStreamProtocolError('Invalid MCP receipt', rid)
        return dict(item, error=_receipt_json(item['error'], rid, 'MCP receipt', dict, wire=True))
    return item


def _mcp_receipt(item, rid, decision=None, *, history=False, projected=False):
    """Bind output and error to the call without retaining a second copy of the result."""
    status, output, error = (_field(item, key) for key in ('status', 'output', 'error'))

    def invalid():
        raise ResponseStreamProtocolError('Invalid MCP receipt', rid)

    def parsed(text):
        # Check duplicate keys and bounds before comparing to SDK-decoded fields.
        if not _short_text(text, 4 << 20):
            invalid()
        return _receipt_json(text, rid, 'MCP receipt', dict, wire=True)

    def digest(value):
        return _json_digest(value, rid, 'MCP receipt', chunks=partial(_history_json, receipt=True)).hex()

    if history or status == 'failed':
        # Older clients receive a JSON string. Do not mutate the SDK object.
        if error is not None:
            error = parsed(error) if isinstance(error, str) else _supplied_fields(error, rid, 'MCP receipt')
    if history:
        # A projection of a native failure may retain only one field.
        # Only absence is unknown. An explicit null remains evidence.
        known = tuple(None if _receipt_field(item, key) is ... else digest(value)
                      for key, value in (('output', output), ('error', error)))
        # A failed status alone does not distinguish denial from execution.
        approved = True if status == 'completed' or output is not None else None
        if _field(error, 'type') in ('http_error', 'mcp_protocol_error'):
            approved = True
        if _field(error, 'type') == 'mcp_tool_execution_error':
            content = _field(error, 'content')
            code = _field(content, 'code')
            if code in ('mcp_approval_denied', 'denied'):
                if approved:
                    invalid()
                approved = False
            elif isinstance(content, list) or isinstance(code, str) and code:
                approved = True
        return known, approved
    if status in ('in_progress', 'incomplete', 'calling'):
        if error is not None or output is not None or (status == 'calling' and decision is False):
            invalid()
        return None
    if projected:
        # Check visible fields only. Never synthesize the omitted field in
        # the record retained by _settled or in the application request.
        if status is None:
            if error is None:
                return
            status = 'failed'
        if status == 'completed' and 'output' not in item and error is None:
            return
        if status == 'failed' and 'error' not in item:
            if output is None:
                return
            native = parsed(output)
            if (native.get('isError') is not True or not isinstance(native.get('content'), list)
                    or len(native['content']) > 256 or any(k in native and not isinstance(native[k], dict)
                                                        for k in ('structuredContent', '_meta'))):
                invalid()
            return
        if (status == 'failed' and 'output' not in item and _field(error, 'type') == 'mcp_tool_execution_error'
                and isinstance(_field(error, 'content'), list)):
            if len(error['content']) > 256:
                invalid()
            return
    denied = False
    if status == 'completed':
        # The public result may be plain text.
        if error is not None or not isinstance(output, str):
            invalid()
    elif status == 'failed' and error is not None:
        kind = error.get('type')
        if kind in ('http_error', 'mcp_protocol_error'):
            if (type(error.get('code')) is not int or not isinstance(error.get('message'), str)
                    or (kind == 'http_error' and not 100 <= error['code'] <= 599)
                    or output is not None):
                invalid()
        elif kind == 'mcp_tool_execution_error':
            content = error.get('content')
            if output is None:
                if not isinstance(content, Mapping):
                    invalid()
                denied = content.get('code') in ('mcp_approval_denied', 'denied')
            else:
                # A reported tool failure retains its native result and the same content.
                native = parsed(output)
                if (native.get('isError') is not True or not isinstance(content, list) or len(content) > 256
                        or digest(native.get('content')) != digest(content)
                        or any(key in native and not isinstance(native[key], dict)
                               for key in ('structuredContent', '_meta'))):
                    invalid()
        else:
            invalid()
    else:
        invalid()
    if denied and _field(item, 'approval_request_id') is None:
        raise ResponseStreamProtocolError('MCP denial lacks approval ID', rid)
    if decision is not None and denied != (not decision):
        raise ResponseStreamProtocolError('MCP approval differs from receipt', rid)
    return digest(output), digest(error)


def _interpreter_output(item, projection, rid):
    status, outputs = _field(item, 'status'), _field(item, 'outputs')
    complete = status in ('completed', 'failed')
    if not complete and outputs is not None:
        raise ResponseStreamProtocolError('Premature interpreter output', rid)
    if complete and projection is not None and ('code_interpreter_call.outputs' in projection) != (outputs is not None):
        raise ResponseStreamProtocolError('Wrong interpreter output visibility', rid)
    if outputs is None:
        return None
    if not isinstance(outputs, list) or len(outputs) != 1:
        raise ResponseStreamProtocolError('Invalid interpreter output', rid)
    entry = _supplied_fields(outputs[0], rid, 'interpreter output')
    logs = entry.get('logs')
    if (set(entry) != {'type', 'logs'} or entry.get('type') != 'logs'
            or (logs != '' and not _short_text(logs, 68 << 10))):
        raise ResponseStreamProtocolError('Invalid interpreter logs', rid)
    return hashlib.sha256(logs.encode()).hexdigest()


def _shell_row(value, rid):
    row = _supplied_fields(value, rid, 'shell result')
    outcome = _supplied_fields(row.get('outcome'), rid, 'shell outcome')
    code = outcome.get('exit_code')
    if (set(row) != {'stdout', 'stderr', 'outcome'}
            or any(row[k] != '' and not _short_text(row[k], 4 * 65536) for k in ('stdout', 'stderr'))
            or len(row['stdout']) + len(row['stderr']) > 65536
            or (outcome != {'type': 'timeout'} and not (
                set(outcome) == {'type', 'exit_code'} and outcome['type'] == 'exit'
                and _valid_sequence(code) and code <= 255))):
        raise ResponseStreamProtocolError('Invalid shell command result', rid)
    return row['stdout'], row['stderr'], code


def _shell_output(item, rid):
    rows, limit, status = (_field(item, k) for k in ('output', 'max_output_length', 'status'))
    if (not isinstance(rows, list) or len(rows) > 64 or (not rows and status == 'completed')
            or not _shell_limit(limit)):
        raise ResponseStreamProtocolError('Invalid shell output', rid)
    remaining, digests = 65536, []
    for value in rows:
        out, err, code = _shell_row(value, rid)
        used = len(out) + len(err)
        if used > remaining or (limit is not None and used > limit):
            raise ResponseStreamProtocolError('Shell output exceeded character limit', rid)
        remaining -= used
        digests.append(_json_digest([out, err, code], rid, 'shell output').hex())
    return limit, tuple(digests)


def _shell_event(phases, event, step, rid):
    index = _field(event, 'command_index')
    if not _valid_sequence(index) or index >= 64:
        raise ResponseStreamProtocolError('Invalid shell result index', rid)
    if not phases or phases[-1]['done'] is not None:
        if phases and index != phases[-1]['index'] + 1:
            raise ResponseStreamProtocolError('Noncontiguous shell results', rid)
        remaining = phases[-1]['remaining'] if phases else 65536
        phases.append(dict(index=index, stdout=[], stderr=[], done=None, remaining=remaining))
    part = phases[-1]
    if part['index'] != index:
        raise ResponseStreamProtocolError('Unfinished shell command', rid)
    if step == 'done':
        rows = _field(event, 'output')
        if not isinstance(rows, list) or len(rows) != 1:
            raise ResponseStreamProtocolError('Expected one shell command result', rid)
        value = _shell_row(rows[0], rid)
        before = phases[-2]['remaining'] if len(phases) > 1 else 65536
        part['remaining'] = before - len(value[0]) - len(value[1])
        if part['remaining'] < 0:
            raise ResponseStreamProtocolError('Shell output exceeded character limit', rid)
        part['done'] = _json_digest(value, rid, 'shell output').hex()
        return part['done']
    delta = _supplied_fields(_field(event, 'delta'), rid, 'shell delta')
    if not delta or set(delta) - {'stdout', 'stderr'}:
        raise ResponseStreamProtocolError('Invalid shell output channel', rid)
    for channel, text in delta.items():
        if not _short_text(text, 4 * 65536) or len(text) > part['remaining']:
            raise ResponseStreamProtocolError('Invalid shell output fragment', rid)
        part['remaining'] -= len(text)
        part[channel].append(text)
    return ''.join(delta.values())


def _verify_shell_events(seen, item, digests, begins, ends, rid):
    rows = _field(item, 'output')
    # A recovered program command may publish only its committed result.
    replay = _field(_field(item, 'caller'), 'type') == 'program'
    if not seen and not begins:
        return  # The response was resumed after all command events.
    # ShellOutput stores a command row only on content.done. A final
    # uncommitted fragment can be absent from an interrupted item.
    partial = _field(item, 'status') == 'incomplete'
    tail = (partial and seen and seen[-1]['done'] is None and seen[-1]['index'] == len(rows))
    complete = seen and seen[-1]['done'] is not None and seen[-1]['index'] == len(rows) - 1
    if ((begins and seen and seen[0]['index'] != 0)
            or (ends and not (complete or tail or (partial and not seen and not rows)))):
        raise ResponseStreamProtocolError('Missing shell command output', rid)
    for pos, part in enumerate(seen):
        index = part['index']
        if tail and pos == len(seen) - 1:
            used = sum(len(text) for channel in ('stdout', 'stderr') for text in part[channel])
            prior = sum(len(_field(row, k)) for row in rows for k in ('stdout', 'stderr'))
            limit = _field(item, 'max_output_length')
            if used + prior > 65536 or (limit is not None and used > limit):
                raise ResponseStreamProtocolError('Shell fragment exceeded character limit', rid)
            continue
        if index >= len(rows) or (part['done'] is not None and part['done'] != digests[index]):
            raise ResponseStreamProtocolError('Shell result differs from terminal', rid)
        if replay and not part['stdout'] and not part['stderr']:
            continue
        for channel in ('stdout', 'stderr'):
            if not _matches_segment(''.join(part[channel]), _field(rows[index], channel),
                                    begins=begins or pos > 0, ends=part['done'] is not None):
                raise ResponseStreamProtocolError('Shell fragment differs from terminal', rid)


_AGENT_ACTIONS = ('list_agents', 'spawn_agent', 'wait_agent', 'send_message',
                  'followup_task', 'interrupt_agent')
_AGENT_TOOL_NAMES = frozenset('multi_agent_' + name for name in _AGENT_ACTIONS)
# ResponsesAgentTree can append a slash and a 64-byte leaf per entry.
_AGENT_PATH_BYTES = len('root') + 512 * 65


def _wire_fields(value, rid, label):
    # Extra fields can be absent from model_fields_set. For example, when
    # an SDK decodes an agent action as ResponseOutputMessage, the action,
    # arguments and call ID are extras, while omitted status has a default.
    fields = _supplied_fields(value, rid, label)
    if not isinstance(value, Mapping):
        extra = getattr(value, 'model_extra', None)
        if isinstance(extra, Mapping):
            fields.update(extra)
    return fields


def _agent_owner(value, rid):
    agent = _field(value, 'agent')
    if agent is None:
        return None
    fields = _wire_fields(agent, rid, 'agent')
    if set(fields) != {'agent_name'} or not _short_text(fields['agent_name'], _AGENT_PATH_BYTES):
        raise ResponseStreamProtocolError('Invalid agent identity', rid)
    return fields['agent_name']


def _agent_result(item, rid):
    parts = _field(item, 'output')
    if not isinstance(parts, list) or len(parts) != 1:
        raise ResponseStreamProtocolError('Invalid agent output', rid)
    part = _wire_fields(parts[0], rid, 'agent')
    if (part.get('type') != 'output_text' or set(part) - {'type', 'text', 'annotations', 'logprobs'}
            or part.get('annotations', []) != [] or part.get('logprobs', []) != []
            or not _short_text(part.get('text'), 16 << 20)):
        raise ResponseStreamProtocolError('Invalid agent output', rid)
    return part['text']


def _agent_charge(call, item, answers, latest, start, rid):
    """Validate one native action result, including the answer of a visible child."""
    def invalid():
        raise ResponseStreamProtocolError('Agent result conflicts with call or child answer', rid)

    action = _field(call, 'action')
    owner = _field(_field(call, 'agent'), 'agent_name')
    args = _json_object(_field(call, 'arguments'), rid, 'agent arguments')
    text = _agent_result(item, rid)
    result = _json_object(text, rid, 'agent result')
    # The executor checks the budget before running a waiting child.
    # Once that child answered, only its final description can follow.
    target = args.get('target')
    if (action == 'wait_agent' and isinstance(target, str)
            and latest.get(target, -1) > start
            and result.get('status') not in ('completed', 'incomplete')):
        invalid()
    # An invalid request can legitimately receive an executor error.
    if set(result) == {'error'} and _short_text(result['error'], 1 << 20):
        return int(text != '{"error":"tool_call_budget_exhausted"}')

    def description(value):
        if not isinstance(value, dict):
            invalid()
        name, state = value.get('agent_name'), value.get('status')
        finished = state in ('completed', 'incomplete')
        fields = {'agent_name', 'parent', 'status'}
        if finished:
            fields.add('output')
        if (set(value) != fields or not isinstance(name, str) or '/' not in name
                or name.rsplit('/', 1)[0] != value['parent']
                or any(not re.fullmatch('[A-Za-z0-9_-]{1,64}', leaf) for leaf in name.split('/'))
                or state not in ('queued', 'running', 'completed', 'incomplete', 'closed', 'interrupted')):
            invalid()
        if finished and (not isinstance(value['output'], str) or (
                name in answers and answers[name] != (state, value['output']))):
            invalid()
        return name

    if action == 'list_agents':
        entries = result.get('agents')
        if (args or set(result) != {'agents'} or not isinstance(entries, list) or len(entries) > 512
                or len({description(v) for v in entries}) != len(entries)):
            invalid()
        return 1

    expected = {'target'}
    if action == 'spawn_agent':
        expected = {'name', 'task'}
    elif action in ('followup_task', 'send_message'):
        expected.add('task' if action == 'followup_task' else 'message')
    if set(args) != expected or not all(isinstance(v, str) and v for v in args.values()):
        invalid()
    if action == 'send_message' and args['target'] == 'root' and owner != 'root':
        if result != {'target': 'root', 'status': 'delivered'}:
            invalid()
        return 1
    name = description(result)
    target = owner + '/' + args['name'] if action == 'spawn_agent' else args['target']
    if (target != name or (action != 'send_message' and not name.startswith(owner + '/'))
            or (action == 'spawn_agent' and result['parent'] != owner)):
        invalid()
    if action in ('spawn_agent', 'followup_task'):
        if result['status'] != 'queued':
            invalid()
        # A queued turn cannot reuse its preceding answer. A visible child
        # message must arrive before this turn can report a finished state.
        answers[name] = None
    return 1


def _hosted_input(item, kind, rid):
    if kind == 'mcp_list_tools':
        return _mcp_directory(item, rid)
    if kind == 'shell_call':
        commands = _field(_field(item, 'action'), 'commands')
        if (not isinstance(commands, list) or len(commands) > 64
                or (not commands and _field(item, 'status') == 'completed')
                or not all(c == '' or _short_text(c, 65536) for c in commands)):
            raise ResponseStreamProtocolError('Invalid shell commands', rid)
        return tuple(commands)
    if kind in ('mcp_call', 'mcp_approval_request', 'multi_agent_call'):
        text = _field(item, 'arguments')
    elif kind == 'code_interpreter_call':
        text = _field(item, 'code')
        if _field(item, 'status') in ('completed', 'failed') and not _short_text(text, 65536):
            raise ResponseStreamProtocolError('Invalid interpreter code', rid)
        if text is None and _field(item, 'status') == 'in_progress':
            return ''
    elif kind == 'multi_agent_call_output':
        return hashlib.sha256(_agent_result(item, rid).encode()).hexdigest()
    else:
        return None
    if not isinstance(text, str):
        raise ResponseStreamProtocolError('Invalid hosted input', rid)
    return text


def _hosted_event(row, event, tool, step, rid):
    identity = (tool, None if tool == 'shell_call' else _field(event, 'item_id'))
    if (row.setdefault('hosted', identity) != identity
            or (tool != 'shell_call' and not _short_text(identity[1], 1024))):
        raise ResponseStreamProtocolError('Conflicting hosted event', rid)
    row['snapshot'] = True
    phases = row.setdefault('phases', [])
    if tool == 'shell_call_output':
        return _shell_event(phases, event, step, rid)
    if tool == 'shell_call':
        index = _field(event, 'command_index')
        data = _field(event, 'delta' if step == 'delta' else 'command')
        # SDK 2.x can decode a command as an audio event, retaining the
        # supplied item_id only in model_extra, outside model_fields_set.
        extra = None if isinstance(event, Mapping) else getattr(event, 'model_extra', None)
        if (_progress_has(event, 'item_id') or (isinstance(extra, Mapping) and 'item_id' in extra)
                or not _valid_sequence(index) or not isinstance(data, str)):
            raise ResponseStreamProtocolError('Invalid command event', rid)
        phases.append((index, step, data))
        return data
    if step != 'delta' or not phases or phases[-1] != step:
        phases.append(step)
    if len(phases) > 5:
        raise ResponseStreamProtocolError('Excess hosted phases', rid)
    if step not in ('delta', 'done'):
        return ''
    field = 'arguments' if tool == 'mcp_call' else 'code'
    data = _field(event, 'delta' if step == 'delta' else field)
    if not isinstance(data, str):
        raise ResponseStreamProtocolError('Invalid hosted data', rid)
    if step == 'delta':
        row['parts'].append(data)
    else:
        row['end'] = data
    return data


_EXECUTION_ITEMS = ('shell_call', 'shell_call_output', 'code_interpreter_call')


def _execution_start(snapshot):
    identity, data = snapshot[5]
    if snapshot[0] == 'code_interpreter_call':
        initial = ('', None)
    else:
        initial = () if snapshot[0] == 'shell_call' else (data[0], ())
    return snapshot[:4] + ('in_progress', (identity, initial))


def _verify_hosted(row, snapshot, item, rid):
    kind, identifier, _, _, status, (_, data) = snapshot
    identity = (kind, None if kind == 'shell_call' else identifier)
    if row.get('hosted', identity) != identity:
        raise ResponseStreamProtocolError('Wrong hosted event identity', rid)
    seen = row.get('phases', [])
    begins, ends = 'start' in row, 'done' in row
    if kind == 'shell_call_output':
        return _verify_shell_events(seen, item, data[1], begins, ends, rid)
    if kind == 'shell_call':
        # Native shell emits each added/delta pair before the ordered done events.
        expected = [(i, phase, cmd if phase == 'delta' else '')
                    for i, cmd in enumerate(data) for phase in ('added', 'delta')]
        if status != 'incomplete':
            expected.extend((i, 'done', cmd) for i, cmd in enumerate(data))
    elif kind in _HOSTED_SEARCH:
        expected = ['in_progress'] + (['searching', 'completed'] if status == 'completed' else [])
    elif kind == 'mcp_list_tools':
        expected = ['in_progress', 'failed' if data[0] is not None else 'completed']
    elif kind in ('mcp_call', 'code_interpreter_call'):
        expected = ['in_progress'] + (['delta'] if 'delta' in seen else [])
        if kind == 'mcp_call':
            # CloseInterruptedMcp can close an argument fragment directly.
            if status in ('completed', 'failed'):
                expected.extend(('done', status))
            elif 'end' in row:
                expected.append('done')
        else:
            expected.extend(('done', 'interpreting'))
            if status == 'completed':
                expected.append('completed')
        initial = row['start'][5][1] if begins else ''
        if kind == 'code_interpreter_call':
            data = data[0]
            if begins:
                initial = initial[0]
        # A numeric resume can see the code start without output_item.added.
        anchored = begins or (kind == 'code_interpreter_call' and 'in_progress' in seen)
        if (row.get('end', data) != data or not _matches_segment(
                initial + ''.join(row['parts']), data, begins=anchored,
                ends='end' in row or (kind == 'mcp_call' and ends))):
            raise ResponseStreamProtocolError('Hosted input differs from terminal', rid)
    else:
        expected = []
    # On resume only the suffix is visible. A saved lookup can end at any prefix.
    offset = len(expected) - len(seen) if ends else 0
    if not begins and not ends and seen:
        offset = expected.index(seen[0]) if seen[0] in expected else -1
    if offset < 0 or (begins and offset) or expected[offset:offset + len(seen)] != seen:
        raise ResponseStreamProtocolError('Hosted phases differ from terminal', rid)


def _hosted_identity(item, kind, rid):
    # Freeze dispatch identities without retaining credentials, logs or result bodies.
    if kind in _MCP_TYPES:
        fields = (_field(item, 'server_label'),)
        if kind != 'mcp_list_tools':
            fields += (_field(item, 'name'),)
        if not all(_short_text(v, 256) for v in fields):
            raise ResponseStreamProtocolError('Invalid MCP identity', rid)
        if kind == 'mcp_call' and _field(item, 'approval_request_id') is not None:
            fields += (_field(item, 'approval_request_id'),)
    elif kind == 'code_interpreter_call':
        fields = (_field(item, 'container_id'),)
    elif kind in ('shell_call', 'shell_call_output'):
        fields = (_field(item, 'call_id'),)
        caller = _field(item, 'caller')
        if caller is not None:
            owner = _supplied_fields(caller, rid, 'shell caller')
            if owner.get('type') == 'program':
                if set(owner) != {'type', 'caller_id'} or not _short_text(owner['caller_id'], 256):
                    raise ResponseStreamProtocolError('Invalid shell parent', rid)
                fields += (owner['caller_id'],)
            elif owner != {'type': 'direct'}:
                raise ResponseStreamProtocolError('Invalid shell caller', rid)
        if kind == 'shell_call':
            env = _field(item, 'environment')
            for key in ('max_output_length', 'timeout_ms'):
                limit = _field(_field(item, 'action'), key)
                if not _shell_limit(limit):
                    raise ResponseStreamProtocolError('Invalid shell action limit', rid)
                fields += (str(int(limit)) if limit is not None else 'None',)
            fields += (_field(env, 'type'),)
            if fields[-1] == 'container_reference':
                fields += (_field(env, 'container_id'),)
            elif fields[-1] != 'local':
                raise ResponseStreamProtocolError('Invalid shell environment', rid)
    elif kind in ('multi_agent_call', 'multi_agent_call_output'):
        payload = 'arguments' if kind == 'multi_agent_call' else 'output'
        supplied = _wire_fields(item, rid, 'agent')
        if (set(supplied) != {'type', 'id', 'call_id', 'action', 'agent', payload}
                or supplied['action'] not in _AGENT_ACTIONS
                or not _short_text(supplied['id'], 256)
                or not _short_text(supplied['call_id'], 256)):
            raise ResponseStreamProtocolError('Invalid agent item', rid)
        owner = _agent_owner(item, rid)
        if owner is None:
            raise ResponseStreamProtocolError('Invalid hosted tool identity', rid)
        return supplied['call_id'], supplied['action'], owner
    else:
        fields = ()
    if not all(_short_text(value, 1024) for value in fields):
        raise ResponseStreamProtocolError('Invalid hosted tool identity', rid)
    return fields


def _check_agent_receipts(output, rid, managed, interrupted):
    """An interruption may leave a call open, never a contradictory result."""
    agents, answers, latest = {}, {}, {}
    for index, item in enumerate(output):
        kind, status = _field(item, 'type'), _field(item, 'status')
        call = _field(item, 'call_id')
        if kind == 'message' and _field(item, 'agent') is not None:
            name = _agent_owner(item, rid)
            latest[name] = index
            # An unusable child snapshot supersedes any older answer. A
            # receipt may omit the child entirely when waiting on history.
            answers[name] = None
            parts = _field(item, 'content')
            if _field(item, 'role') != 'assistant' or not isinstance(parts, list) or len(parts) != 1:
                continue
            part = parts[0]
            if _field(part, 'type') == 'refusal' and _receipt_field(part, 'text') is ...:
                answers[name] = (status, _field(part, 'refusal'))
            elif _field(part, 'type') == 'output_text' and not _refusal_marker(part):
                answers[name] = (status, _field(part, 'text'))
        elif kind == 'multi_agent_call':
            if call in agents:
                raise ResponseStreamProtocolError('Duplicate agent call', rid)
            agents[call] = (index, item)
        elif kind == 'multi_agent_call_output':
            start, source = agents.get(call) or (None, None)
            if (source is None or _hosted_identity(source, 'multi_agent_call', rid)
                    != _hosted_identity(item, kind, rid)):
                raise ResponseStreamProtocolError('Invalid agent result', rid)
            managed[index] = _agent_charge(source, item, answers, latest, start, rid)
            agents[call] = None
    for pending in agents.values():
        if pending is None:
            continue
        if not interrupted:
            raise ResponseStreamProtocolError('Missing hosted result', rid)
        _json_object(_field(pending[1], 'arguments'), rid, 'agent arguments', exact=False)


def _check_native_budget(output, limit, rid, managed, requires_program, conditional, intervals,
                         *, interrupted):
    """Count visible work charged by ResponsesExecution, across the whole turn."""
    used = spent = searches = 0
    waiting = False
    running = set()
    programs, exhausted, children = set(), set(), set()
    # A direct call observed before a hosted item's done event cannot
    # belong to a continuation after that item. JSON alone lacks this
    # ordering evidence. A partial stream can retain it through lookup.
    dispatch = min((intervals[i][0] for i in conditional if i in intervals), default=None)
    for index, item in enumerate(output):
        # A client dispatch prevents another generation with tools. A
        # server lookup or program cannot start it before publishing its
        # result. Freeze the eligible prefix, but keep charging all work.
        if conditional and not waiting:
            if not running and not searches:
                spent = used + len(programs) - len(exhausted)
            waiting = _awaits_client(item)
            if dispatch is not None and index in intervals and _field(item, 'type') in _HOSTED_RUNNING:
                end = intervals[index][1]
                waiting |= end is None or end > dispatch
        if index in conditional:
            # On continuation required becomes auto. Native adapters are
            # removed only after exhausting the turn's execution budget.
            value, schema, adapter = conditional[index]
            if spent == 0 or (adapter and spent < limit):
                _check_schema_value(value, schema, rid, 'Function arguments differ from declaration')
        used += managed.get(index, 0)
        kind, status = _field(item, 'type'), _field(item, 'status')
        call = _field(item, 'call_id')
        caller = _field(item, 'caller')
        if (_field(caller, 'type') == 'program' and kind in
                (*_CALL_TYPES, 'shell_call', 'shell_call_output', 'apply_patch_call')):
            parent = _field(caller, 'caller_id')
            if not _short_text(parent, 256):
                raise ResponseStreamProtocolError('Invalid program caller', rid)
            children.add(parent)
        if kind in _PROGRAM_TYPES:
            # One VM invocation can emit many children and a final result.
            # A resumed invocation may have no new program item.
            if not _short_text(call, 256):
                raise ResponseStreamProtocolError('Invalid program identity', rid)
            programs.add(call)
            if kind == 'program':
                running.add(call)
            else:
                running.discard(call)
            if (kind == 'program_output' and status == 'incomplete'
                    and _field(item, 'result') == '{"error":"program_call_budget_exhausted"}'):
                exhausted.add(call)
        elif kind in (*_HOSTED_SEARCH, 'tool_search_call'):
            if interrupted and kind == 'tool_search_call' and status == 'in_progress':
                continue  # Only an unopened cancelled search survives catalog.search.
            if interrupted and kind in _HOSTED_SEARCH and status == 'failed':
                used += 1  # Execution started before the failure was recorded.
                continue
            if status not in ('completed', 'incomplete'):
                raise ResponseStreamProtocolError('Invalid search terminal', rid)
            used += status == 'completed'  # Surplus proposals are skipped.
            if kind == 'tool_search_call' and status == 'completed' and _field(item, 'execution') == 'server':
                searches += 1
        elif kind == 'tool_search_output':
            searches -= 1
        elif kind in ('code_interpreter_call', 'mcp_call'):
            if interrupted and kind == 'mcp_call' and status in ('incomplete', 'in_progress', 'calling'):
                continue
            if status not in ('completed', 'failed') and not (interrupted and status == 'incomplete'):
                raise ResponseStreamProtocolError('Unfinished hosted tool', rid)
            # StartPython requires an available slot even if interrupted
            # before dispatch. Program children are charged before publication.
            if kind == 'code_interpreter_call' and re.fullmatch(r'ci_p_[0-9a-f]{56}', _field(item, 'id')):
                requires_program = True  # A resumed child still consumes a VM invocation.
            used += 1
        elif kind == 'mcp_approval_request':
            used += 1
        elif kind == 'shell_call_output':
            used += 1
    total = used + max(int(requires_program), len((programs - exhausted) | children))
    if total > limit:
        raise ResponseStreamProtocolError('Native tool call budget exceeded', rid)
    return total == limit


_DEFAULT_KEYS = frozenset((
    'type', 'anyOf', '$defs', '$ref', 'title', 'description', '$comment', '$schema',
    'default', 'examples', 'properties', 'required', 'additionalProperties', 'items',
    'minItems', 'maxItems', 'minLength', 'maxLength', 'pattern', 'format', 'minimum',
    'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf', 'enum', 'const'))


def _schema_types(schema, *, result=False):
    # Tool results permit untyped nodes. Generation requires a type or a constraint.
    if 'type' in schema:
        types = schema['type']
        types = types if isinstance(types, (tuple, list)) else [types]
        if (not types or any(t not in ('object', 'array', 'integer', 'number', 'string',
                                       'boolean', 'null') for t in types)
                or len(types) != len(set(types))):
            return False
    elif not result and not any(k in schema for k in ('$ref', 'anyOf', 'enum', 'const')):
        return False
    return True


def _search_defaults(schema, depth=0, *, echo=None):
    """Apply StrictDefaults to a private copy, only for an omitted strict flag."""
    if depth > 64 or not isinstance(schema, dict):
        return False
    kind = schema.get('type')
    if ('properties' in schema or kind == 'object'
            or (isinstance(kind, (list, tuple)) and 'object' in kind)):
        if schema.get('additionalProperties', False) is not False:
            return False
        if echo == 'verify' and ('properties' not in schema or 'additionalProperties' not in schema):
            return False
        props = schema.setdefault('properties', {})
        if not isinstance(props, dict):
            return False
        # A reloaded request can have a different object key order. Only
        # implicit strict defaults generate required from the property set.
        keys = sorted(props) if echo else list(props)
        if echo == 'verify':
            required = schema.get('required')
            if (not isinstance(required, list) or not all(isinstance(k, str) for k in required)
                    or sorted(required) != keys):
                return False
        schema.update(additionalProperties=False, required=keys)

    def child(node):
        return _search_defaults(node, depth+1, echo=echo)

    for key in ('properties', '$defs'):
        members = schema.get(key, {})
        if not isinstance(members, dict) or not all(child(v) for v in members.values()):
            return False
    for key in ('anyOf', 'allOf', 'oneOf'):
        children = schema.get(key, ())
        if not isinstance(children, (list, tuple)):
            return False
        if not all(child(value) for value in children):
            return False
    return 'items' not in schema or child(schema['items'])


_ArgumentBinding = namedtuple('_ArgumentBinding', 'schema advisory output strict')


_PEER_FIELDS = (
    ('object', {'properties', 'required', 'additionalProperties'}),
    ('array', {'items', 'minItems', 'maxItems'}),
    ('string', {'minLength', 'maxLength', 'format', 'pattern'}))
_NUMERIC_FIELDS = {'minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'multipleOf'}


def _peer_keywords(node, kinds, rid, root, nodes, targets, totals, *, result):
    # Invalid annotations, bounds or enum values also cause a fallback.
    # Union and reference nodes can carry object keywords without a
    # type or properties. StrictDefaults leaves those keywords untouched.
    def number(value):
        # Local history pages preserve the exact token as Decimal. Treating
        # it as an unknown type would silently drop implicit required fields.
        return (type(value) is int or type(value) is float and math.isfinite(value)
                or type(value) is Decimal and value.is_finite())

    def integer(value):
        if type(value) is Decimal:
            return value.is_finite() and value == value.to_integral_value()
        return type(value) is int or type(value) is float and value.is_integer()

    def enum_key(value):
        # Schema equality recurses into arrays and objects. Preserve exact
        # numeric equality without changing the serialization of checkpoints.
        if number(value):
            return 'number', Decimal(str(value)) if type(value) is float else value
        if isinstance(value, Mapping):
            return 'object', frozenset((k, enum_key(v)) for k, v in value.items())
        if isinstance(value, (list, tuple)):
            return 'array', tuple(enum_key(v) for v in value)
        if value is None or type(value) in (bool, str):
            return type(value), value
        raise ResponseStreamProtocolError('Invalid enum', rid)

    for field, value in node.items():
        if field not in _DEFAULT_KEYS:
            return False
        if kinds and any(kind not in kinds and field in keys for kind, keys in _PEER_FIELDS):
            return False
        if field == '$ref':
            try:
                target = _schema_ref(root, value)
            except (KeyError, ValueError, IndexError, TypeError):
                return False
            if id(target) not in nodes:
                return False
            targets[id(node)] = target
        elif field == 'additionalProperties':
            if value is not False and not (result and isinstance(value, (dict, bool))):
                return False
        elif field == 'required':
            if (not isinstance(value, list) or not all(isinstance(k, str) for k in value)
                    or len(set(value)) != len(value)):
                return False
        elif field in ('title', 'description', '$comment', '$schema', 'pattern'):
            if not isinstance(value, str):
                return False
        elif field == 'format':
            if value not in ('date', 'time', 'date-time', 'duration', 'uuid', 'ipv4', 'ipv6', 'email', 'hostname'):
                return False
        elif field == 'examples':
            if not isinstance(value, list):
                return False
        elif field in _NUMERIC_FIELDS:
            if kinds and 'number' not in kinds and 'integer' not in kinds:
                return False
            if not number(value) or field == 'multipleOf' and value <= 0:
                return False
        elif field in ('minLength', 'maxLength', 'minItems', 'maxItems'):
            if not integer(value) or value < 0:
                return False
            if value > 2147483647:
                raise ResponseStreamProtocolError('Registered tool schema capacity exceeded', rid)
        elif field in ('enum', 'const'):
            values = value if field == 'enum' else [value]
            if not isinstance(values, list) or not values:
                return False
            if field == 'enum':
                totals['enums'] += len(values)
                if totals['enums'] > 1000:
                    return False
            width = sum(len(v) for v in values if isinstance(v, str))
            if len(values) > 250 and width > 15000:
                return False
            totals['characters'] += width
            seen = set()
            for item in values:
                if kinds:
                    kind = 'number' if number(item) else {
                        bool: 'boolean', str: 'string', list: 'array',
                        dict: 'object', type(None): 'null'}.get(type(item))
                    if kind not in kinds and not ('integer' in kinds and integer(item)):
                        return False
                if len(values) > 1:
                    seen.add(enum_key(item))
            if len(values) > 1 and len(seen) != len(values):
                return False
    if totals['characters'] > 120000:
        return False
    if not result and ('properties' in node or 'object' in kinds and not node.keys() & {'anyOf', '$ref'}):
        if (node.get('additionalProperties') is not False or
                set(node.get('required', ())) != node.get('properties', {}).keys()):
            return False
    if not result and 'array' in kinds and not node.keys() & {'items', 'anyOf', '$ref'}:
        return False
    return all(node.get('min'+suffix, 0) <= node.get('max'+suffix, 2147483647)
               for suffix in ('Length', 'Items'))


def _valid_schema_graph(root, rid, *, result=False):
    """Match Collect, Definition and Depth in order, including the first failure."""
    nodes, targets = {}, {}
    capacity = ResponseStreamProtocolError('Registered tool schema capacity exceeded', rid)
    props = 0
    totals = dict(enums=0, characters=0)

    def collect(node, depth=0):
        nonlocal props
        # A boolean subschema occupies a distinct location. Only this private
        # copy uses placeholders for references. Value checks use the original.
        if result and type(node) is bool:
            node = {}
        if not isinstance(node, dict):
            return None
        if depth > 64 or len(nodes) >= 20000:
            raise capacity
        nodes[id(node)] = node
        # Descend into the maps before inspecting anyOf. A child capacity
        # error and a parent's ordinary inference fallback are not equivalent.
        for field in ('properties', '$defs'):
            members = node.get(field, {})
            if not isinstance(members, dict):
                return None
            if field == 'properties':
                props += len(members)
                if props > 5000:
                    return None
            for name, child in members.items():
                if not isinstance(name, str):
                    return None
                totals['characters'] += len(name)
                members[name] = collect(child, depth+1)
                if members[name] is None:
                    return None
        if 'anyOf' in node:
            choices = node['anyOf']
            if not isinstance(choices, list) or not choices:
                return None
            for index, child in enumerate(choices):
                choices[index] = collect(child, depth+1)
                if choices[index] is None:
                    return None
        if 'items' in node:
            node['items'] = collect(node['items'], depth+1)
            if node['items'] is None:
                return None
        if result and isinstance(node.get('additionalProperties'), dict):
            if collect(node['additionalProperties'], depth+1) is None:
                return None
        return node

    if not isinstance(root, dict) or collect(root) is None:
        return False
    for node in nodes.values():
        if not _schema_types(node, result=result):
            return False
        kinds = node.get('type', ())
        if isinstance(kinds, str):
            kinds = (kinds,)
        if not _peer_keywords(node, kinds, rid, root, nodes, targets, totals, result=result):
            return False
    effective = root
    chain = set()
    while id(effective) in targets:
        if len(chain) >= 64:
            raise capacity
        if id(effective) in chain:
            return False
        chain.add(id(effective))
        effective = targets[id(effective)]
    if not result and (effective.get('type') != 'object' or 'anyOf' in effective):
        return False
    active, seen = set(), {}

    def visit(node, depth):
        key = id(node)
        if key in active:
            return True
        if len(active) >= 64:
            raise capacity
        if depth > (64 if result else 10):
            return False
        if seen.get(key, -1) >= depth:
            return True
        seen[key] = depth
        active.add(key)
        if key in targets and not visit(targets[key], depth):
            return False
        if not all(visit(n, depth) for n in node.get('anyOf', ())):
            return False
        if not all(visit(n, depth + 1) for n in node.get('properties', {}).values()):
            return False
        if 'items' in node and not visit(node['items'], depth + 1):
            return False
        if isinstance(node.get('additionalProperties'), dict) and not visit(node['additionalProperties'], depth + 1):
            return False
        active.remove(key)
        return True

    return visit(root, 0)


def _declaration_schema(value, rid, *, result):
    """Validate declarations on a wire copy, without synthesizing required fields."""
    if not _valid_schema_graph(_schema_numbers(value, rid), rid, result=result):
        raise ResponseStreamProtocolError('Invalid registered tool schema', rid)


def _argument_binding(tool, rid):
    """Freeze locally derived Responses defaults before reading any events."""
    params, strict = _field(tool, 'parameters'), _field(tool, 'strict')
    if strict is not None and type(strict) is not bool:
        raise ResponseStreamProtocolError('Invalid function strictness', rid)
    if params is None:
        params = dict(type='object', properties={}, additionalProperties=False)
    if not isinstance(params, Mapping):
        raise ResponseStreamProtocolError('Invalid function parameters', rid)
    output = _field(tool, 'output_schema')
    if strict is None:
        # Normalization can fail partway through a nested open schema.
        # Keep the original contract intact in that case.
        # The wire expands shared nodes and converts tuples to arrays.
        normalized = _schema_numbers(params, rid)
        if _search_defaults(normalized) and _valid_schema_graph(normalized, rid):
            return _ArgumentBinding(normalized, False, output, True)
    # A failed inference keeps the existing local checks for this function,
    # but cannot make other declarations strict.
    return _ArgumentBinding(deepcopy(dict(params)), strict is False, output, strict is True)


def _function_pin(strict, params, output, rid):
    return _tool_digest([strict, _schema_numbers(params, rid), _schema_numbers(output, rid)], rid).hex()


def _discovery_pin(tool, rid):
    """Hash public constraints only. Never retain MCP connection details."""
    family = _field(tool, 'type')
    if family == 'mcp':
        fields = ('server_description', 'allowed_tools', 'require_approval')
        return _tool_digest([_field(tool, key) for key in fields], rid).hex()
    if family != 'function':
        return _tool_digest(_field(tool, 'format'), rid).hex() if family == 'custom' else None
    strict, params, output = (_field(tool, key) for key in ('strict', 'parameters', 'output_schema'))
    if (strict is not None and type(strict) is not bool) or any(
            value is not None and not isinstance(value, Mapping) for value in (params, output)):
        raise ResponseStreamProtocolError('Invalid discovered function constraints', rid)

    return _function_pin(strict, params, output, rid)


def _submitted_projection(tool, rid, identity, binding):
    """Compute the public contract from the original request only."""
    raw = _discovery_pin(tool, rid)
    if _field(tool, 'type') != 'function':
        return identity, raw, False, ()
    strict, output = _field(tool, 'strict'), _field(tool, 'output_schema')
    binding = binding or _argument_binding(tool, rid)
    implicit = strict is None and binding.strict
    schema = binding.schema
    if implicit:
        # Only the generated required lists are order independent.
        schema = deepcopy(schema)
        _search_defaults(schema, echo='derive')
    effective = _function_pin(binding.strict, schema, output, rid)
    slim = [raw]
    if _field(tool, 'parameters') is None and strict is None:
        empty = dict(type='object', properties={}, additionalProperties=False)
        slim.append(_function_pin(None, empty, output, rid))
    return identity, effective, implicit, tuple(slim)


def _returned_projection(tool, rid, identity):
    """Keep only public digests, including a verified implicit-order variant."""
    exact = _discovery_pin(tool, rid)
    ordered = None
    params = _field(tool, 'parameters')
    if _field(tool, 'type') == 'function' and _field(tool, 'strict') is True and params is not None:
        schema = _schema_numbers(params, rid)
        if _search_defaults(schema, echo='verify'):
            ordered = _function_pin(True, schema, _field(tool, 'output_schema'), rid)
    return identity, exact, ordered


def _matches_projection(actual, expected, native):
    identity, exact, ordered = actual
    original, effective, implicit, slim = expected
    return identity == original and (exact == effective or (implicit and ordered == effective)
                                     or (not native and exact in slim))


def _mcp_target_pin(tool, rid, echo):
    # PlanResponsesMcpDefinition removes credentials but preserves one target.
    # A redacted request may lack that target. Never keep its plaintext here.
    extra = None if isinstance(tool, Mapping) else getattr(tool, 'model_extra', None)

    def supplied(key):
        return _progress_has(tool, key) or isinstance(extra, Mapping) and key in extra

    if (any(supplied(k) for k in ('async', 'async_'))
            or echo and any(supplied(k) for k in ('authorization', 'headers'))):
        raise ResponseStreamProtocolError('Invalid MCP declaration fields', rid)
    targets = [(k, _field(tool, k)) for k in ('server_url', 'connector_id', 'tunnel_id') if supplied(k)]
    if not targets:
        return None
    if len(targets) != 1 or not isinstance(targets[0][1], str) or not targets[0][1]:
        raise ResponseStreamProtocolError('Invalid MCP target', rid)
    return _tool_digest(targets[0], rid).hex()


def _tool_rows(tools, response_id, *, discovered=False, schemas=None, deferred_rows=None,
               client_tools=None, echo=False):
    """Take parameter schemas only from submitted declarations, never from events."""
    rows = []
    if not isinstance(tools, (list, tuple)) or len(tools) > 128:
        raise ResponseStreamProtocolError('Invalid discovery tool list', response_id)
    for group in tools:
        namespace = _field(group, 'type') == 'namespace'
        space = _field(group, 'name') if namespace else None
        children = _field(group, 'tools') if namespace else [group]
        if namespace and (not isinstance(space, str) or not space
                          or not isinstance(children, (list, tuple)) or not children):
            raise ResponseStreamProtocolError('Invalid discovery namespace', response_id)
        for tool in children:
            family = _field(tool, 'type')
            if family not in ('function', 'custom', 'mcp'):
                if discovered or namespace:
                    raise ResponseStreamProtocolError('Unexpected discovered tool type', response_id)
                continue
            name = _field(tool, 'server_label' if family == 'mcp' else 'name')
            callers = _field(tool, 'allowed_callers')
            if callers is None:
                callers = ('direct',)
            asynchronous = _field(tool, 'async')
            if asynchronous is None:
                asynchronous = _field(tool, 'async_')
            deferred = _field(tool, 'defer_loading')
            if (not isinstance(name, str) or not name or (namespace and family == 'mcp')
                    or not isinstance(callers, (list, tuple)) or not 1 <= len(callers) <= 2
                    or any(k not in ('direct', 'programmatic') for k in callers)
                    or len(set(callers)) != len(callers)
                    or any(v is not None and type(v) is not bool for v in (asynchronous, deferred))):
                raise ResponseStreamProtocolError('Invalid discovery declaration', response_id)
            if schemas is not None and family == 'function':
                schemas[name, space] = _argument_binding(tool, response_id)
            row = (family, name, space, 'direct' in callers, 'programmatic' in callers,
                   bool(asynchronous), bool(deferred))
            if client_tools is not None or discovered or (deferred_rows is not None and deferred):
                if (_call_async(tool, response_id) is None or
                        (_progress_has(tool, 'defer_loading') and deferred is None)):
                    raise ResponseStreamProtocolError('Invalid client tool flag', response_id)
                group_text = _field(group, 'description') if namespace else None
                description = _field(tool, 'server_description' if family == 'mcp' else 'description')
                identity = _tool_digest([row, group_text, description], response_id).hex()
                target = (_mcp_target_pin(tool, response_id, echo or discovered)
                          if family == 'mcp' else None)
                if echo or discovered:
                    projection = _returned_projection(tool, response_id, identity)
                else:
                    binding = schemas.get((name, space)) if schemas is not None else None
                    projection = _submitted_projection(tool, response_id, identity, binding)
                if client_tools is not None:
                    client_tools.append((projection, target))
                if deferred_rows is not None and deferred:
                    deferred_rows.append((row, projection, target))
            rows.append((row, projection, target) if discovered else row)
    return tuple(rows)


def _supplied_fields(value, rid, label='client action'):
    # SDK models can synthesize absent optional fields. Compare supplied fields only.
    if isinstance(value, Mapping):
        return value
    names = getattr(value, 'model_fields_set', None)
    if names is None:
        names = getattr(value, '__fields_set__', None)
    if not isinstance(names, (set, frozenset)):
        raise ResponseStreamProtocolError('Invalid ' + label + ' object', rid)
    return {name: _field(value, name) for name in names}


def _computer_declaration(tool, rid):
    fields = _supplied_fields(tool, rid)
    if fields == {'type': 'computer'}:
        return 'computer', None, None
    width, height = fields.get('display_width'), fields.get('display_height')
    if (fields.get('type') != 'computer_use_preview'
            or set(fields) != {'type', 'environment', 'display_width', 'display_height'}
            or fields.get('environment') not in ('windows', 'mac', 'linux', 'ubuntu', 'browser')
            or not all(_pixel(v) and v > 0 for v in (width, height))):
        raise ResponseStreamProtocolError('Invalid computer tool declaration', rid)
    return 'computer_use_preview', width, height


def _pixel(value):
    return type(value) in (float, int) and -(2**53) < value < 2**53 and int(value) == value


def _computer_snapshot(item, rid, catalog):
    # Freeze the ordered actions and checks. The SDK may reuse the same
    # object for a later event. A screenshot is a separate client result.
    view = _output_view(item, rid)
    if (not _conversation_shape(view, _OUTPUT_SHAPES['computer_call'])
            or not _application_id(view['id']) or not _application_id(view['call_id'])
            or ('action' in view and 'actions' in view)):
        raise ResponseStreamProtocolError('Invalid computer call', rid)
    family = 'computer_use_preview' if 'action' in view else 'computer' if 'actions' in view else None
    actions = [view['action']] if 'action' in view else view.get('actions', [])
    checks = view['pending_safety_checks']
    if ((view['status'] == 'completed' and not actions)
            or any(not _short_text(t['id'], 1024) for t in checks)
            or len({t['id'] for t in checks}) != len(checks)):
        raise ResponseStreamProtocolError('Invalid computer actions or safety checks', rid)
    declared = catalog.computer if catalog else None
    if family and declared and family != declared[0]:
        raise ResponseStreamProtocolError('Computer call differs from declaration', rid)
    width, height = declared[1:] if declared else (None, None)
    for action in actions:
        if (('path' in action and not action['path'])
                or (action['type'] == 'keypress' and not action['keys'])
                or any(not key for key in action.get('keys') or ())
                or any(not _pixel(action[k]) for k in ('scroll_x', 'scroll_y') if k in action)):
            raise ResponseStreamProtocolError('Invalid computer action', rid)
        for point in action.get('path', [action] if 'x' in action else []):
            x, y = point['x'], point['y']
            if (not _pixel(x) or not _pixel(y) or x < 0 or y < 0
                    or (width is not None and (x >= width or y >= height))):
                raise ResponseStreamProtocolError('Invalid computer coordinates', rid)
    payload = (family, _tool_digest(_schema_numbers(actions, rid), rid).hex() if actions else None,
               _tool_digest(checks, rid).hex() if checks else None)
    return 'computer_call', view['id'], None, view['call_id'], view['status'], payload


def _action_snapshot(item, kind, rid):
    """Freeze the proposed operation without applying it or retaining mutable SDK objects."""
    identifier, call, status = (_field(item, key) for key in ('id', 'call_id', 'status'))
    caller = _field(item, 'caller')
    if (not _short_text(identifier, 1024) or not _short_text(call, 256)
            or status not in ('in_progress', 'completed', 'incomplete')):
        raise ResponseStreamProtocolError('Invalid client action identity', rid)

    def text(value):
        return value == '' or (_short_text(value, 4 * 1024 * 1024) and '\0' not in value)

    parent = None
    if kind == 'apply_patch_call':
        if caller is not None:
            fields = _supplied_fields(caller, rid)
            if fields.get('type') == 'program':
                parent = fields.get('caller_id')
                if set(fields) != {'type', 'caller_id'} or not _short_text(parent, 256):
                    raise ResponseStreamProtocolError('Invalid patch parent', rid)
            elif fields != {'type': 'direct'}:
                raise ResponseStreamProtocolError('Invalid patch caller', rid)
        op = _supplied_fields(_field(item, 'operation'), rid)
        action, path, diff = (op.get(key) for key in ('type', 'path', 'diff'))
        delete = action == 'delete_file'
        if (not text(path) or not path or action not in ('create_file', 'update_file', 'delete_file')
                or set(op) != ({'type', 'path'} if delete else {'type', 'path', 'diff'})
                or (not delete and not text(diff))):
            raise ResponseStreamProtocolError('Invalid patch operation', rid)
        payload = (action, path, diff)
    else:
        action = _supplied_fields(_field(item, 'action'), rid)
        command, env, timeout = (action.get(k) for k in ('command', 'env', 'timeout_ms'))
        if (caller is not None or action.get('type') != 'exec'
                or set(action) - {'type', 'command', 'env', 'timeout_ms', 'user', 'working_directory'}
                or not isinstance(command, list) or not all(map(text, command))
                or (status == 'completed' and (not command or not command[0]))
                or not isinstance(env, Mapping) or not all(text(k) and text(v) for k, v in env.items())
                or (timeout is not None and (type(timeout) not in (int, float)
                    or not -(2**53) < timeout < 2**53 or timeout != int(timeout)))
                or any(action.get(k) is not None and not text(action[k]) for k in ('user', 'working_directory'))):
            raise ResponseStreamProtocolError('Invalid local shell action', rid)
        payload = (tuple(command), tuple(sorted(env.items())), timeout,
                   action.get('user'), action.get('working_directory'))
    return kind, identifier, parent, call, status, payload


_PROGRAM_CONTENT = 'q4t_program_content_v1\n'
_PNG_HEADER = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
_PNG_END = b'\x00\x00\x00\x00IEND\xaeB\x60\x82'


def _program_media(payload, rid):
    """Check the published form after FileExpansion. Never dereference a source."""
    if not payload.startswith(_PROGRAM_CONTENT):
        return

    def invalid():
        raise ResponseStreamProtocolError('Invalid program media', rid)

    def image(url, *, frame=False):
        if not isinstance(url, str):
            invalid()
        header, _, body = url.partition(',')
        data = _canonical_bytes(body, 4 * 1024 * 1024, rid, 'program media')
        if header == 'data:image/png;base64':
            if (len(data) < 45 or not data.startswith(_PNG_HEADER)
                    or (frame and not data.endswith(_PNG_END))):
                invalid()
        elif frame:
            invalid()
        elif header == 'data:image/jpeg;base64' and data.startswith(b'\xff\xd8\xff'):
            return
        elif header == 'data:image/gif;base64' and data.startswith((b'GIF87a', b'GIF89a')):
            return
        else:
            invalid()

    parts = _receipt_json(payload[len(_PROGRAM_CONTENT):], rid, 'program media', list)
    if len(parts) > 256:
        invalid()
    for part in parts:
        if not isinstance(part, dict):
            invalid()
        kind = part.get('type')
        detail = part.get('detail', 'auto')
        if kind == 'input_text':
            if set(part) != {'type', 'text'} or not isinstance(part['text'], str):
                invalid()
        elif kind == 'input_image':
            if (set(part) - {'type', 'detail', 'image_url'}
                    or detail not in ('auto', 'low', 'high', 'original')):
                invalid()
            image(part.get('image_url'))
        elif kind == 'input_video_frames':
            frames, times = part.get('video_frames'), part.get('video_timestamps')
            if (set(part) - {'type', 'detail', 'video_frames', 'video_timestamps'}
                    or detail not in ('auto', 'low', 'high')
                    or not isinstance(frames, list) or not isinstance(times, list)
                    or not 2 <= len(frames) == len(times) <= 16):
                invalid()
            previous = -1
            for url, time in zip(frames, times):
                if not isinstance(time, Decimal) or not 0 <= time <= 86400:
                    invalid()
                seconds = float(time)
                if seconds <= previous or (time and not seconds):
                    invalid()
                previous = seconds
                image(url, frame=True)
        else:
            invalid()


def _web_host(value, rid):
    """Check the normalized form emitted by file_detail::Url::Text, without fetching it."""
    def invalid():
        raise ResponseStreamProtocolError('Invalid web search URL', rid)

    if (not isinstance(value, str) or not 1 <= len(value) <= 8193
            or re.search(r'[^\x21-\x7e]|[#\\]', value)):
        invalid()
    match = re.fullmatch(r'https?://(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::([0-9]+))?/.*', value)
    if not match:
        invalid()
    host, port = match.groups()
    if port is not None:
        digits = port.lstrip('0')
        if not digits or len(digits) > 5 or int(digits) > 65535:
            invalid()
    if host.startswith('['):
        host = host[1:-1]
        try:
            socket.inet_pton(socket.AF_INET6, host)
        except OSError:
            invalid()
    else:
        if len(host) > 253:
            invalid()
        host = host.removesuffix('.')
        if any(not 1 <= len(label) <= 63 or label.startswith('-') or label.endswith('-')
               for label in host.split('.')):
            invalid()
    return host


def _web_limit(tool, rid):
    def invalid():
        raise ResponseStreamProtocolError('Invalid web search limits', rid)

    def domains(key):
        names = _field(_field(tool, 'filters'), key)
        if names is None:
            return ()
        if not isinstance(names, (tuple, list)) or len(names) > 100:
            invalid()
        if any(not _short_text(name, 253) or re.search(r'[^A-Za-z0-9.-]', name) for name in names):
            invalid()
        return tuple(_web_host('https://' + name.lower() + '/', rid) for name in names)

    size = _field(tool, 'search_context_size')
    types = _field(tool, 'search_content_types')
    settings = _field(tool, 'image_settings')
    count, caption = _field(settings, 'max_results'), _field(settings, 'caption')
    count = 10 if count is None else count
    pages = {'low': 4, 'medium': 8, 'high': 16}
    if ((size is not None and (not isinstance(size, str) or size not in pages))
            or (types is not None and not isinstance(types, (list, tuple)))
            or type(count) not in (int, float) or not 1 <= count <= 128 or count != int(count)
            or (caption is not None and type(caption) is not bool)):
        invalid()
    preview = _field(tool, 'type').startswith('web_search_preview')
    return (preview, pages.get(size, 8), count if types and 'image' in types else 0,
            caption is True, domains('allowed_domains'), domains('blocked_domains'),
            types is None or 'text' in types)


def _web_receipt(item, rid, catalog, projection):
    """Bind the opening action separately from the two independently selected result lists."""
    def invalid():
        raise ResponseStreamProtocolError('Invalid web search receipt', rid)

    if (not catalog.web_limits and catalog.has_input and catalog.client_catalog_complete
            and catalog.known_prefix):
        raise ResponseStreamProtocolError('Undeclared web search', rid)
    action = _supplied_fields(_field(item, 'action'), rid, 'web action')
    kind, status = action.get('type'), _field(item, 'status')
    complete = status == 'completed'
    if status not in ('in_progress', 'searching', 'completed', 'failed', 'incomplete'):
        invalid()
    sources = action.get('sources')
    results = _field(item, 'results')
    hosts, urls, images = set(), None, None
    if kind == 'search':
        queries = action.get('queries')
        if (set(action) - {'type', 'query', 'queries', 'sources'}
                or not isinstance(queries, list) or not 1 <= len(queries) <= 16
                or action.get('query') != queries[0]
                or any(not _short_text(q, 16384) or '\0' in q for q in queries)
                or sum(len(q.encode()) for q in queries) > 16384):
            invalid()
        command = [kind, queries]
        if projection is not None and ('web_search_call.action.sources' in projection) != (sources is not None):
            invalid()
        if sources is not None:
            if not isinstance(sources, list) or len(sources) > 16 or (sources and not complete):
                invalid()
            urls = []
            for entry in sources:
                source = _supplied_fields(entry, rid, 'web source')
                if set(source) != {'type', 'url'} or source['type'] != 'url':
                    invalid()
                hosts.add(_web_host(source['url'], rid))
                urls.append(source['url'])
    elif kind in ('open_page', 'find_in_page'):
        expected = {'type', 'url'} if kind == 'open_page' else {'type', 'url', 'pattern'}
        if set(action) != expected:
            invalid()
        hosts.add(_web_host(action['url'], rid))
        pattern = action.get('pattern')
        if kind == 'find_in_page' and (not _short_text(pattern, 4096) or '\0' in pattern):
            invalid()
        command = [kind, action['url'], pattern]
    else:
        invalid()
    identity = _json_digest(command, rid, 'web action').hex()
    if not complete:
        if results is not None:
            invalid()
        return identity, None
    if projection is not None and ('web_search_call.results' in projection) != (results is not None):
        invalid()
    captions = False
    if results is not None:
        if not isinstance(results, list) or len(results) > 128:
            invalid()
        dimensions = _WEB_DIMENSIONS
        fields = {'type', 'image_url', 'source_website_url', 'caption', 'thumbnail_url', *dimensions}
        images = []
        for entry in results:
            image = _supplied_fields(entry, rid, 'web image')
            if set(image) - fields or image.get('type') != 'image_result':
                invalid()
            page, src, caption = (image.get(k) for k in ('source_website_url', 'image_url', 'caption'))
            hosts.add(_web_host(page, rid))
            hosts.add(_web_host(src, rid))
            if urls is not None and page not in urls:
                invalid()
            if caption is not None:
                if not _short_text(caption, 4096) or '\0' in caption:
                    invalid()
                captions = True
            if image.get('thumbnail_url') is not None:
                _web_host(image['thumbnail_url'], rid)
            for key in dimensions:
                value = image.get(key)
                if value is not None and (type(value) not in (int, float)
                                          or not abs(value) < 2**53 or int(value) != value):
                    invalid()
            images.append(dict(image))

    # PageContext emits the images of each distinct source in order. A
    # redirect can change the page URL of an open or find operation.
    origins = []
    for image in images or ():
        page = image['source_website_url']
        if not origins or origins[-1] != page:
            origins.append(page)
    if len(set(origins)) != len(origins) or (kind != 'search' and len(origins) > 1):
        invalid()
    if urls is not None:
        displayed = set(origins)
        if len(set(urls)) != len(urls) or [u for u in urls if u in displayed] != origins:
            invalid()

    def permits(limit):
        preview, pages, count, can_caption, allowed, blocked, text = limit
        if catalog.action_choices is not None and not any(
                k in _WEB_SEARCH_TYPES and k.startswith('web_search_preview') == preview
                for k in catalog.action_choices):
            return False
        if max(len(urls or ()), len(origins)) > pages or len(images or ()) > count or (captions and not can_caption):
            return False
        # With no text the server skips pages lacking an accepted image.
        if not text and urls is not None and (len(urls) > count or images is not None and urls != origins):
            return False
        for host in hosts:
            def matches(domain):
                return host == domain or host.endswith('.' + domain)
            if (allowed and not any(map(matches, allowed))) or any(map(matches, blocked)):
                return False
        return True

    if catalog.web_limits and not any(map(permits, catalog.web_limits)):
        invalid()
    return identity, _json_digest([urls, images], rid, 'web results').hex()


def _check_web_citations(resource, rid, catalog):
    output = _field(resource, 'output')
    if not isinstance(output, list) or not any(_field(t, 'type') == 'web_search_call' for t in output):
        return
    # Prior turns and opened pages (including redirects) can supply other URLs.
    known = catalog.closed and catalog.has_input and not catalog.prior_web
    urls = set()
    for item in output:
        kind = _field(item, 'type')
        if kind == 'web_search_call' and _field(item, 'status') == 'completed':
            sources = _field(_field(item, 'action'), 'sources')
            if sources is None:
                known = False
            else:
                urls.update(_field(source, 'url') for source in sources)
        parts = _field(item, 'content')
        if kind != 'message' or not isinstance(parts, list):
            continue
        for part in parts:
            text, refs = _field(part, 'text'), _field(part, 'annotations')
            if not isinstance(refs, list):
                continue
            seen = set()
            for ref in refs:
                if _field(ref, 'type') != 'url_citation':
                    continue
                url, start, end = (_field(ref, k) for k in ('url', 'start_index', 'end_index'))
                _web_host(url, rid)
                marker = '[source](<' + url.replace('<', '%3C').replace('>', '%3E') + '>)'
                if (not _valid_sequence(start) or not _valid_sequence(end) or end != start + len(marker)
                        or not isinstance(text, str) or not text.startswith(marker, start)
                        or start in seen or (known and url not in urls)):
                    raise ResponseStreamProtocolError('Invalid web search citation', rid)
                seen.add(start)


def _search_file_id(value):
    return isinstance(value, str) and re.fullmatch(r'file_[a-zA-Z0-9_-]{0,123}', value) is not None


def _check_file_citations(resource, rid):
    """Bind native [file:...] markers to preceding searches in output order."""
    output = _field(resource, 'output')
    if not isinstance(output, list) or not any(_field(t, 'type') == 'file_search_call' for t in output):
        return
    # A hidden page cannot establish membership. File identity is still
    # immutable across all visible chunks and citations of this response.
    sources, hidden = {}, False

    def remember(file_id, filename):
        if sources.setdefault(file_id, filename) != filename:
            raise ResponseStreamProtocolError('Conflicting file search names', rid)

    for item in output:
        kind = _field(item, 'type')
        if kind == 'file_search_call' and _field(item, 'status') == 'completed':
            rows = _field(item, 'results')
            if rows is None:
                hidden = True
            else:
                for row in rows:
                    remember(_field(row, 'file_id'), _field(row, 'filename'))
        parts = _field(item, 'content')
        if kind != 'message' or not isinstance(parts, list):
            continue
        for part in parts:
            text, refs = _field(part, 'text'), _field(part, 'annotations')
            if not isinstance(refs, list):
                continue
            last = 0
            for ref in refs:
                if _field(ref, 'type') != 'file_citation':
                    continue
                file_id, filename, end = (_field(ref, k) for k in ('file_id', 'filename', 'index'))
                if (not isinstance(text, str) or not _search_file_id(file_id)
                        or not _short_text(filename, 1024) or not _valid_sequence(end)
                        or end > len(text) or (not hidden and file_id not in sources)):
                    raise ResponseStreamProtocolError('Invalid file search citation', rid)
                remember(file_id, filename)
                marker = '[file:' + file_id + ']'
                start = end - len(marker)
                if start < last or text[start:end] != marker:
                    raise ResponseStreamProtocolError('Invalid file search citation span', rid)
                last = end


def _tool_projection(retrieval_include, probabilities):
    if probabilities is None:  # No original request. Still check shape and event identity.
        return None
    # The server retains search evidence even when the create projection hides it.
    selectors = probabilities.include if retrieval_include is None else retrieval_include
    return frozenset(selectors or ())


def _file_filter(value, rid, *, wire=False, local=False):
    """Freeze the native vector predicate. An absent key never matches."""
    if value is None:
        return lambda attrs: True
    remaining, nodes = 65536, 256

    def invalid():
        raise ResponseStreamProtocolError('Invalid file search filter', rid)

    def scalar(v):
        if type(v) in (str, bool, int):
            return v
        if not wire and type(v) is Decimal and v.is_finite():
            # Local history retains the exact operand. The native filter
            # compares decimals, even when both values round to one float.
            return v
        if type(v) is float and math.isfinite(v):
            return Decimal(str(v))
        invalid()

    def compile_filter(spec, depth):
        nonlocal remaining, nodes
        nodes -= 1
        if depth > 16 or nodes < 0:
            invalid()
        row = _supplied_fields(spec, rid, 'file search filter')
        op = row.get('type', 'eq')
        if op in ('and', 'or'):
            children = row.get('filters')
            if set(row) != {'type', 'filters'} or not isinstance(children, (tuple, list)):
                invalid()
            tests = [compile_filter(child, depth + 1) for child in children]
            combine = all if op == 'and' else any
            return lambda attrs: combine(test(attrs) for test in tests)
        key = row.get('key')
        if (not isinstance(key, str) or 'value' not in row or set(row) - {'type', 'key', 'value'}
                or op not in ('eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'nin')):
            invalid()
        operand = row['value']
        member = op in ('in', 'nin')
        if member and (not isinstance(operand, (list, tuple)) or len(operand) > 128):
            invalid()
        try:
            cost = 64 + len(key.encode())
            remaining -= cost
            original = operand if member else (operand,)
            values = tuple(scalar(v) for v in original)
            for v in original:
                if member:
                    if type(v) is bool:
                        invalid()
                    remaining -= cost
                if isinstance(v, str):
                    remaining -= len(v.encode())
                elif (wire or local) and type(v) in (int, float, Decimal):
                    # Charge submitted SDK numbers and retained operands, never
                    # the rounded float of a recovered input-page decimal.
                    size = len(str(v)) if type(v) is Decimal else len(json.dumps(v))
                    if size > 16384:
                        invalid()
                    remaining -= size
        except UnicodeError:
            invalid()
        if remaining < 0:
            invalid()

        def matches(attrs):
            if attrs is None or key not in attrs:
                return False
            actual = scalar(attrs[key])
            if member:
                found = type(actual) is not bool and actual in values
                return found if op == 'in' else not found
            expected = values[0]
            if ((type(actual) is bool) != (type(expected) is bool)
                    or (type(actual) is str) != (type(expected) is str)):
                return op == 'ne'
            if op == 'eq':
                return actual == expected
            if op == 'ne':
                return actual != expected
            if op == 'gt':
                return actual > expected
            if op == 'gte':
                return actual >= expected
            if op == 'lt':
                return actual < expected
            return actual <= expected

        return matches

    return compile_filter(value, 0)


def _file_limit(tool, rid, *, wire=False, local=False):
    limit = _field(tool, 'max_num_results')
    threshold = _field(_field(tool, 'ranking_options'), 'score_threshold')
    limit = 10 if limit is None else limit
    threshold = 0 if threshold is None else threshold
    # Only local Responses history can carry Decimal. Keep the direct
    # vector search request restricted to SDK-serializable numbers.
    if not wire and type(limit) is Decimal and limit.is_finite() and 1 <= limit <= 50 and int(limit) == limit:
        limit = int(limit)
    local_floor = not wire and type(threshold) is Decimal and threshold.is_finite()
    if (type(limit) not in (int, float) or not 1 <= limit <= 50 or int(limit) != limit
            or not (local_floor or type(threshold) in (int, float)) or not 0 <= threshold <= 1):
        raise ResponseStreamProtocolError('Invalid file search limits', rid)
    stores = _field(tool, 'vector_store_ids')
    if isinstance(stores, (list, tuple)) and not stores:
        limit = 0
    return limit, threshold, _file_filter(_field(tool, 'filters'), rid, wire=wire, local=local)


def _vector_queries(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= 16
            or not all(_short_text(q, 65536) for q in value) or sum(len(q.encode()) for q in value) > 65536):
        raise ResponseStreamProtocolError('Invalid vector search queries', None)
    return tuple(value)


def prepare_vector_search(request):
    """Freeze native search constraints before sending. The returned reader takes raw JSON text."""
    invalid = 'Invalid vector search request'
    if not isinstance(request, dict) or request.keys() - {
            'query', 'filters', 'rewrite_query', 'ranking_options', 'max_num_results'}:
        raise ResponseStreamProtocolError(invalid, None)
    query = request.get('query')
    expected = _vector_queries([query] if isinstance(query, str) else query)
    rewrite = request.get('rewrite_query', False)
    ranking = request.get('ranking_options', {})
    if (type(rewrite) is not bool or not isinstance(ranking, dict)
            or ranking.keys() - {'ranker', 'score_threshold'}
            or ranking.get('ranker', 'auto') not in ('none', 'auto', 'default-2024-11-15')
            or ranking.get('score_threshold', 0) is None or request.get('max_num_results', 10) is None):
        raise ResponseStreamProtocolError(invalid, None)
    limit, threshold, matches = _file_limit(request, None, wire=True)

    def reject():
        raise ResponseStreamProtocolError('Inconsistent vector search page', None)

    def read(text):
        widths = {}
        page = _receipt_json(text, None, 'vector search', dict, string_bytes=18 << 20, widths=widths)
        if (page.keys() != {'object', 'search_query', 'data', 'has_more', 'next_page'}
                or page['object'] != 'vector_store.search_results.page' or page['has_more'] is not False
                or page['next_page'] is not None or not isinstance(page['data'], list) or len(page['data']) > limit):
            reject()
        queries = _vector_queries(page['search_query'])
        if len(queries) != len(expected) or not rewrite and queries != expected:
            reject()
        previous, last_file, seen = 1, '', {}
        # The visible hits are a lower bound on both corpus admission
        # (encoded attributes) and ranking (queries and per-field costs).
        corpus = 16 << 20
        ranking = corpus - sum(len(q.encode()) for q in queries)
        for row in page['data']:
            if not isinstance(row, dict) or row.keys() != {'file_id', 'filename', 'score', 'attributes', 'content'}:
                reject()
            file, name, score = row['file_id'], row['filename'], row['score']
            if (not isinstance(file, str) or not re.fullmatch(r'file_[A-Za-z0-9_-]{1,123}', file)
                    or not _short_text(name, 1024) or type(score) is not Decimal or not 0 < score <= 1):
                reject()
            number = float(score)
            if (number <= 0 or score not in (Decimal(str(number)), Decimal(format(number, '.17g')))
                    or not threshold <= number <= previous or number == previous and file < last_file):
                reject()
            previous, last_file, row['score'] = number, file, number
            metadata = len(file) + len(name.encode()) + 64  # chunk digest
            corpus -= metadata
            ranking -= metadata
            attrs = row['attributes']
            if attrs is None:
                corpus -= 4
            else:
                if not isinstance(attrs, dict) or len(attrs) > 16:
                    reject()
                corpus -= 2 + max(0, len(attrs) - 1)
                for key, value in attrs.items():
                    if len(key) > 64:
                        reject()
                    ranking -= len(key.encode()) + 64
                    corpus -= len(json.dumps(key, ensure_ascii=False).encode()) + 1
                    if type(value) is Decimal:
                        corpus -= widths[id(value)]
                        ranking -= widths[id(value)]
                        # Native attributes compare exact integers, including
                        # values that round to a different binary64 integer.
                        if value == value.to_integral_value():
                            if value and value.adjusted() >= 16384:
                                reject()
                            attrs[key] = int(value)
                            continue
                        numeric = float(value)
                        if not math.isfinite(numeric) or Decimal(str(numeric)) != value:
                            reject()
                        attrs[key] = numeric
                    elif type(value) is not bool and not (isinstance(value, str) and len(value) <= 512):
                        reject()
                    else:
                        corpus -= len(json.dumps(value, ensure_ascii=False).encode())
                        if isinstance(value, str):
                            ranking -= len(value.encode())
            if not matches(attrs):
                reject()
            # Multiple chunks of the same file share one metadata snapshot.
            identity = (name, None if attrs is None else {k:(type(v), v) for k,v in attrs.items()})
            if seen.setdefault(file, identity) != identity:
                reject()
            content = row['content']
            if (not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict)
                    or content[0].keys() != {'type', 'text'} or content[0]['type'] != 'text'
                    or not _short_text(content[0]['text'], min(corpus, ranking))):
                reject()
            size = len(content[0]['text'].encode())
            ranking -= size
            corpus -= size
        return page

    return read


def _file_receipt(item, rid, catalog, visible):
    """Freeze native file-search evidence without retaining retrieved documents."""
    def invalid():
        raise ResponseStreamProtocolError('Invalid file search receipt', rid)

    if (not catalog.file_limits and catalog.has_input and catalog.client_catalog_complete
            and catalog.known_prefix):
        raise ResponseStreamProtocolError('Undeclared file search', rid)
    status, queries, results = (_field(item, k) for k in ('status', 'queries', 'results'))
    if (not isinstance(queries, list) or len(queries) > 16
            or any(not _short_text(q, 65536) for q in queries)
            or sum(len(q.encode()) for q in queries) > 65536):
        invalid()
    if status != 'completed':
        if results is not None or (status == 'in_progress' and queries):
            invalid()
        if status == 'in_progress':
            return None
    elif not queries or (visible is not None and visible != (results is not None)):
        invalid()
    rows = None
    if results is not None:
        if not isinstance(results, list) or len(results) > 50:
            invalid()
        rows, remaining, minimum = [], 16 << 20, 1
        for result in results:
            row = _supplied_fields(result, rid, 'file search result')
            if set(row) != {'file_id', 'filename', 'text', 'score', 'attributes'}:
                invalid()
            file_id, filename, score = row['file_id'], row['filename'], row['score']
            attrs, text = row['attributes'], row['text']
            if (not _search_file_id(file_id)
                    or not _short_text(filename, 1024) or type(score) not in (int, float)
                    or not 0 <= score <= 1 or not _short_text(text, remaining)):
                invalid()
            if attrs is not None:
                if not isinstance(attrs, Mapping) or len(attrs) > 16:
                    invalid()
                for key, value in attrs.items():
                    if (not isinstance(key, str) or len(key) > 64
                            or not (isinstance(value, str) and len(value) <= 512
                                    or type(value) in (bool, int, float))):
                        invalid()
            body = text.encode()
            remaining -= len(body)
            minimum = min(minimum, score)
            rows.append((file_id, filename, float(score), attrs, hashlib.sha256(body).hexdigest()))
        # The native item carries no declaration index. One whole declaration
        # must explain this page, even if several searches were offered.
        # Compare the SDK's verified score spelling with the original
        # decimal threshold. A binary float alone can round either side.
        def explains(limit, threshold, matches):
            score = Decimal(str(minimum)) if type(threshold) is Decimal else minimum
            return len(rows) <= limit and score >= threshold and all(matches(row[3]) for row in rows)

        if catalog.file_limits and not any(explains(*slot) for slot in catalog.file_limits):
            invalid()
    return _json_digest([queries, rows], rid, 'file search receipt').hex()


def _snapshot_item(item, response_id, catalog=None, projection=None):
    kind, identifier, execution, call, status = (
        _field(item, key) for key in ('type', 'id', 'execution', 'call_id', 'status'))
    if kind == 'computer_call':
        return _computer_snapshot(item, response_id, catalog)
    if kind in _ACTION_TYPES:
        return _action_snapshot(item, kind, response_id)
    if kind in _HOSTED_TYPES:
        if not _short_text(identifier, 1024) or (kind not in _HOSTED_RUNNING and status is not None):
            raise ResponseStreamProtocolError('Invalid hosted snapshot', response_id)
        if kind in ('multi_agent_call', 'multi_agent_call_output') and not catalog.agent_enabled:
            raise ResponseStreamProtocolError('Undeclared multi-agent action', response_id)
        if kind == 'file_search_call':
            visible = None if projection is None else 'file_search_call.results' in projection
            data = _file_receipt(item, response_id, catalog, visible)
        elif kind == 'web_search_call':
            data = _web_receipt(item, response_id, catalog, projection)
        elif kind == 'shell_call_output':
            data = _shell_output(item, response_id)
        elif kind == 'code_interpreter_call':
            data = (_hosted_input(item, kind, response_id), _interpreter_output(item, projection, response_id))
        else:
            data = _hosted_input(item, kind, response_id)
        if kind in ('code_interpreter_call', 'shell_call'):
            catalog.verify_container(item, kind, response_id)
        payload = (_hosted_identity(item, kind, response_id), data)
        return kind, identifier, None, None, status, payload
    if kind in _PROGRAM_TYPES:
        if not _short_text(identifier, 1024) or not _short_text(call, 256):
            raise ResponseStreamProtocolError('Invalid program identity', response_id)
        if kind == 'program':
            code, fingerprint = _field(item, 'code'), _field(item, 'fingerprint')
            if (status is not None or (code != '' and not _short_text(code, 65536))
                    or '\0' in code or not _short_text(fingerprint, 4 * 1024 * 1024)):
                raise ResponseStreamProtocolError('Invalid program snapshot', response_id)
            payload = (code, fingerprint)
        else:
            payload = _field(item, 'result')
            if (status not in ('completed', 'incomplete')
                    or (payload != '' and not _short_text(payload, 4 * 1024 * 1024))):
                raise ResponseStreamProtocolError('Invalid program result', response_id)
            _program_media(payload, response_id)
        return kind, identifier, None, call, status, payload
    if (not _short_text(identifier, 1024) or execution not in ('server', 'client')
            or (execution == 'server' and call is not None)
            or (execution == 'client' and not _short_text(call, 256))):
        raise ResponseStreamProtocolError('Invalid tool search identity', response_id)
    if kind == 'tool_search_output':
        payload = _tool_rows(_field(item, 'tools'), response_id, discovered=True)
    else:
        # Older SDKs keep the field only in model_extra. An explicit null
        # can satisfy a client declaration, but a missing field cannot.
        extra = None if isinstance(item, Mapping) else getattr(item, 'model_extra', None)
        if isinstance(extra, Mapping) and 'arguments' in extra:
            args = extra['arguments']
        elif _progress_has(item, 'arguments'):
            args = _field(item, 'arguments')
        else:
            raise ResponseStreamProtocolError('Missing tool search arguments', response_id)
        try:
            if execution == 'server' and not isinstance(args, Mapping):
                raise ValueError
            payload = json.dumps(_schema_numbers(args, response_id), allow_nan=False, sort_keys=True,
                                 separators=(',', ':'), ensure_ascii=False)
            payload.encode()
        except (TypeError, ValueError, RecursionError):
            raise ResponseStreamProtocolError('Invalid tool search arguments', response_id) from None
    return kind, identifier, execution, call, status, payload


def _mcp_filter(value, rid, *, allow_list=False):
    """Freeze only the public name set and read-only choice."""
    if allow_list and isinstance(value, (tuple, list)):
        names, flag = value, None
    else:
        if (value is not None and not isinstance(value, Mapping)
                and not _has_field(value, 'tool_names') and not _has_field(value, 'read_only')):
            raise ResponseStreamProtocolError('Invalid MCP filter', rid)
        names, flag = _field(value, 'tool_names'), _field(value, 'read_only')
    if ((flag is not None and type(flag) is not bool)
            or (names is not None and (not isinstance(names, (tuple, list)) or len(names) > 256
                                       or any(not _short_text(v, 256) for v in names)))):
        raise ResponseStreamProtocolError('Invalid MCP filter', rid)
    allowed = None if names is None else frozenset(names)
    return lambda name, hint: ((allowed is None or name in allowed)
                               and (flag is None or hint is None or hint == flag))


class _McpPolicy:
    def __init__(self, tool, rid):
        # OpenCatalog compares targets. SamePolicy compares non-null rules.
        self.target = _mcp_target_pin(tool, rid, False)
        self.rules = _tool_digest([_field(tool, k) for k in
                                   ('allowed_tools', 'allowed_callers', 'require_approval')], rid)
        allowed = _field(tool, 'allowed_tools')
        self.allowed = _mcp_filter(allowed, rid, allow_list=True)
        names = allowed if isinstance(allowed, (list, tuple)) else _field(allowed, 'tool_names')
        callers = _field(tool, 'allowed_callers') or ('direct',)
        self.direct = 'direct' in callers
        self.selectable = self.direct and (names is None or bool(names))
        self.programmatic = 'programmatic' in callers
        mode = _field(tool, 'require_approval')
        self.always = self.never = None
        if mode == 'never':
            self.never = _mcp_filter(None, rid)
        elif mode not in (None, 'always'):
            if not isinstance(mode, Mapping) and not any(_has_field(mode, k) for k in ('always', 'never')):
                raise ResponseStreamProtocolError('Invalid MCP approval mode', rid)
            if _field(mode, 'always') is not None:
                self.always = _mcp_filter(_field(mode, 'always'), rid)
            if _field(mode, 'never') is not None:
                self.never = _mcp_filter(_field(mode, 'never'), rid)

    def differs(self, other):
        return self.rules != other.rules or (
            self.target is not None and other.target is not None and self.target != other.target)

    def requires_approval(self, name, hint):
        # ResponsesMcpApprovalRequired gives always priority and defaults to approval.
        if self.always is not None and self.always(name, hint):
            return True
        return self.never is None or not self.never(name, hint)


def _receipt_field(item, key, default=...):
    # SDK 2.8.1 can put optional fields of an output item in
    # model_extra without listing them in model_fields_set.
    extra = None if isinstance(item, Mapping) else getattr(item, 'model_extra', None)
    if isinstance(extra, Mapping) and key in extra:
        return extra[key]
    return _field(item, key) if _progress_has(item, key) else default


class _McpApprovals:
    """Freeze current decisions and any locally available proposals before iteration."""

    def __init__(self, inputs, proposals, rid, registered=None):
        self.decisions = {}
        self.bound = registered is not None
        self.expected = {}
        self.history = {}
        self.item_targets = {}
        self.unassigned = {}
        self.echoes = {}
        self.proposals = {}
        self.receipt_targets = set()
        self.fragments = {}
        self.settled = {}
        self.owners = {}
        items = inputs if isinstance(inputs, (list, tuple)) else ()
        # RunMcpApprovals only consumes decisions following the last sealed
        # compaction. A later unresolved item reference cannot erase them.
        for index in reversed(range(len(items))):
            item = items[index]
            kind = _field(item, 'type')
            if kind == 'compaction' and _field(item, 'encrypted_content') is not None:
                self.bound = True
                break
            if kind != 'mcp_approval_response':
                continue
            if registered is not None and index < registered and proposals is None:
                raise ResponseStreamProtocolError('Missing independent MCP approval request', rid)
            key = _field(item, 'approval_request_id')
            decision = _field(item, 'approve')
            if (not _short_text(key, 1024) or type(decision) is not bool
                    or _receipt_field(item, 'request_id', key) != key
                    or key in self.decisions or len(self.decisions) >= 64):
                raise ResponseStreamProtocolError('Invalid or duplicate MCP approval decision', rid)
            self.decisions[key] = decision
        if self.decisions:
            for item in items:
                if _field(item, 'type') == 'mcp_approval_request':
                    key = _field(item, 'id')
                    if isinstance(key, str) and key in self.decisions:
                        self._remember(item, rid)
        if proposals is not None:
            if not isinstance(proposals, (list, tuple)) or len(proposals) > 64:
                raise ResponseStreamProtocolError('Invalid MCP approval requests', rid)
            supplied = set()
            for item in proposals:
                key = self._remember(item, rid)
                if key in supplied:
                    raise ResponseStreamProtocolError('Duplicate MCP approval request', rid)
                supplied.add(key)
            if supplied != self.decisions.keys():
                raise ResponseStreamProtocolError('MCP approval requests differ from decisions', rid)

    def observe(self, item, rid):
        # History resolves references and inherited items. Observing a
        # decision never adds to the live set consumed by RunMcpApprovals.
        identifier = _field(item, 'id')
        decision = _field(item, 'type') == 'mcp_approval_response'
        key = _field(item, 'approval_request_id') if decision else None
        reason = _receipt_field(item, 'reason') if decision else ...
        if _field(item, 'type') == 'mcp_call' and isinstance(target := _field(item, 'approval_request_id'), str):
            self.receipt_targets.add(target)
            if _mcp_has_result(item):
                self._settled(item, target, identifier, rid)
            else:
                self.fragments.setdefault(target, []).append(tuple(
                    _field(item, k) for k in ('server_label', 'name', 'arguments', 'status')))
        if isinstance(identifier, str) and not _item_reference(item):
            target = (key, reason) if decision else None
            self.item_targets[identifier] = None if identifier in self.item_targets else target
            if _field(item, 'type') == 'mcp_approval_request':
                target = tuple(_field(item, k) for k in ('server_label', 'name', 'arguments'))
                self.proposals[identifier] = target if identifier not in self.proposals else None
        if not decision or not _short_text(key, 1024):
            return
        # Reusing an existing terminal requires the same boolean. Item
        # IDs and reasons describe each submission, not the execution.
        if identifier is None:
            self.unassigned[key] = (key, reason)
        approve = _field(item, 'approve')
        if (type(approve) is not bool or _receipt_field(item, 'request_id', key) != key
                or self.history.get(key, approve) is not approve):
            approve = None
        self.history[key] = approve

    def _settled(self, item, key, identifier, rid):
        # RunMcpApprovals reuses the durable terminal. A retry can carry
        # a different decision reason, but never a second execution.
        if isinstance(identifier, str) and self.owners.setdefault(identifier, key) != key:
            self.owners[identifier] = None
        status = _field(item, 'status')
        try:
            digest, approved = _mcp_receipt(item, rid, history=True)
            prior = (identifier, _field(item, 'server_label'), _field(item, 'name'),
                     _field(item, 'arguments'), status, digest, approved)
        except ResponseStreamProtocolError:
            prior = None  # Only a replay of this approval is ambiguous.
        if self.settled.setdefault(key, prior) != prior:
            self.settled[key] = None

    def check_local(self, rid, retained=()):
        # A cancelled response may have no execution to pass to match().
        # A retained target may have a proposal and a terminal, but no
        # visible decision. Checking it must not add to the live decisions.
        def require(ok):
            if not ok:
                raise ResponseStreamProtocolError('Conflicting local MCP approval records', rid)

        for key in (*self.decisions, *retained):
            decision = self.decisions.get(key, self.history.get(key))
            require(key not in self.history or (decision is not None and self.history[key] is decision))
            targets = []
            if key in self.expected:
                target, text = self.expected[key]
                targets.append((*target, text))
            if key in self.proposals:
                require(self.proposals[key] is not None)
                targets.append(self.proposals[key])
            if key in self.settled:
                prior = self.settled[key]
                require(prior is not None and (decision is None or prior[6] is None or prior[6] is decision))
                targets.append(prior[1:4])
            # A cut call can only attest an argument prefix. The longest
            # visible prefix must agree with every shorter one.
            prefix = ''
            for label, name, part, status in self.fragments.get(key, ()):
                require(status != 'calling' or (decision is not False and
                                                 (key not in self.settled or self.settled[key][6] is not False)))
                # CallingMcp runs only after the last argument byte.
                targets.append((label, name, part if status in ('calling', None) else None))
                if part is not None and status not in ('calling', None):
                    require(isinstance(part, str) and (part.startswith(prefix) or prefix.startswith(part)))
                    if len(part) > len(prefix):
                        prefix = part
            for column in zip(*targets):
                values = [v for v in column if v is not None]
                require(all(isinstance(v, str) and v == values[0] for v in values))
            require(all(text is None or text.startswith(prefix) for _, _, text in targets))

    def check_receipt(self, snapshot, digest, rid):
        _, identifier, _, _, status, (identity, _) = snapshot
        key = identity[2] if len(identity) == 3 else None
        if identifier in self.owners and (key is None or self.owners[identifier] != key):
            raise ResponseStreamProtocolError('MCP execution changed approval', rid)
        if key in self.settled:
            prior = self.settled[key]
            if (prior is None or prior[0] not in (None, identifier)
                    or (digest is not None and (prior[4] not in (None, status) or any(
                        known is not None and known != actual for known, actual in zip(prior[5], digest))))):
                raise ResponseStreamProtocolError('MCP execution differs from prior receipt', rid)

    def check_echo(self, item, complete, owners, rid, output):
        key, identifier = _field(item, 'approval_request_id'), _field(item, 'id')
        approve = _field(item, 'approve')
        reason = _receipt_field(item, 'reason')
        if not self.echoes:
            # A different receipt in this same response can expose a
            # proposal ID even when the parent turn is not available.
            for row in output:
                target = _field(row, 'approval_request_id')
                if _field(row, 'type') in ('mcp_call', 'mcp_approval_response') and isinstance(target, str):
                    self.receipt_targets.add(target)
        if (identifier in self.receipt_targets or identifier in self.history or identifier in self.expected
                or identifier in self.proposals
                or (reason is not ... and reason is not None and reason != '' and not _short_text(reason, 65536))):
            raise ResponseStreamProtocolError('Invalid MCP approval echo', rid)
        if key in self.history:
            record = self.item_targets.get(identifier, self.unassigned.get(key))
            if self.history[key] is not approve or record != (key, reason):
                raise ResponseStreamProtocolError('Changed MCP approval echo', rid)
        elif complete or self.decisions or key in owners or identifier in self.item_targets:
            raise ResponseStreamProtocolError('Unrelated MCP approval echo', rid)
        # This can only constrain a matching execution result. An echo
        # cannot satisfy a missing receipt or authorize an execution.
        self.echoes[key] = approve

    def _remember(self, item, rid):
        key, text = _field(item, 'id'), _field(item, 'arguments')
        if (_field(item, 'type') != 'mcp_approval_request' or not _short_text(key, 1024)
                or key not in self.decisions or not _short_text(text, 1 << 20)):
            raise ResponseStreamProtocolError('Invalid MCP approval request', rid)
        _json_object(text, rid, 'MCP arguments')
        value = _hosted_identity(item, 'mcp_approval_request', rid), text
        if self.expected.setdefault(key, value) != value:
            raise ResponseStreamProtocolError('Inconsistent MCP approval requests', rid)
        return key

    def match(self, identity, text, rid, *, partial=False):
        # The native approval result echoes the original argument string,
        # even when rediscovery has since changed the tool directory.
        if len(identity) != 3:
            return None
        key = identity[2]
        if (self.bound or self.decisions) and key not in self.decisions:
            raise ResponseStreamProtocolError('MCP approval conflicts with request', rid)
        if key in self.settled:
            prior = self.settled[key]
            if (prior is None or prior[1] not in (None, identity[0]) or prior[2] not in (None, identity[1])
                    or (prior[3] is not None and not (isinstance(prior[3], str) and
                        (prior[3].startswith(text) if partial else prior[3] == text)))):
                raise ResponseStreamProtocolError('MCP execution differs from prior receipt', rid)
        if key in self.expected:
            target, original = self.expected[key]
            if identity[:2] != target or not (original.startswith(text) if partial else text == original):
                raise ResponseStreamProtocolError('MCP approval target or arguments changed', rid)
        if key in self.proposals:
            prior = self.proposals[key]
            if (prior is None or prior[0] not in (None, identity[0]) or prior[1] not in (None, identity[1])
                    or (prior[2] is not None and not (isinstance(prior[2], str) and
                        (prior[2].startswith(text) if partial else prior[2] == text)))):
                raise ResponseStreamProtocolError('MCP approval conflicts with prior proposal', rid)
        # A local checkpoint may be the only surviving evidence of a
        # target. Two incomplete argument strings must share a prefix.
        for label, name, part, status in self.fragments.get(key, ()):
            if (label not in (None, identity[0]) or name not in (None, identity[1])
                    or part is not None and not (isinstance(part, str) and
                        (text == part or partial and part.startswith(text)
                         or status != 'calling' and text.startswith(part)))):
                raise ResponseStreamProtocolError('MCP call differs from earlier fragment', rid)
        if key in self.history:
            choice = self.history[key]
            if choice is None or self.decisions.get(key, choice) is not choice:
                raise ResponseStreamProtocolError('Ambiguous MCP approval history', rid)
            return choice
        return self.decisions.get(key)


def _item_reference(item):
    kind = _field(item, 'type')
    return kind == 'item_reference' or (kind is None and not _field(item, 'role'))


def _opaque_tools(item, index):
    # Primary() keeps tool definitions. With a supplied prefix, native
    # compaction accepts only that source or the retained window. A seal
    # alone, or an unresolved reference, can introduce hidden replacements.
    return _item_reference(item) or (index == 0 and _field(item, 'type') == 'compaction')


def _projected_result(row):
    if _field(row, 'id') is None:
        return False
    if _field(row, 'type') == 'local_shell_call_output':
        return isinstance(row, dict) and 'call_id' not in row
    return _field(row, 'type') == 'function_call_output' and _field(row, 'call_id') is None


def _original_result(source, original, rid):
    """Only the saved item can restore the omitted target of a known result."""
    if isinstance(source, dict) and source.get('type') == 'local_shell_call_output':
        if (not isinstance(original, dict) or not _short_text(original.get('call_id'), 256)
                or not _stored_tool_json(original, local=True)
                or not _write_value_matches(original, dict(source, call_id=original['call_id']))
                or not _response_reference(original)):
            raise ResponseStreamProtocolError('Invalid original local shell result', rid)
        return original
    invalid = ResponseStreamProtocolError('Invalid original function result', rid)
    if (not isinstance(source, dict) or not isinstance(original, dict)
            or original.get('type') != 'function_call_output' or 'created_by' in original
            or not _short_text(original.get('call_id'), 256)
            or original.get('status') not in ('completed', 'incomplete', 'in_progress')
            or not _stored_tool_json(original, local=True) or not _response_reference(original)):
        raise invalid
    expected = _result_page_item(dict(source, call_id=original['call_id']), source['id'], False)
    if not _write_value_matches(original, expected):
        raise invalid
    return original


def _history_message(row):
    kind = _field(row, 'type')
    return kind in (None, 'message') or kind != 'additional_tools' and _has_field(row, 'role')


def _retained_parts(row, rid, *, projected):
    """Validate the saved row, before canonicalization can replace missing fields."""
    if not _history_message(row):
        _check_input_result(row, _field(row, 'type'), rid, retained=True)
        return
    invalid = ResponseStreamProtocolError('Invalid message in local tool history', rid)
    if (not isinstance(row, dict) or row.get('type') != 'message'
            or not _application_id(row.get('id')) or 'status' not in row
            or not isinstance(row.get('content'), (list, tuple))):
        raise invalid

    # Input pages retain exact decimal tokens. The union checks the sign
    # of logprobs and integral positions/bytes. Never round to a float or
    # replace any token in the evidence used for equality or checkpoints.
    def view(value, depth=0, key=None):
        if depth > 9:  # Through content, scores, top candidates and their bytes.
            raise invalid
        if key == 'logprob' and type(value) in (Decimal, int):
            # Match the native parser's range before comparing the exact sign.
            try:
                number = float(value)
            except (ValueError, OverflowError):
                raise invalid from None
            if not math.isfinite(number) or number == 0 and value != 0:
                raise invalid
            return 0 if value <= 0 else 1
        if type(value) is Decimal:
            if not value.is_finite() or not math.isfinite(value):
                raise invalid
            if value != value.to_integral_value() or not 0 <= value <= (1 << 53) - 1:
                raise invalid
            return int(value)
        if isinstance(value, dict):
            return {k: view(v, depth+1, k) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [view(v, depth+1) for v in value]
        return value

    _check_input_message(view(row), invalid, projected=projected)
    if not _stored_tool_json(row, local=True):
        raise invalid
    if 'agent' in row:
        _agent_owner(row, rid)
        if not row['content']:
            raise invalid


def _tool_inputs(request, history, rid):
    """Resolve local tool declarations and program identities without amending the request."""
    inputs = request.get('input')
    if history is None:
        return inputs

    def require(condition):
        if not condition:
            raise ResponseStreamProtocolError('Invalid or mismatched local tool history', rid)

    def bounded(items):
        return isinstance(items, (list, tuple)) and len(items) <= 4096

    require(isinstance(history, Mapping) and history and
            not history.keys() - {'referenced_items', 'sealed_prefix', 'inherited', 'program_dispatches'})
    inherited = ()
    if 'inherited' in history:
        # Use a snapshot from *before* this request. An empty prefix is an
        # explicit assertion about one particular conversation or response.
        prior = history['inherited']
        keys = [k for k in ('previous_response_id', 'conversation') if request.get(k) is not None]
        require(len(keys) == 1 and isinstance(prior, Mapping) and set(prior) == {keys[0], 'items'})
        key = keys[0]
        target = request[key]
        if key == 'conversation' and not isinstance(target, str):
            target = _field(target, 'id')
        require(isinstance(target, str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}', target)
                and prior[key] == target and bounded(prior['items']))
        inherited = prior['items']
        for index, item in enumerate(inherited):
            require(not _item_reference(item))
            if _field(item, 'type') == 'compaction':
                # A persisted ID must already exist and agree with its envelope.
                require(_field(item, 'id') is not None and _compaction_id(item))
                require(index or 'sealed_prefix' in history)
            if _field(item, 'type') == 'reasoning' and _field(item, 'encrypted_content') is not None:
                require(_application_id(_field(item, 'id')))
        if 'input' not in request:
            inputs = []
        elif isinstance(inputs, str):
            inputs = [dict(type='message', role='user', content=inputs)]
    require(bounded(inputs))
    references = history.get('referenced_items', ())
    require(bounded(references))
    by_id = {}
    for item in references:
        key = _field(item, 'id')
        require(isinstance(key, str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}', key)
                and not _item_reference(item) and key not in by_id)
        by_id[key] = item
    resolved = []
    for item in inputs:
        if _item_reference(item):
            key = _field(item, 'id')
            require(isinstance(key, str) and key in by_id and
                    _supplied_fields(item, rid, 'reference').keys() <= {'type', 'id'})
            item = by_id.pop(key)
        elif _projected_result(item):
            key = _field(item, 'id')
            require(_application_id(key))
            if key in by_id:
                item = _original_result(item, by_id.pop(key), rid)
        resolved.append(item)
    require(not by_id)

    # The server opens the combined history. A bound, nonempty earlier turn
    # already precedes the first item of this submission.
    if (resolved and _field(resolved[0], 'type') == 'compaction'
            and not (inherited and _compaction_id(resolved[0]))):
        require('sealed_prefix' in history)
    if 'sealed_prefix' in history:
        saved = history['sealed_prefix']
        require(isinstance(saved, Mapping) and saved.keys() == {'encrypted_content', 'items'})
        prefix = saved['items']
        require(bounded(prefix) and prefix and len(prefix) + len(resolved) <= 4096)
        require(all(not _item_reference(t) and _field(t, 'type') != 'compaction' for t in prefix))
        # A reasoning record can restore only a missing leading prefix. A
        # compaction with public items already authenticates the entire prefix.
        # On a later turn the same seal can already be in the inherited window.
        visible = [*inherited, *resolved]
        seal = next((t for t in visible if _field(t, 'type') == 'compaction' or
                     (_field(t, 'type') == 'reasoning' and _field(t, 'encrypted_content'))), None)
        require(seal is not None and (_field(seal, 'type') == 'reasoning' or seal is visible[0])
                and isinstance(saved['encrypted_content'], str) and saved['encrypted_content']
                and saved['encrypted_content'] == _field(seal, 'encrypted_content'))
        # Reasoning restores a missing prefix of the whole history. A leading
        # compaction can restore it only at the start of the public window.
        inherited = [*prefix, *inherited]

    require(len(inherited) + len(resolved) <= 4096)
    # A referenced item is an independent original. Only the earlier
    # window can be an already projected input page with a hidden URL.
    for item in references:
        _retained_parts(item, rid, projected=False)
    for item in inherited:
        _retained_parts(item, rid, projected=True)
    resolved = [*inherited, *resolved]
    seen = set()
    for item in resolved:
        key = _visible_item_id(item)
        if key is not None:
            require(isinstance(key, str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}', key)
                    and key not in seen)
            seen.add(key)
    return resolved


def _persisted_inputs(request, history, rid):
    # Resolve and verify the full history first. The service restores omitted
    # items only in generation_history_, never in persisted input_items.
    rows = _tool_inputs(request, history, rid)
    if history and 'sealed_prefix' in history:
        rows = rows[len(history['sealed_prefix']['items']):]
    if not isinstance(rows, (list, tuple)):
        return rows
    if rows and _field(rows[0], 'type') == 'compaction' and history is None:
        raise ResponseStreamProtocolError('Missing sealed history', rid)
    # ResolveItems takes the ID from a compaction envelope before storage.
    # A later page cannot supply or change that identity.
    result = []
    for row in rows:
        if _field(row, 'type') == 'compaction':
            key = _compaction_id(row)
            if not key or not isinstance(row, dict):
                raise ResponseStreamProtocolError('Invalid persisted compaction identity', rid)
            row = dict(row, id=key)
        result.append(row)
    return result


def _compaction_id(item):
    # Only the public envelope is visible here. The service authenticates it.
    sealed = _field(item, 'encrypted_content')
    if isinstance(sealed, str):
        match = re.match(r'q4tc1:([A-Za-z0-9_-]{1,128}):q4t1:(?=[^\r\n\u2028\u2029])', sealed)
        if match and _field(item, 'id') in (None, match[1]):
            return match[1]
    return None


def _computer_checks(checks):
    # Freeze only the fields compared by CheckComputerResult. An omitted
    # pending list in a local projection is different from a known empty one.
    if checks is ...:
        return ...
    if not isinstance(checks, (list, tuple)):
        return None
    result = {}
    for check in checks:
        key = _field(check, 'id')
        details = (_field(check, 'code'), _field(check, 'message'))
        if (not _short_text(key, 1024) or key in result
                or any(v is not None and not isinstance(v, str) for v in details)):
            return None
        result[key] = details
    return result


def _computer_confirmed(item, pending):
    actual = _computer_checks(_field(item, 'acknowledged_safety_checks') or [])
    if actual is None or pending is None:
        return False
    return pending is ... or (actual.keys() == pending.keys() and all(
        value is None or value == expected for key, fields in actual.items()
        for value, expected in zip(fields, pending[key])))


def _historical_owners(inputs):
    """Freeze visible owners, even around opaque gaps. An unseen key still needs the application ledger."""
    owners, local_aliases, prior_ids = set(), set(), set()
    sources, local_targets = {}, {}

    def remember(key, client=False):
        if isinstance(key, str) and key:
            owners.add(key)
            # Native calls share a single ID set. A different action
            # occupies the ID even when its surrounding history is hidden.
            if not client:
                sources[key] = None

    if not isinstance(inputs, (tuple, list)):
        return (owners, local_aliases, prior_ids), sources, local_targets
    for item in inputs:
        kind = _field(item, 'type')
        identifier = _visible_item_id(item)
        if isinstance(identifier, str):
            prior_ids.add(identifier)
        key, caller = _field(item, 'call_id'), _field(item, 'caller')
        client = kind in (*_HISTORY_CALLS, *_HISTORY_RESULTS) and not _managed_prefix(item)
        remember(key, client)
        if client and kind in _HISTORY_CALLS and isinstance(key, str) and key:
            source = (kind + '_output', _field(item, 'name'), _field(item, 'namespace'),
                      'direct' if caller is None else _field(caller, 'type'), _field(caller, 'caller_id'))
            sources[key] = None if key in sources else source
        if kind == 'local_shell_call':
            # LocalShellHistory registers both aliases together. Item IDs
            # are not call IDs for the other client action families.
            aliases = {a for a in (identifier, key) if isinstance(a, str) and a}
            local_aliases.update(aliases)
            valid = (_short_text(identifier, 1024) and _short_text(key, 256)
                     and aliases.isdisjoint(local_targets))
            for alias in aliases:
                if local_targets.get(alias) is not None:
                    sources[local_targets[alias]] = None
                local_targets[alias] = key if valid else None
        elif kind == 'local_shell_call_output':
            alias = identifier if key is None else key
            if isinstance(alias, str):
                local_aliases.add(alias)
        if kind == 'mcp_approval_request':
            remember(_field(item, 'id'))
        if kind in ('mcp_approval_response', 'mcp_call'):
            remember(_field(item, 'approval_request_id'))
        if _mcp_has_result(item):
            remember(_field(item, 'id'))
        if _field(caller, 'type') == 'program':
            remember(_field(caller, 'caller_id'))
    return (owners, local_aliases, prior_ids), sources, local_targets


def _historical_result(item, rid):
    # Freeze the supplied JSON, including part order but not object key
    # order. Do not retain inline media or mutable SDK models. A conversation
    # projection can hide custom status, even for an interrupted result.
    fields = {k: _field(item, k) for k in ('id', 'call_id', 'type', 'name', 'namespace', 'status')}
    kind = fields['type']
    if kind in ('function_call_output', 'computer_call_output') and fields['status'] is None:
        fields['status'] = 'completed'
    output, caller = _field(item, 'output'), _field(item, 'caller')
    if kind == 'apply_patch_call_output':
        # Native patch outcomes distinguish absent, null and empty text.
        supplied = _receipt_field(item, 'output')
        output = [] if supplied is ... else [supplied]
        if caller is None:
            caller = dict(type='direct')
    elif kind == 'local_shell_call_output':
        status = _receipt_field(item, 'status')
        fields['status'] = _tool_digest([] if status is ... else [status], rid)
    elif kind == 'computer_call_output':
        # Only the URL may be hidden on read. File identity and the
        # acknowledged safety checks survive every projection.
        url = _field(output, 'image_url')
        if url is not None:
            fields['image_url'] = _tool_digest(url, rid)
        output = [_field(output, 'type'), _field(output, 'file_id'), _field(item, 'acknowledged_safety_checks')]
    if output is not None:
        fields['output'] = _tool_digest(output, rid)
    if caller is not None:
        fields['caller'] = _tool_digest(caller, rid)
    return {k: v for k, v in fields.items() if v is not None}


def _result_keys(item, key):
    for field, value in (('id', _field(item, 'id')), ('call_id', key)):
        if isinstance(value, str) and value:
            yield field, value


def _local_shell_result(item, rid, *, historical):
    # Local input rows have no created_by field and use JSON numbers.
    # The page reader preserves exact decimals. Check their native range
    # without replacing the value in the history or its cursor signature.
    def number(value):
        if type(value) is Decimal:
            return (historical and value.is_finite() and math.isfinite(float(value))
                    and (value.is_zero() or float(value) != 0))
        if type(value) is int:
            return abs(value) <= sys.float_info.max
        return type(value) is float and math.isfinite(value)

    view = _output_view(item, rid)
    rows, limit = view.get('output'), view.get('max_output_length')
    if not isinstance(rows, list) or (limit is not None and not number(limit)):
        return False
    for row in rows:
        if (not isinstance(row, Mapping) or set(row) != {'stdout', 'stderr', 'outcome'}
                or not isinstance(row['stdout'], str) or not isinstance(row['stderr'], str)):
            return False
        outcome = row['outcome']
        if outcome != {'type': 'timeout'} and not (
                isinstance(outcome, Mapping) and set(outcome) == {'type', 'exit_code'}
                and outcome['type'] == 'exit' and number(outcome['exit_code'])):
            return False
    return True


def _pending_program_children(items, rid, submitted, known_results):
    # OpenResponsesPrograms resolves child calls in order. A resolved
    # directory proves caller IDs, never the permissions in a fingerprint.
    programs = {_field(t, 'call_id') for t in items if _field(t, 'type') == 'program'}
    direct = {id(t) for t in submitted} if isinstance(submitted, (tuple, list)) else set()
    opened, owners = {}, {}
    # PendingFunctions shares a single ID set across direct functions,
    # custom tools and program children up to each implicit output.
    seen_calls, consistent = set(), True
    start = len(items) - len(submitted) if isinstance(submitted, (tuple, list)) else len(items)
    for index, item in enumerate(items):
        kind, call = _field(item, 'type'), _field(item, 'call_id')
        if kind in _CALL_TYPES and isinstance(call, str) and call:
            if call in seen_calls:
                consistent = False
            seen_calls.add(call)
        if kind == 'program':
            opened[call] = set()
            continue
        if kind == 'program_output':
            if opened.pop(call, None) and _field(item, 'status') == 'completed':
                raise ResponseStreamProtocolError('Program completed before child result', rid)
            continue
        if kind not in (*_HISTORY_CALLS, *_HISTORY_RESULTS, 'shell_call', 'shell_call_output'):
            continue
        if isinstance(call, str) and call in programs:
            raise ResponseStreamProtocolError('Program child reuses program ID', rid)
        caller = _field(item, 'caller')
        if _field(caller, 'type') != 'program':
            if isinstance(call, str) and call in owners:
                raise ResponseStreamProtocolError('Program child caller changed', rid)
            continue
        parent = _field(caller, 'caller_id')
        if not _short_text(parent, 256) or parent not in opened:
            raise ResponseStreamProtocolError('Unexpected or ended program in history', rid)
        # A replay-only POST must keep the originally omitted or null ID.
        # Resolve a fresh result only within its still-open program, without
        # changing the submission or filling holes in stored history.
        if (call is None and kind == 'function_call_output' and index >= start
                and item is submitted[index - start] and _field(item, 'id') is None
                and dict(_supplied_fields(caller, rid, 'tool caller')) == {'type': 'program', 'caller_id': parent}):
            if not consistent:
                raise ResponseStreamProtocolError('Duplicate tool call before implicit program result', rid)
            name, space = _field(item, 'name'), _field(item, 'namespace')
            matches = []
            for key in opened[parent]:
                tag, _, child = owners[key]
                if tag == kind and not _tool_name(_field(child, 'name')):
                    raise ResponseStreamProtocolError('Invalid pending program function', rid)
                if (tag == kind
                        and name in (None, _field(child, 'name'))
                        and space in (None, _result_namespace(kind, _field(child, 'namespace')))):
                    matches.append(key)
            if len(matches) == 1:
                call = matches[0]
                selector = ('call_id', call)
                if selector in known_results:
                    raise ResponseStreamProtocolError('Repeated program child result', rid)
                known_results[selector] = dict(_historical_result(item, rid), call_id=call)
        if not _short_text(call, 256):
            raise ResponseStreamProtocolError('Invalid program child ID', rid)
        status = _field(item, 'status')
        if kind in (*_CALL_TYPES, 'apply_patch_call', 'shell_call'):
            if call in owners or status not in (None, 'completed'):
                raise ResponseStreamProtocolError('Invalid or duplicate program child call', rid)
            owners[call] = (kind + '_output', parent, item)
            opened[parent].add(call)
            continue
        if call not in opened[parent] or owners[call][:2] != (kind, parent):
            raise ResponseStreamProtocolError('Unmatched program child result', rid)
        source = owners[call][2]
        if (_field(item, 'name') not in (None, _field(source, 'name')) or
                _field(item, 'namespace') not in (None, _result_namespace(kind, _field(source, 'namespace')))):
            raise ResponseStreamProtocolError('Program child result identity changed', rid)
        value = _field(item, 'output')
        if kind == 'shell_call_output':
            # _ShellHistory checks hosted rows against the frozen command.
            # Only the input union applies to a client's local result.
            if status not in (None, 'completed', 'incomplete'):
                raise ResponseStreamProtocolError('Invalid program shell child status', rid)
            if (_field(_field(source, 'environment'), 'type') == 'local'
                    and not _local_shell_result(item, rid, historical=id(item) not in direct)):
                raise ResponseStreamProtocolError('Invalid local program shell result', rid)
        elif kind == 'apply_patch_call_output':
            if status not in ('completed', 'failed') or (value is not None and not isinstance(value, str)):
                raise ResponseStreamProtocolError('Invalid program patch child result', rid)
        else:
            shape = (_FUNCTION_RESULT_SHAPE if kind == 'function_call_output' else
                     _CONVERSATION_NODES[_CONVERSATION_SHAPES[kind]]['properties']['output'])
            if status not in (None, 'completed') or not _conversation_shape(_output_view(item, rid).get('output'), shape):
                raise ResponseStreamProtocolError('Invalid program child result', rid)
        opened[parent].remove(call)
    # Hosted Shell can finish in the new response. _check_shell_pairs binds
    # those results to the original action. A local call needs a client reply.
    return {parent for parent, calls in opened.items() if any(
        owners[k][0] != 'shell_call_output' or _shell_source(owners[k][2])[1] is None for k in calls)}


def _program_declaration(programs, identity, rid):
    kind, _, _, name, space, asynchronous, _, parent = identity
    family = 'function' if kind == 'function_call' else 'custom'
    key = (family, name, space, asynchronous)
    if key not in programs.get(parent, {}):
        raise ResponseStreamProtocolError('Missing original program declaration', rid)
    return programs[parent][key]


def _program_dispatches(history, catalog, inputs, rid):
    """Bind local originals to the pre-request history. Only the service can authenticate seals."""
    def require(ok):
        if not ok:
            raise ResponseStreamProtocolError('Invalid or mismatched original program dispatch', rid)

    proofs = history['program_dispatches']
    require(catalog.program_history_complete and catalog.known_prefix
            and isinstance(proofs, list) and 1 <= len(proofs) <= 64)
    # With no server-side parent, the submitted input itself carries
    # the entire ordered history. Never mix these two sources of authority.
    prior = history['inherited']['items'] if 'inherited' in history else inputs

    def published(items, parents):
        rows = []
        for item in items:
            kind, caller = _field(item, 'type'), _field(item, 'caller')
            if kind in _PROGRAM_TYPES and _field(item, 'call_id') in parents:
                rows.append(_snapshot_item(item, rid))
            elif (kind in _CALL_TYPES and _field(caller, 'type') == 'program'
                  and _field(caller, 'caller_id') in parents):
                rows.append(_call_item(item, rid)[:2])
        return rows

    bound, seen = {}, set()
    for proof in proofs:
        required = {'request', 'response_id', 'response'}
        optional = {'tool_history', 'prompt_version', 'mcp_approval_requests'}
        require(isinstance(proof, dict) and required <= proof.keys() <= required | optional)
        request, original, reply = proof['request'], proof['response_id'], proof['response']
        source, version = proof.get('tool_history'), proof.get('prompt_version')
        approvals = proof.get('mcp_approval_requests')
        # Only local history may carry exact numeric tokens from a page.
        try:
            require(_stored_tool_json(request) and _stored_tool_json(reply)
                    and _stored_tool_json(source, local=True) and _stored_tool_json(version)
                    and ('mcp_approval_requests' not in proof or
                         isinstance(approvals, (list, tuple)) and _stored_tool_json(approvals, local=True)))
        except RecursionError:
            require(False)
        require(_application_id(original) and original != rid and original not in seen
                and isinstance(request, dict) and isinstance(reply, dict)
                and reply.get('object') == 'response' and reply.get('id') == original
                and reply.get('status') == 'completed' and isinstance(reply.get('tools'), list)
                and ('tool_history' not in proof or isinstance(source, dict) and 'program_dispatches' not in source))
        seen.add(original)
        posted = _posted(request, rid)
        if 'prompt_version' in proof:
            require(isinstance(version, dict) and
                    _field(reply.get('prompt'), 'version') == version.get('version'))
        defaults = _field(_field(version, 'definition'), 'request')
        require(_creation_source(posted) and isinstance(posted.get('tools', _field(defaults, 'tools')), list))
        # Reuse the terminal contract and its ordered discovery checks. Do
        # not assemble old results or take a declaration from the echo.
        captured = {}
        try:
            _read_resource(reply, request, original, None, approvals, source, structured_text=False,
                           prompt_version=version, capture_programs=captured)
        except ResponseStreamProtocolError:
            # A bad local original must never redirect recovery to that ID.
            raise ResponseStreamProtocolError('Invalid original program response', rid) from None
        # A single original may start several programs. Check them all,
        # including completed siblings, but require at least one still open.
        require(captured.keys() - catalog.ended_programs)
        require(bound.keys().isdisjoint(captured))
        initial = published(reply['output'], captured)
        require(published(prior, captured)[:len(initial)] == initial)
        bound.update(captured)

    # Check later calls and submitted results against the sealed slot too.
    results = {}
    for item in inputs:
        caller, kind, call = _field(item, 'caller'), _field(item, 'type'), _field(item, 'call_id')
        if _field(caller, 'type') != 'program' or _field(caller, 'caller_id') not in bound:
            continue
        if kind in _CALL_TYPES:
            identity, data, _ = _call_item(item, rid)
            binding = _program_declaration(bound, identity, rid)
            if binding is not None:
                value = _json_object(data, rid, 'function arguments')
                _check_schema_value(value, binding.schema, rid, 'Function arguments differ from declaration')
                results[call] = binding.output
        elif kind == 'function_call_output' and results.get(call) is not None:
            _check_function_result(_field(item, 'output'), results[call], rid)
    return {k: v for k, v in bound.items() if k not in catalog.ended_programs}, seen


class _SearchHistory:
    """Match client IDs and consume server results in order. Never execute searches."""

    def __init__(self, rid, closed):
        self.rid, self.closed = rid, closed
        self.clients, self.seen, self.returned = set(), set(), set()
        self.servers = 0

    def observe(self, item):
        """Only a completed result adds its declarations to the active catalog."""
        mode = _field(item, 'execution')
        server = mode == 'server'
        call = _field(item, 'call_id')
        status = _field(item, 'status') or 'completed'
        if (mode not in (None, 'client', 'server') or (server and call is not None)
                or (not server and (not _short_text(call, 256) or call in self.returned))):
            raise ResponseStreamProtocolError('Invalid search history identity', self.rid)
        if _field(item, 'type') == 'tool_search_call':
            if not server:
                if call in self.seen:
                    raise ResponseStreamProtocolError('Duplicate client search call', self.rid)
                self.seen.add(call)
            if status == 'completed':
                if server:
                    self.servers += 1
                else:
                    self.clients.add(call)
            return False
        if self.closed and ((server and not self.servers) or (not server and call not in self.clients)):
            raise ResponseStreamProtocolError('Orphan search result', self.rid)
        if status == 'in_progress':
            return False
        if server:
            self.servers = max(0, self.servers - 1)
        else:
            self.clients.discard(call)
            self.returned.add(call)
        return status == 'completed'

    def finish(self):
        if self.closed and (self.clients or self.servers):
            raise ResponseStreamProtocolError('Missing search history result', self.rid)


class _Catalog:
    """Follow the native eager, additional_tools and completed search order."""

    def __init__(self, request, response_id, mcp_approval_requests, tool_history, registered_outputs,
                 registered=None):
        inputs = _tool_inputs(request, tool_history, response_id)
        self.prior_owners, self.result_sources, self.local_targets = _historical_owners(inputs)
        tools = request.get('tools')
        visible_tools = tools is None or isinstance(tools, (tuple, list))
        self.closed = visible_tools and all(
            request.get(k) is None for k in ('previous_response_id', 'conversation', 'prompt', 'agent', 'session'))
        self.shells = _ShellHistory(inputs, not self.closed, response_id)
        self.shell_env = None
        if not isinstance(tools, (tuple, list)):
            tools = ()
        if isinstance(inputs, (tuple, list)):
            if any(_opaque_tools(item, i) for i, item in enumerate(inputs)):
                self.closed = False
        elif inputs is not None and not isinstance(inputs, str):
            self.closed = False
        self.original_schemas = {}
        self.deferred = []
        rows = _tool_rows(tools, response_id, schemas=self.original_schemas, deferred_rows=self.deferred)
        # Deferred tools share the initial namespace. Check before selecting
        # eager schemas. Later discovery and additional_tools have their own order.
        slots = [(name, space) for family, name, space, *_ in rows if family != 'mcp']
        if len(set(slots)) != len(slots):
            raise ResponseStreamProtocolError('Duplicate initial tool declaration', response_id)
        self.schemas = self.original_schemas.copy()
        self.active = [row for row in rows if not row[-1]]
        # A prompt or a prior turn may add other tools. It cannot waive a
        # visible eager declaration at the client dispatch boundary. Later
        # replacements and opaque input items still take effect in order.
        self.loaded = {(name, space) for family, name, space, *_ in self.active
                       if family != 'mcp'}
        # An inherited declaration can override even an eager function.
        # Keep dispatch checks, but never infer its output schema from an echo.
        hidden = (request.get('prompt') is not None
                  or any(request.get(k) is not None for k in ('previous_response_id', 'conversation'))
                  and (not tool_history or 'inherited' not in tool_history)
                  or isinstance(inputs, (tuple, list)) and any(
                      _field(t, 'type') == 'reasoning' and _field(t, 'encrypted_content') for t in inputs)
                  and (not tool_history or 'sealed_prefix' not in tool_history))
        self.check_agent_slots = not hidden
        self.managed_agent = request.get('session') is not None or request.get('agent') is not None
        hidden = hidden or self.managed_agent
        self.result_slots = set() if hidden else self.loaded.copy()
        self.known_prefix = not hidden
        self.ambiguous_outputs = None
        self.loaded_mcp = {r[1] for r in self.active if r[0] == 'mcp'}
        self.execution = None
        self.program = None
        self.prior_programs = set()
        self.ended_programs = set()
        self.direct_only = True
        self.file_limits = []
        self.web_limits = []
        self.search_slots = {}
        self.prior_web = isinstance(inputs, (tuple, list)) and any(
            _field(item, 'type') in ('web_search_call', 'item_reference') for item in inputs)
        self.containers = {}
        self.registered_context = registered is not None
        self.interpreter_container = None
        self.actions = {}
        self.computer = None
        self.mcp = {}
        self.history_mcp = {}
        self.mcp_choices = None
        self.prior_directories = {}
        self.mcp_requires_program = False
        own = request.get('input')
        if (registered is not None or mcp_approval_requests is not None) and isinstance(own, (list, tuple)):
            # Use the exact suffix for this request. References must retain
            # their slots, and no inherited decision can become current.
            start = len(inputs) - len(own)
            own = inputs[start:]
        self.approvals = _McpApprovals(own, mcp_approval_requests, response_id, registered)
        self.approval_targets = None
        self.has_input = inputs is not None
        self.parallel = request.get('parallel_tool_calls') is not False
        choice = request.get('tool_choice')
        self.force_first = choice == 'required'
        self.require_dispatch = (self.force_first or (_field(choice, 'type') is not None and (
            _field(choice, 'type') != 'allowed_tools' or _field(choice, 'mode') == 'required')))
        self.constrained = (not self.parallel or _field(choice, 'type') is not None or
                            _field(_field(request.get('text'), 'format'), 'type')
                            in ('json_object', 'json_schema'))
        # A managed session or a prompt can supply its own configuration.
        self.agent_enabled = request.get('tool_choice') != 'none' and (
            _field(request.get('multi_agent'), 'enabled') is True or (
                'multi_agent' not in request and not (self.closed and self.has_input)))
        self.action_choices = None
        self._options(tools, response_id)
        # Server search selects from the original catalog, even if history
        # subsequently installed another policy in the same server slot.
        self.initial_mcp = self.mcp.copy()
        self.outgoing_mcp = {}
        # A projected options object can omit the entire input history.
        if inputs is None and (not isinstance(request.get('tools'), (tuple, list))
                               or self.execution or self.deferred):
            self.closed = False
        self.blocked = False
        self.pending = []
        limit = _tool_call_limit(request, response_id)
        self.max_calls = min(64, limit) if limit is not None else 64
        self.known_results = {}
        self.pending_checks = {}
        inherited = self.known_prefix and tool_history is not None and 'inherited' in tool_history
        self.program_history_complete = self.closed or inherited
        self.pending_programs = set()
        if isinstance(inputs, (list, tuple)):
            self._history(inputs, response_id, request.get('input'), registered_outputs)
            # Input-only projections can supply isolated result IDs for
            # collision checks without claiming the full dispatch history.
            complete = self.closed and (self.prior_programs or request.get('model') is not None)
            if self.known_prefix and (inherited or complete):
                self.pending_programs = _pending_program_children(
                    inputs, response_id, request.get('input'), self.known_results)
        # PlanGeneration checks function names after applying the complete
        # history, even for tool_choice=none. Only explicit enablement is proof.
        self.reserve_agent_names = _field(request.get('multi_agent'), 'enabled') is True
        # An object selection or "none" omits the hosted definitions. The
        # earlier explicit function-name check still applies for every choice.
        self.append_agent_tools = self.reserve_agent_names and request.get('tool_choice', 'auto') in (
            'auto', 'required') and ('tool_choice' in request or request.get('prompt') is None)
        self.agent_discovery = False
        self.discovered_agent_custom = False
        self._check_agent_names(response_id)
        # A matched inherited snapshot can close the client directory without
        # proving the server's private program, shell or MCP state.
        self.client_catalog_complete = self.closed or (visible_tools and inherited)
        self.dispatches = None
        self.origins = set()
        if tool_history is not None and 'program_dispatches' in tool_history:
            self.dispatches, self.origins = _program_dispatches(tool_history, self, inputs, response_id)
        # Sealed programs can continue without redeclaring their MCP servers.
        no_program = not (self.prior_programs - self.ended_programs)
        self.mcp_visible = self.closed and no_program
        self.bound_mcp_catalog = self.client_catalog_complete and self.known_prefix and no_program

    def _local_result_target(self, item, rid):
        identifier, key = _field(item, 'id'), _field(item, 'call_id')
        prior = self.known_results.get(('id', identifier))
        # A legacy submission omitted call_id. ConversationItem may
        # project its id into that slot. Only restore a proven alias.
        if key == identifier and prior and prior.get('legacy'):
            key = prior['call_id']
        if self.local_targets.get(key, key) != key or self.local_targets.get(identifier, key) != key:
            raise ResponseStreamProtocolError('Ambiguous historical tool result', rid)
        return key

    def check_result_sources(self, resource, rid, projection):
        # A closed request can carry a receipt for a prior client call,
        # never for an unrelated action. Managed pairs have a separate
        # validator. Projections may hide the input or the receipt key.
        output = _field(resource, 'output')
        if not isinstance(output, list):
            return
        completed = _field(resource, 'status') == 'completed'
        # A managed call has its own paired output. A supplemental client
        # result cannot claim the same action, even with opaque history.
        current = {key for item in output if _field(item, 'type') == 'function_call'
                   and _managed_prefix(item) and isinstance(key := _field(item, 'call_id'), str)}
        if not completed:
            current.update(_visible_client_ids(output))
        # LocalShellHistory reserves both aliases. Its item ID is not a
        # global call ID and can belong to a different tool's result.
        local = {key for row in output if _field(row, 'type') == 'local_shell_call'
                 for key in (_field(row, 'id'), _field(row, 'call_id')) if isinstance(key, str) and key}
        complete = self.has_input and self.client_catalog_complete and self.known_prefix
        selected = projection is not None and _SCREENSHOT_URL in projection
        for item in output:
            if not completed and not _returned_client_result(item):
                continue
            kind, key = _field(item, 'type'), _field(item, 'call_id')
            if kind == 'mcp_approval_response':
                if _field(item, 'approval_request_id') in current:
                    raise ResponseStreamProtocolError('Client action conflicts with result', rid)
                self.approvals.check_echo(item, complete, self.prior_owners[0], rid, _field(resource, 'output'))
            if kind not in _HISTORY_RESULTS or _managed_prefix(item):
                continue
            if kind == 'local_shell_call_output':
                supplied = key
                key = self._local_result_target(item, rid)
                if supplied in local or _field(item, 'id') in local or key in local:
                    raise ResponseStreamProtocolError('Local shell action conflicts with result', rid)
            if kind == 'computer_call_output':
                _check_returned_screenshot(_output_view(item, rid)['output'], projection, rid)
            # Even without the parent call we can check a previously
            # supplied result by either of its visible identifiers.
            actual = None
            for selector in _result_keys(item, key):
                if selector not in self.known_results:
                    continue
                prior = self.known_results[selector]
                if actual is None:
                    actual = _historical_result(item, rid)
                    if kind == 'local_shell_call_output':
                        actual['call_id'] = key
                if (prior is None or any(actual[k] != prior[k] for k in actual.keys() & prior.keys())
                        or (selected and prior.get('image_url') is not None and 'image_url' not in actual)):
                    raise ResponseStreamProtocolError('Changed historical tool result', rid)
                # An ID-only projection still identifies the original
                # result. Use its target only to check consistency, never
                # to fill in the resource or authorize another action.
                if key is None and 'call_id' in prior:
                    key = prior['call_id']
                    if (not _client_key(kind, key) or self.known_results.get(('call_id', key)) is not prior
                            or any(_field(t, 'type') in _CLIENT_RESULTS and
                                   key == (_field(t, 'approval_request_id') if
                                           _field(t, 'type') == 'mcp_approval_response' else _field(t, 'call_id'))
                                   for t in _field(resource, 'output'))):
                        raise ResponseStreamProtocolError('Ambiguous historical tool result', rid)
            if key in current:
                raise ResponseStreamProtocolError('Client action conflicts with result', rid)
            if kind == 'computer_call_output' and not _computer_confirmed(item, self.pending_checks.get(key, ...)):
                raise ResponseStreamProtocolError('Unconfirmed historical tool result', rid)
            if (key is None and complete and _field(_field(item, 'caller'), 'type') == 'program'):
                raise ResponseStreamProtocolError('Unrelated historical tool result', rid)
            if key is None or (not complete and key not in self.result_sources):
                continue
            source = self.result_sources.get(key)
            if source is not None:
                family, name, namespace, owner, parent = source
                caller = _field(item, 'caller')
                if kind == 'apply_patch_call_output' and caller is None and owner != 'direct':
                    raise ResponseStreamProtocolError('Missing historical tool result caller', rid)
                if (kind == family and _field(item, 'name') in (None, name)
                        and _field(item, 'namespace') in (None, _result_namespace(kind, namespace))
                        and (caller is None or (_field(caller, 'type'), _field(caller, 'caller_id'))
                             == (owner, parent))):
                    continue
            raise ResponseStreamProtocolError('Unrelated historical tool result', rid)

    def _options(self, tools, rid, *, merge=False):
        declared = set()
        servers = set()
        for tool in tools:
            kind = _field(tool, 'type')
            if kind == 'file_search' or kind in _WEB_SEARCH_TYPES:
                # Match Merge in responses_tool_catalog_history.cpp. An update
                # replaces only the first declaration of this exact type.
                if kind == 'file_search':
                    limits, limit = self.file_limits, _file_limit(tool, rid)
                else:
                    limits, limit = self.web_limits, _web_limit(tool, rid)
                if merge and kind in self.search_slots:
                    limits[self.search_slots[kind]] = limit
                else:
                    self.search_slots.setdefault(kind, len(limits))
                    limits.append(limit)
            if kind == 'mcp':
                label = _field(tool, 'server_label')
                if not _short_text(label, 256) or label in servers:
                    raise ResponseStreamProtocolError('Invalid or duplicate MCP label', rid)
                servers.add(label)
                self.mcp[label] = _McpPolicy(tool, rid)
                if merge:
                    self.history_mcp[label] = self.mcp[label]
            if kind == 'code_interpreter':
                owner = _field(tool, 'container')
                # A history update can replace a fixed binding with auto.
                self.containers['code_interpreter_call'] = owner if isinstance(owner, str) else None
                # History is bound before this turn's direct invocations.
                self.interpreter_container = None
            elif kind == 'shell':
                env = _field(tool, 'environment')
                local = _field(env, 'type') == 'local'
                owner = _field(env, 'container_id') if _field(env, 'type') == 'container_reference' else None
                self.shell_env = local, owner
                self.shell_container = None
                self.containers['shell_call'] = owner
            if kind in _COMPUTER_TOOLS:
                if 'computer' in declared or (self.computer and self.computer[0] != kind):
                    raise ResponseStreamProtocolError('Duplicate computer tool', rid)
                declared.add('computer')
                self.computer = _computer_declaration(tool, rid)
                self.actions[kind] = ('direct',)
            if kind in ('apply_patch', 'local_shell', 'shell', 'code_interpreter'):
                owners = _field(tool, 'allowed_callers')
                if owners is None:
                    owners = ('direct',)
                if (kind in declared or not isinstance(owners, (tuple, list)) or not 1 <= len(owners) <= 2
                        or any(t not in ('direct', 'programmatic') for t in owners)
                        or (kind == 'local_shell' and tuple(owners) != ('direct',))
                        or len(set(owners)) != len(owners)):
                    raise ResponseStreamProtocolError('Invalid client action declaration', rid)
                declared.add(kind)
                self.actions[kind] = tuple(owners)
            if kind == 'tool_search':
                self.execution = _field(tool, 'execution') or 'server'
                if self.execution == 'client':
                    schema = _field(tool, 'parameters')
                    self.search_schema = {'type': 'object'} if schema is None else deepcopy(schema)
            if kind == 'programmatic_tool_calling':
                self.program = _field(tool, 'enabled') is not False
            if kind not in ('namespace', 'shell') and kind not in _DIRECT_TOOLS:
                self.direct_only = False

    def verify_mcp(self, snapshot, directories, parents, rid, *, partial=False):
        kind, identifier, _, _, _, (identity, data) = snapshot
        label = identity[0]
        # A saved approval outcome can use a sealed private binding. New
        # listings, proposals and direct calls need an active declaration.
        check_active = self.mcp_visible or (self.bound_mcp_catalog and len(identity) != 3)
        if check_active and label not in self.loaded_mcp:
            raise ResponseStreamProtocolError('Undeclared MCP server', rid)
        policy = self.mcp.get(label)
        if kind == 'mcp_list_tools':
            for name, hint, _ in data[1]:
                if policy and not policy.allowed(name, hint):
                    raise ResponseStreamProtocolError('MCP listing conflicts with request', rid)
            declared = policy if label in self.loaded_mcp else None
            directories[label] = (declared, {name: hint for name, hint, _ in data[1]})
            return
        if not partial:
            _json_object(data, rid, 'MCP arguments')
        name = identity[1]
        entry = directories.get(label)
        listed, directory = entry or (None, None)
        if len(identity) != 3 and listed and policy and policy.differs(listed):
            # RunToolSearches precedes RunPrograms and RunMcp. The same
            # batch can still publish an old proposal or program child.
            # Direct calls already had a slot before the search result.
            previous = self.outgoing_mcp.get(label)
            # A previous_response_id can hide older turns, but not the
            # explicitly loaded declaration and directory in this batch.
            if (previous and not previous.differs(listed) and
                    (kind == 'mcp_approval_request' or (parents and previous.programmatic))):
                policy = previous
            elif self.mcp_visible or entry is not self.prior_directories.get(label):
                raise ResponseStreamProtocolError('Stale MCP directory after discovery', rid)
        if policy and not policy.allowed(name, None):
            raise ResponseStreamProtocolError('MCP tool conflicts with request', rid)
        complete = check_active and self.has_input
        if kind == 'mcp_approval_request' and identifier in self.approvals.decisions:
            raise ResponseStreamProtocolError('Repeated MCP approval request', rid)
        if len(identity) == 3:
            if complete and identity[2] not in self.approvals.decisions:
                raise ResponseStreamProtocolError('MCP approval conflicts with request', rid)
            return
        if (complete or directory is not None) and name not in (directory or {}):
            raise ResponseStreamProtocolError('Unlisted MCP tool', rid)
        hint = directory.get(name) if directory is not None else None
        selected = self.mcp_choices is None or any(
            server == label and tool in (None, name) for server, tool in self.mcp_choices)
        if kind == 'mcp_approval_request' and self.approval_targets is not None:
            # The public approval has no caller. A parallel direct call
            # remains possible only if allowed by the original selector.
            direct = (not parents or self.parallel) and (not policy or policy.direct) and selected
            program = bool(parents) and (not policy or policy.programmatic)
            # Keep the proposal policy fixed, but use the final history
            # activations (including any later discovery) on continuation.
            self.approval_targets[identifier] = (policy, direct, program, hint, self.history_mcp)
        if policy and not policy.allowed(name, hint):
            raise ResponseStreamProtocolError('MCP hint conflicts with request', rid)
        if not check_active:
            # A hidden turn cannot turn an explicitly direct-only target
            # into a program child. Prior approval results returned above.
            visible = policy if label in self.loaded_mcp else None
            if not selected or (visible and not visible.direct):
                if (visible and not visible.programmatic) or (self.program_history_complete and not parents):
                    raise ResponseStreamProtocolError('MCP selector conflicts with request', rid)
                # An indirect new MCP call requires at least one charged
                # program even if the invocation is hidden in earlier history.
                self.mcp_requires_program = True
            return
        # RunMcp may publish a direct proposal after a program starts waiting.
        direct_proposal = (self.parallel and kind == 'mcp_approval_request'
                           and policy and not policy.programmatic)
        if parents and not direct_proposal:
            # A program can require stricter approval, never waive a visible one.
            if policy and (not policy.programmatic or (hint is not None
                    and policy.requires_approval(name, hint) and kind != 'mcp_approval_request')):
                raise ResponseStreamProtocolError('MCP program call conflicts with request', rid)
            return
        if (policy and not policy.direct) or not selected:
            raise ResponseStreamProtocolError('MCP selector conflicts with request', rid)
        if policy and hint is not None:
            required = policy.requires_approval(name, hint)
            # A prior catalog can still impose a stricter grant.
            fresh = entry is not self.prior_directories.get(label)
            if (required or fresh) and required != (kind == 'mcp_approval_request'):
                raise ResponseStreamProtocolError('MCP approval mode conflicts with request', rid)

    def permits_action(self, kind, parent, computer=None):
        # require_parent already checked that this invocation is still open.
        if parent is not None and parent in self.prior_programs:
            return True
        family = computer or kind.removesuffix('_call')
        if parent is None and self.action_choices is not None and family not in self.action_choices:
            return False
        owners = self.actions.get(family)
        bound = (computer or parent is not None or
                 self.known_prefix and (self.registered_context or family == 'code_interpreter'))
        if bound and self.client_catalog_complete and not owners:
            return False
        if owners is None:
            return not self.closed
        return ('programmatic' if parent is not None else 'direct') in owners

    def verify_container(self, item, kind, rid):
        owner = self.containers.get(kind)
        if kind == 'code_interpreter_call' and self.registered_context and kind in self.containers:
            identifier = _field(item, 'container_id')
            if not _application_id(identifier) or not identifier.startswith('cntr_'):
                raise ResponseStreamProtocolError('Invalid interpreter container', rid)
            # Direct auto calls share the runtime binding for this turn.
            # Program children use a separate container lifecycle.
            if owner is None and not re.fullmatch(r'ci_p_[0-9a-f]{56}', _field(item, 'id')):
                if self.interpreter_container is None:
                    self.interpreter_container = identifier
                owner = self.interpreter_container
        if owner is None:
            return
        if kind == 'shell_call':
            if _field(_field(item, 'caller'), 'type') == 'program':
                return
            item = _field(item, 'environment')
        if _field(item, 'container_id') != owner:
            raise ResponseStreamProtocolError('Tool container differs from request', rid)

    def permits_hosted(self, kind, identifier, parents):
        if kind == 'code_interpreter_call':
            # Native program Python items carry an invocation ID, no caller.
            # A visible history must have an open program at this position.
            if re.fullmatch(r'ci_p_[0-9a-f]{56}', identifier):
                # A sealed program can supply a missing declaration, but the
                # current one, when known, must still permit its Python child.
                owners = self.actions.get('code_interpreter')
                if owners is not None and 'programmatic' not in owners:
                    return False
                if not parents:
                    return not self.program_history_complete
                return any(self.permits_action(kind, parent) for parent in parents)
            return self.permits_action(kind, None)
        choices = self.action_choices
        if choices is None:
            return True
        if kind == 'web_search_call':
            return any(t in _WEB_SEARCH_TYPES for t in choices)
        return kind.removesuffix('_call') in choices

    def _activate(self, rows, schemas):
        # SameSlot in responses_tool_catalog_history.cpp replaces a function
        # with a custom tool of the same name, keeping other namespace members.
        keys = {(name, space) for family, name, space, *_ in rows if family != 'mcp'}
        self.active = [r for r in self.active if r[1:3] not in keys]
        self.active.extend(r for r in rows if r[0] != 'mcp')
        for key in keys:
            self.schemas.pop(key, None)
            if key in schemas:
                self.schemas[key] = schemas[key]
        self.loaded.update(keys)
        self.result_slots.update(keys)
        self.loaded_mcp.update(r[1] for r in rows if r[0] == 'mcp')

    def _history(self, items, rid, submitted, outputs):
        searches = _SearchHistory(rid, self.closed)
        direct = {id(t) for t in submitted} if isinstance(submitted, (tuple, list)) else set()
        reserved = []
        for index, item in enumerate(items):
            kind = _field(item, 'type')
            self.approvals.observe(item, rid)
            # Bind historical output at invocation time, before any later
            # replacement. Historical argument text is never re-executed.
            if kind == 'function_call' and outputs and _field(item, 'call_id') in outputs:
                slot = (_field(item, 'name'), _field(item, 'namespace'))
                binding = self.schemas.get(slot) if slot in self.result_slots else None
                if binding is not None:
                    _check_function_result(outputs[item['call_id']], binding.output, rid)
            if kind == 'computer_call' and isinstance(key := _field(item, 'call_id'), str):
                self.pending_checks[key] = _computer_checks(_receipt_field(item, 'pending_safety_checks'))
            if kind in _HISTORY_RESULTS and not _managed_prefix(item):
                result = _historical_result(item, rid)
                invalid = False
                if kind == 'computer_call_output':
                    # A retrieved prefix may already have hidden a URL.
                    # An invalid original must not match by redaction.
                    shot = _field(item, 'output')
                    if shot is not None:
                        shot = _supplied_fields(shot, rid, 'historical tool result')
                    invalid = not _screenshot_source(shot, allow_hidden=id(item) not in direct)
                if kind == 'local_shell_call_output' and 'call_id' not in result:
                    identifier = result.get('id')
                    target = self.local_targets.get(identifier) if isinstance(identifier, str) else None
                    if target is not None:
                        result.update(call_id=target, legacy=True)
                for selector in _result_keys(item, result.get('call_id')):
                    self.known_results[selector] = None if invalid or selector in self.known_results else result
            elif not _item_reference(item):
                identifier = _visible_item_id(item)
                if isinstance(identifier, str):
                    reserved.append((identifier, kind))
            if kind == 'mcp_list_tools':
                label = _field(item, 'server_label')
                if not _short_text(label, 256):
                    raise ResponseStreamProtocolError('Invalid MCP history label', rid)
                declared = self.mcp.get(label) if label in self.loaded_mcp else None
                self.prior_directories[label] = (declared, {v[0]: v[1] for v in _mcp_directory(item, rid)[1]})
            if kind in _PROGRAM_TYPES:
                _, _, _, call, _, _ = _snapshot_item(item, rid)
                if call in self.ended_programs or (kind == 'program' and call in self.prior_programs):
                    raise ResponseStreamProtocolError('Repeated program history identity', rid)
                if kind == 'program':
                    self.prior_programs.add(call)
                else:
                    if self.program_history_complete and call not in self.prior_programs:
                        raise ResponseStreamProtocolError('Orphan program history result', rid)
                    self.ended_programs.add(call)
                continue
            if _opaque_tools(item, index):
                # The opaque item may replace a previously known declaration.
                self.loaded.clear()
                self.result_slots.clear()
                self.known_prefix = False
                self.check_agent_slots = False
                self.loaded_mcp.clear()
                self.history_mcp.clear()
                self.prior_directories.clear()
                self.execution = None
            if kind not in (*_SEARCH_TYPES, 'additional_tools'):
                continue
            if kind != 'additional_tools' and not searches.observe(item):
                continue
            tools = _field(item, 'tools')
            schemas = {}
            self._activate(_tool_rows(tools, rid, schemas=schemas), schemas)
            self._options(tools, rid, merge=True)
        # A result cannot also identify a message, proposal or call. A
        # legacy local result can name its own call by the original alias.
        for identifier, kind in reserved:
            selector = ('id', identifier)
            prior = self.known_results.get(selector)
            if not (kind == 'local_shell_call' and prior and prior.get('legacy')):
                self.known_results[selector] = None
        searches.finish()

    def search(self, row, rid, *, allow_start=False, native=False):
        kind, _, execution, _, status, payload = row
        if self.blocked or ((self.client_catalog_complete or self.execution) and self.execution != execution):
            raise ResponseStreamProtocolError('Unexpected tool search execution', rid)
        if kind == 'tool_search_call':
            # The writer publishes this marker before collecting arguments.
            if allow_start and status == 'in_progress' and payload == '{}':
                return
            if status == 'incomplete' and payload == '{}':
                return
            if status not in ('completed', 'incomplete'):
                raise ResponseStreamProtocolError('Invalid completed search call', rid)
            if self.execution == 'client':
                value = _receipt_json(payload, rid, 'tool search arguments', object)
                _check_schema_value(value, self.search_schema, rid, 'Search arguments differ from declaration')
            if execution == 'server':
                args = json.loads(payload)
                paths = args.get('paths')
                # The schema counts characters. Only execution also checks the byte limit.
                limit = 256 if status == 'completed' else 4 * 256
                if (set(args) != {'paths'} or not isinstance(paths, list) or not 1 <= len(paths) <= 16
                        or any(not _short_text(p, limit) or len(p) > 256 for p in paths)):
                    raise ResponseStreamProtocolError('Invalid server search paths', rid)
                if status == 'completed':
                    self.pending.append(paths)
            return
        if execution != 'server' or status != 'completed' or not self.pending:
            raise ResponseStreamProtocolError('Unpaired tool search output', rid)
        paths = self.pending.pop(0)
        self.agent_discovery = self.append_agent_tools
        # Even an unavailable parent catalog cannot license a reserved name.
        for (family, name, space, direct, *_), _, _ in payload:
            if self.reserved_agent_function(family, name, space, direct):
                if family == 'function':
                    raise ResponseStreamProtocolError('Conflict with hosted agent tool name', rid)
                # The batch can consume the last native slot. Only a
                # continuation that appends hosted tools collides with custom.
                self.discovered_agent_custom = True
        if self.client_catalog_complete or self.deferred or self.execution:
            expected = [(r, pins, target) for r, pins, target in self.deferred if
                        (r[2] or r[1]) in paths or (r[2] and r[2] + '.' + r[1] in paths)]
            if len(payload) != len(expected):
                raise ResponseStreamProtocolError('Discovery differs from deferred declarations', rid)
            schemas = self.original_schemas
            for (actual, pin, target), (wanted, allowed, bound) in zip(payload, expected):
                # A slim public projection can omit a private endpoint.
                if (actual != wanted or not _matches_projection(pin, allowed, native) or
                        (bound is not None and (native or target is not None) and target != bound)):
                    raise ResponseStreamProtocolError('Discovery differs from deferred declarations', rid)
            for wanted, _, _ in expected:
                # In one parallel batch search results are published before
                # program creation, but the program uses the pre-search tools.
                # Public item order cannot distinguish this from a later turn.
                if (self.ambiguous_outputs is not None and self.parallel
                        and wanted[0] == 'function' and wanted[4]):
                    key = wanted[1:3]
                    if key not in self.result_slots:
                        if not self.known_prefix:
                            self.ambiguous_outputs.add(key)
                    elif (any(r[:3] == wanted[:3] and r[4] and r[5] == wanted[5] for r in self.active)
                          and (not _write_value_matches(self.schemas[key].output, schemas[key].output)
                               or not _write_value_matches(self.schemas[key].schema, schemas[key].schema))):
                        self.ambiguous_outputs.add(key)
                if wanted[0] == 'mcp':
                    label = wanted[1]
                    initial = self.initial_mcp[label]
                    if self.parallel and label in self.loaded_mcp and initial.differs(self.mcp[label]):
                        self.outgoing_mcp[label] = self.mcp[label]
                    self.mcp[label] = initial
                    self.history_mcp[label] = initial
            self._activate([r for r, _, _ in expected], schemas)

    def reserved_agent_function(self, family, name, space, direct):
        # Namespaced functions are remapped and program-only functions
        # are removed before ResponsesAgentTree::ActionName runs.
        named = family == 'function' or family == 'custom' and self.append_agent_tools
        return (self.reserve_agent_names and named and space is None and direct
                and (name in _AGENT_TOOL_NAMES or self.managed_agent and name in _AGENT_LIFECYCLE))

    def _check_agent_names(self, rid):
        if self.reserve_agent_names and any(self.reserved_agent_function(*row[:4]) for row in self.active):
            raise ResponseStreamProtocolError('Conflict with hosted agent tool name', rid)
        self._check_agent_capacity(rid)

    def check_agent_continuation(self, rid, exhausted):
        if not self.agent_discovery:
            return
        self.agent_discovery = False
        if not exhausted and self.discovered_agent_custom:
            raise ResponseStreamProtocolError('Conflict with hosted agent tool name', rid)
        self._check_agent_capacity(rid, exhausted)

    def _check_agent_capacity(self, rid, exhausted=False):
        # Enforce the visible lower bound. A private MCP directory can
        # expand into zero or more functions and is counted by the service.
        if not self.append_agent_tools or not self.check_agent_slots:
            return
        # Normalization still bounds active tools before native removal.
        slots = 0 if exhausted else len(_AGENT_TOOL_NAMES) + (len(_AGENT_LIFECYCLE) if self.managed_agent else 0)
        slots += sum(kind in ('function', 'custom') and direct for kind, _, _, direct, *_ in self.active)
        slots += sum('direct' in owners for owners in self.actions.values())
        slots += len(self.file_limits) + len(self.web_limits) + bool(self.program) + bool(self.execution)
        if slots > 128:
            raise ResponseStreamProtocolError('Hosted agent tools exceed callable capacity', rid)

    def program_outputs(self):
        # A program seals the declarations available at its own start.
        slots = Counter((name, space) for family, name, space, *_ in self.active
                        if family in ('function', 'custom'))
        return {(family, name, space, asynchronous):
                self.schemas[name, space] if family == 'function' else None
                for family, name, space, _, child, asynchronous, _ in self.active
                if family in ('function', 'custom') and child and (name, space) in self.result_slots
                and slots[name, space] == 1 and (name, space) not in self.ambiguous_outputs}

    def _strict_peer(self):
        # Use only locally bound, currently active direct tools. A search
        # result can replace a declaration while the response is in progress.
        for family, name, space, direct, *_ in self.active:
            key = (name, space)
            if direct and key in self.result_slots and (
                    family == 'custom' or family == 'function' and self.schemas[key].strict):
                return True
        return False

    def arguments(self, identity, data, rid):
        kind, _, _, name, space, _, owner, parent = identity
        if owner == 'program' and parent in self.prior_programs and self.dispatches is not None:
            binding = _program_declaration(self.dispatches, identity, rid)
            if binding is not None:
                value = _json_object(data, rid, 'function arguments')
                _check_schema_value(value, binding.schema, rid, 'Function arguments differ from declaration')
            return
        if kind != 'function_call':
            return
        value = _json_object(data, rid, 'function arguments')
        # A prior program retains its own sealed declarations.
        if owner == 'program' and parent in self.prior_programs:
            return
        if self.client_catalog_complete or (name, space) in self.loaded:
            binding = self.schemas.get((name, space))
            # CallsContract also checks explicitly advisory program tools.
            if binding is None:
                return
            if owner != 'program' and binding.advisory:
                if (name, space) not in self.result_slots:
                    return
                if not self.constrained and not self._strict_peer():
                    adapter = bool(self.execution or self.program or self.search_slots)
                    if adapter or self.force_first:
                        return value, binding.schema, adapter
                    return
            _check_schema_value(value, binding.schema, rid, 'Function arguments differ from declaration')


def _check_discovery_names(tools, rid):
    """A single historical catalog cannot override itself, even in progress."""
    slots, namespaces, labels = set(), set(), set()
    invalid = ResponseStreamProtocolError('Invalid or duplicate search declaration', rid)
    search = False
    rows = _tool_rows(tools, rid)
    for kind, name, space, *_ in rows:
        if kind == 'mcp':
            if not _short_text(name, 256) or name in labels:
                raise invalid
            labels.add(name)
        else:
            if not _tool_name(name) or (name, space) in slots:
                raise invalid
            slots.add((name, space))
    for tool in tools:
        if _field(tool, 'type') == 'tool_search':
            if search or tool.get('execution', 'server') not in ('client', 'server'):
                raise invalid
            search = True
        if _field(tool, 'type') == 'namespace':
            name = _field(tool, 'name')
            if not _tool_name(name) or name in namespaces:
                raise invalid
            namespaces.add(name)
    return rows


def _registered_clients(tools, rid, *, initial, history=()):
    """Validate one declaration group before applying any later replacements."""
    named = [t for t in tools if _field(t, 'type') in ('namespace', 'function', 'custom')]
    rows = _check_discovery_names(named, rid)
    # HasResponsesToolDiscovery validates all parameter definitions, even
    # advisory or superseded ones. Ordinary non-strict tools stay advisory.
    discovery = (not initial or any(row[-1] for row in rows) or any(_search_history_row(t) for t in history))
    for tool in tools:
        if _field(tool, 'type') == 'tool_search':
            discovery = True
            # Search accepts a boolean root. Ordinary function parameters
            # and output_schema still require an object when supplied.
            if _field(tool, 'parameters') is not None and type(tool['parameters']) is not bool:
                _declaration_schema(tool['parameters'], rid, result=True)
        elif _field(tool, 'defer_loading') is True:
            discovery = True
    invalid = ResponseStreamProtocolError('Invalid registered client declaration', rid)
    if len(rows) > 128:
        raise invalid
    for group in named:
        children = [group]
        if _field(group, 'type') == 'namespace':
            if (not isinstance(group, dict) or group.keys() != {'type', 'name', 'description', 'tools'}
                    or not isinstance(group['description'], str)):
                raise invalid
            children = group['tools']
        for child in children:
            if not isinstance(child, dict):
                raise invalid
            # Top-level custom declarations allow explicit nulls which the
            # stored additional_tools schema does not represent.
            # A stored top-level function projects missing keys to null.
            # Leave the original and its cursor fingerprint untouched.
            shape = dict(parameters=None, strict=None) | child if child['type'] == 'function' else child
            if initial and child['type'] == 'custom':
                shape = {k: v for k, v in child.items() if v is not None or k not in ('description', 'format')}
            view = dict(type='additional_tools', id='shape_only', role='developer', tools=[shape])
            if not _write_reference(view, ()):
                raise invalid
            if child['type'] == 'function':
                params = child.get('parameters')
                if params is not None:
                    if not isinstance(params, dict) or not isinstance(params.get('properties', {}), dict):
                        raise invalid
                    if child.get('strict') is True or discovery:
                        _declaration_schema(params, rid, result=child.get('strict') is not True)
                    if child.get('strict') is None:
                        _argument_binding(child, rid)
                if child.get('output_schema') is not None:
                    _declaration_schema(child['output_schema'], rid, result=True)
    # SameSlot replaces a function with a custom tool of the same name,
    # without erasing other namespace children. Initial deferred entries
    # only become active through an actual history update.
    return {(name, space): (kind, direct) for kind, name, space, direct, _, _, deferred in rows
            if not (initial and deferred)}


def _client_matches(options, name):
    """ToolSelection tries global, then qualified, then bare names."""
    return ([key for key in options if key == (name, None)] or
            [key for key in options if key[1] and key[1] + '.' + key[0] == name] or
            [key for key in options if key[0] == name])


def _registered_selectors(choice, rid):
    """Use the same public selector grammar before and after live overrides."""
    invalid = ResponseStreamProtocolError('Invalid tool choice selector', rid)
    if isinstance(choice, str):
        if choice not in ('none', 'auto', 'required'):
            raise invalid
        return ()
    selectors = [choice]
    if _field(choice, 'type') == 'allowed_tools':
        selectors = _field(choice, 'tools')
        if (not isinstance(choice, dict) or choice.keys() != {'type', 'mode', 'tools'}
                or choice.get('mode') not in ('auto', 'required')
                or not isinstance(selectors, (list, tuple)) or not 1 <= len(selectors) <= 128):
            raise invalid
    kinds = ('function', 'custom', 'mcp', 'file_search', *_WEB_SEARCH_TYPES, *_DIRECT_SELECTIONS)
    if any(_field(t, 'type') not in kinds for t in selectors):
        raise invalid
    return selectors


def _registered_client_selection(selectors, clients, rid, *, registration=False, known=True):
    invalid = ResponseStreamProtocolError('Invalid client tool choice selector', rid)
    selected = set()
    for selector in selectors:
        kind = _field(selector, 'type')
        if kind not in ('function', 'custom'):
            continue
        name = _field(selector, 'name')
        if not isinstance(selector, dict) or selector.keys() != {'type', 'name'} or not _tool_name(name):
            raise invalid
        if not known:
            continue
        options = [key for key, (family, _) in clients.items() if family == kind]
        # Match ToolSelection before checking who may call the winner.
        matches = _client_matches(options, name)
        if not matches:
            # Registration normalizes the choice but does not compile the
            # live output constraint. A later request can supply this name.
            if not registration or name.startswith(('q4t_ns_', 'q4t_builtin_')):
                raise invalid
            continue
        if len(matches) != 1 or not clients[matches[0]][1] or not registration and matches[0] in selected:
            raise invalid
        selected.add(matches[0])


def _check_catalog_capacity(tools, rows, rid):
    """Mirror PlanResponsesToolCatalog and ResolveResponsesToolHistory."""
    invalid = ResponseStreamProtocolError('Registered tool catalog exceeds capacity', rid)
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    slots, headers = {}, {}
    loaded = activations = 0

    def width(value):
        try:
            return sum(len(chunk.encode()) for chunk in _history_json(value, encoder))
        except (TypeError, ValueError, RecursionError, OverflowError):
            raise invalid from None

    def public_width(tool):
        if not isinstance(tool, Mapping):
            raise invalid
        if tool.get('type') == 'function':
            binding = _argument_binding(tool, rid)
            tool = dict(tool, parameters=binding.schema, strict=binding.strict)
        return width(tool)

    def add(group, *, initial=False, complete=True):
        nonlocal loaded, activations
        if not isinstance(group, (list, tuple)) or len(group) > 128:
            raise invalid
        # CaptureMcpCredentials precedes invocation planning. Registration
        # still checks the unmodified definition against its separate cap.
        group = [{k: v for k, v in t.items() if k not in ('headers', 'authorization')}
                 if isinstance(t, Mapping) and t.get('type') == 'mcp' else t for t in group]
        if width(group) > 2 << 20:
            raise invalid
        declared = 0
        payload = 1 if group else 2
        for tool in group:
            namespace = _field(tool, 'type') == 'namespace'
            space = _field(tool, 'name') if namespace else None
            children = _field(tool, 'tools') if namespace else (tool,)
            if not isinstance(children, (list, tuple)) or namespace and not isinstance(space, str):
                raise invalid
            # A namespace wraps a nested array. Its empty header includes
            # both brackets. The outer separator pays for the first child.
            if namespace:
                header = width(dict(tool, tools=[]))
                payload += header
            for child in children:
                kind = _field(child, 'type')
                # A top-level search is removed before expanding callables.
                # It still consumes one active slot in the resolved catalog.
                if namespace or kind != 'tool_search':
                    declared += 1
                    if declared > 128:
                        raise invalid
                if not complete:
                    continue
                # Only the initial active search gains a default. An
                # explicit activation uses the original definition.
                if initial and kind == 'tool_search' and 'execution' not in child:
                    child = dict(child, execution='server')
                amount = 1 + public_width(child)
                payload += amount
                if initial and _field(child, 'defer_loading') is True:
                    continue
                if kind in ('function', 'custom'):
                    key = ('named', space, _field(child, 'name'))
                elif kind == 'mcp':
                    key = ('mcp', _field(child, 'server_label'))
                else:
                    key = (kind,)
                if any(k is not None and not isinstance(k, str) for k in key):
                    raise invalid
                if namespace:
                    headers[space] = header
                # Initial repeated built-ins occupy distinct slots. Later
                # updates replace only the first matching slot.
                if initial and key in slots:
                    key = (*key, len(slots))
                slots[key] = amount
                if len(slots) > 128:
                    raise invalid
        if complete and not initial:
            activations += 1
            loaded += payload
            if (activations > 128 or loaded > 8 << 20
                    or 1 + sum(headers.values()) + sum(slots.values()) > 2 << 20):
                raise invalid

    add(tools if tools is not None else (), initial=True)
    for row in rows:
        kind = _field(row, 'type')
        if kind in ('additional_tools', 'tool_search_output'):
            add(_field(row, 'tools'), complete=(kind == 'additional_tools' or
                                               _field(row, 'status') in (None, 'completed')))


def _search_shape(row):
    """Project retained file numbers for the item union's type-only checks."""
    if _field(row, 'type') not in ('additional_tools', 'tool_search_output') or not isinstance(row.get('tools'), list):
        return row

    # All numeric nodes of this union member only require JSON numbers.
    # The original values, never these placeholders, reach _file_limit,
    # weight validation, page and checkpoint comparisons.
    def shape(v):
        if type(v) is Decimal and v.is_finite():
            return 0
        if isinstance(v, list):
            return [shape(item) for item in v]
        if isinstance(v, dict):
            return {k: shape(item) for k, item in v.items()}
        return v

    return dict(row, tools=[shape(t) if _field(t, 'type') == 'file_search' else t for t in row['tools']])


def _check_prompt_searches(rows, rid, posted=None):
    """Check registration literals, then the complete resolved history at use."""
    searches = _SearchHistory(rid, True)
    offset = len(rows) - len(posted) if posted is not None else 0
    owners, others = set(), set()
    invalid = ResponseStreamProtocolError('Invalid registered tool search history', rid)
    for index, row in enumerate(rows):
        kind = _field(row, 'type')
        key = _field(row, 'id' if _mcp_has_result(row) else 'call_id')
        if kind in ('tool_search_output', 'additional_tools'):
            _check_discovery_names(_field(row, 'tools'), rid)
        if kind == 'additional_tools' and _field(row, 'role') != 'developer':
            raise invalid
        if kind not in (*_SEARCH_TYPES, 'additional_tools'):
            if isinstance(key, str):
                others.add(key)
            continue
        # Apply wire defaults only to literal input. A saved original has
        # already been projected and cannot supply missing fields by default.
        local = posted is not None and (index < offset or _item_reference(posted[index - offset]))
        if not isinstance(row, dict) or 'created_by' in row or not _stored_tool_json(row, local=local):
            raise invalid
        view = dict(row)
        if not local:
            if view.get('id') is None:
                view['id'] = 'shape_only'
            if kind in _SEARCH_TYPES:
                if view.get('status') is None:
                    view['status'] = 'completed'
                view.setdefault('execution', 'client')
                view.setdefault('call_id', None)
        elif index < offset and 'execution' not in view and _short_text(key, 256):
            # Legacy inherited histories can omit client execution. An
            # item_reference still requires the complete saved original.
            view['execution'] = 'client'
            row = dict(row, execution='client')
        if (not _application_id(view.get('id')) or not _write_projection(view, ())
                or not _write_reference(_search_shape(view) if local else view, ())
                or local and not _write_value_matches(view, row)):
            raise invalid
        if kind == 'additional_tools':
            continue
        searches.observe(view)
        if kind == 'tool_search_call' and view['status'] == 'completed' and view['execution'] == 'client':
            owners.add(key)
    searches.finish()
    if owners & others:
        raise invalid


_REGISTERED_CALLS = (*_CALL_TYPES, 'function_call_output', 'custom_tool_call_output')
_REGISTERED_AUTOMATIC = (*_HOSTED_SEARCH, 'code_interpreter_call')
_REGISTERED_ACTION_CALLS = (*_ACTION_TYPES, 'shell_call')
_REGISTERED_ACTIONS = (*_REGISTERED_ACTION_CALLS, *(k + '_output' for k in _REGISTERED_ACTION_CALLS))
_REGISTERED_MCP = (*_MCP_TYPES, 'mcp_approval_response')
_REGISTERED_HISTORY = ('reasoning', 'compaction', *_REGISTERED_AUTOMATIC, *_REGISTERED_ACTIONS,
                       *_REGISTERED_MCP, *_PROGRAM_TYPES)
_REGISTERED_AGENT = ('multi_agent_call', 'multi_agent_call_output')
_REGISTERED_LITERALS = (*_SEARCH_TYPES, *_REGISTERED_CALLS, *_REGISTERED_HISTORY, *_REGISTERED_AGENT)


def _agent_history_row(row):
    kind = _field(row, 'type')
    return kind in _REGISTERED_AGENT or kind == 'message' and (
        'agent' in row if isinstance(row, Mapping) else _field(row, 'agent') is not None)


def _search_history_row(row):
    return _field(row, 'type') in (*_SEARCH_TYPES, 'additional_tools')


def _history_has(predicate, rows, request, history):
    return any(predicate(t) for group in (
        rows, _field(request, 'input'), _field(history, 'referenced_items'),
        _field(_field(history, 'inherited'), 'items'), _field(_field(history, 'sealed_prefix'), 'items'))
        if isinstance(group, (list, tuple)) for t in group)


def _registered_hosted_selection(selectors, files, web, actions, known, rid):
    """Expand allowed_tools after replacements, including hosted searches and direct action slots."""
    expanded = len(selectors)
    for selector in selectors:
        kind = _field(selector, 'type')
        if kind in _DIRECT_SELECTIONS:
            count = int(actions.get(kind, False))
        elif kind == 'file_search':
            count = files
        elif kind in _WEB_SEARCH_TYPES:
            preview = kind.startswith('web_search_preview')
            count = sum(n for k, n in web.items() if k.startswith('web_search_preview') == preview)
        else:
            continue
        expanded += count - 1
        if selector != {'type': kind} or known and (not count or expanded > 128):
            raise ResponseStreamProtocolError('Invalid hosted selection', rid)


def _effective_hosted_tools(request, defaults, history, rows, posted, rid):
    """Check a live override without treating a private MCP request as public."""
    initial = request.get('tools', defaults.get('tools')) or ()
    if not isinstance(initial, (tuple, list)):
        raise ResponseStreamProtocolError('Invalid registered tools', rid)
    actions = _registered_direct_slots(initial, rid, public='tools' not in request)
    clients = _registered_clients(initial, rid, initial=True, history=rows)
    files = 0
    web = dict.fromkeys(_WEB_SEARCH_TYPES, 0)
    for tool in initial:
        if _field(tool, 'type') == 'file_search':
            _registered_file_search(tool, rid, True)
            files += 1
        elif _field(tool, 'type') in _WEB_SEARCH_TYPES:
            _registered_web_search(tool, rid, True)
            web[tool['type']] += 1
    offset = len(rows) - len(posted)
    for i, row in enumerate(rows):
        kind = _field(row, 'type')
        if kind not in ('additional_tools', 'tool_search_output'):
            continue
        local = i < offset or _item_reference(posted[i - offset])
        slot = _registered_direct_slots(row['tools'], rid, public=local)
        additions = _registered_clients(row['tools'], rid, initial=False)
        if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
            actions = _check_direct_slots(actions | slot, rid)
            clients.update(additions)
        for tool in row['tools']:
            if _field(tool, 'type') == 'file_search':
                _registered_file_search(tool, rid, False, local=local)
                if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                    files = files or 1
            elif _field(tool, 'type') in _WEB_SEARCH_TYPES:
                _registered_web_search(tool, rid, False)
                if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                    web[tool['type']] = web[tool['type']] or 1
    known = ('tools' in request or 'tools' in defaults) and not any(
        request.get(k) is not None for k in ('agent', 'session'))
    if request.get('conversation') is not None or request.get('previous_response_id') is not None:
        known = known and _field(history, 'inherited') is not None
    if (any(_opaque_tools(t, i) for i, t in enumerate(rows)) or
            _field(history, 'sealed_prefix') is None and any(
                _field(t, 'type') == 'reasoning' and _field(t, 'encrypted_content') for t in rows)):
        known = False
    choice = request.get('tool_choice', defaults.get('tool_choice', 'auto'))
    selectors = _registered_selectors(choice, rid)
    _registered_hosted_selection(selectors, files, web, actions, known, rid)
    _registered_client_selection(selectors, clients, rid, known=known)


def _registered_tail(sources, request, history, rid, multi_agent, materialize, discovery, defaults):
    """Check the combined relationship graph. Only the private batch check sees the tail."""
    named = _history_has(_agent_history_row, sources, request, history)
    if discovery:
        _check_prompt_searches(sources, rid)
    invalid = ResponseStreamProtocolError('Invalid registered agent history' if named else
                                          'Invalid registered tool search history', rid)
    # A tool-only follow-up must settle the template independently. Its
    # submitted tool results cannot stand in for an agent or a child message.
    suffix = () if materialize or request.get('input') is None else request['input']
    if isinstance(suffix, str):
        suffix = [dict(role='user', content=suffix)]
    if (named and multi_agent is False or not isinstance(suffix, (list, tuple))
            or len(sources) + len(suffix) > 4096):
        raise invalid
    posted = [*sources, *suffix]
    timeline = _tool_inputs(dict(request, input=posted), history, rid)
    if discovery:
        _check_prompt_searches(timeline, rid, posted)
        _check_catalog_capacity(request.get('tools', defaults.get('tools')), timeline, rid)
    # Even a message-only template may have an opaque live reference or
    # sealed prefix. Use the same resolved order as the dispatch catalog.
    _effective_hosted_tools(request, defaults, history, timeline, posted, rid)
    if history is None:  # _tool_inputs checked every ID in a resolved history.
        _message_ids(timeline, rid)
    if not discovery and not named:
        return ()
    offset = len(timeline) - len(posted)
    agents, other, ids = {}, set(), set()
    for index, row in enumerate(timeline):
        kind, key, identity = (_field(row, k) for k in ('type', 'call_id', 'id'))
        if not isinstance(row, Mapping) or _item_reference(row):
            raise invalid
        if identity is not None:
            if not _application_id(identity) or identity in ids:
                raise invalid
            ids.add(identity)
        if not _agent_history_row(row):
            if _mcp_has_result(row):
                key = identity
            if isinstance(key, str):
                if key in agents:
                    raise invalid
                other.add(key)
            continue
        reference = index >= offset and _item_reference(posted[index - offset])
        if kind == 'message' and (reference or index < offset):
            # _tool_inputs verified the owner, content and original scores.
            # The batch check below still binds this child to its wait.
            continue
        if not isinstance(row, dict) or not _stored_tool_json(row, local=reference or index < offset):
            raise invalid
        view = row
        if kind != 'message' and identity is None and not reference and index >= offset:
            view = dict(row, id='shape_only')
        if not _conversation_shape(view, _COMPACT_AGENT_SHAPES[kind]):
            raise invalid
        if reference:
            # Saved output identities and their public projections remain strict.
            _agent_owner(row, rid)
            public = dict(row)
            if not _write_projection(public, ()) or not _write_value_matches(public, row):
                raise invalid
        if kind == 'message':
            if not row['content']:
                raise invalid
            continue
        if not _short_text(key, 256) or key in other:
            raise invalid
        if kind == 'multi_agent_call':
            _json_object(row['arguments'], rid, 'agent arguments')
            if key in agents:
                raise invalid
            agents[key] = row['action']
        elif agents.get(key) != row['action']:
            raise invalid
        else:
            # Keep spent IDs reserved even after the result.
            agents[key] = None
    if any(agents.values()):
        raise invalid
    start = offset + len(sources)
    tail = timeline[start:]
    # ResolveFunctionOutputIds precedes the native batch check. Resolve
    # only private copies. The stored parent page must still match later.
    last = next((i for i in reversed(range(start, len(timeline)))
                 if timeline[i].get('type') == 'function_call_output'
                 and timeline[i].get('call_id') is None), None)
    if last is not None:
        posted = dict(request)
        posted.pop('prompt', None)
        slots = {}
        actions = _pending_functions(timeline[:last + 1], posted, history, rid, slots, offset)
        if not _write_inferred_targets(actions, slots.keys(), {}, resolve=True):
            raise invalid
        for position, index in slots.items():
            if index >= start:
                tail[index - start] = dict(timeline[index], call_id=actions[position]['call_id'])
    return tail

def _registered_programs(rows, prior, sources, rid):
    invalid = ResponseStreamProtocolError('Invalid registered program history', rid)
    programs = set()
    for item in prior:
        key = _field(item, 'call_id')
        if _short_text(key, 256):
            if _field(item, 'type') == 'program':
                programs.add(key)
            elif _field(item, 'type') == 'program_output':
                programs.discard(key)
    check_children = False
    references = set()
    for source, row in zip(sources, rows):
        kind, key = _field(row, 'type'), _field(row, 'call_id')
        reference = _item_reference(source) or _projected_result(source)
        if kind in _PROGRAM_TYPES:
            _snapshot_item(row, rid)
            if kind == 'program':
                if key in programs:
                    raise invalid
                programs.add(key)
            elif key not in programs:
                raise invalid
            else:
                programs.remove(key)
            check_children = True
        elif _field(_field(row, 'caller'), 'type') == 'program':
            caller = row['caller']
            if (not isinstance(caller, dict) or set(caller) != {'type','caller_id'}
                    or not _short_text(caller['caller_id'], 256) or caller['caller_id'] not in programs
                    or kind not in (*_REGISTERED_CALLS, 'shell_call', 'shell_call_output',
                                    'apply_patch_call', 'apply_patch_call_output') or
                    not _short_text(key, 256) and not (key is None and kind == 'function_call_output')):
                raise invalid
            if kind == 'function_call':
                _json_object(row.get('arguments'), rid, 'program child arguments')
            if kind in (*_CALL_TYPES, 'shell_call', 'apply_patch_call'):
                if reference:
                    references.add(key)
            elif key in references and not reference:
                raise invalid
            check_children = True
    return check_children


def _registered_action(row, rid, reference, pending, seen, aliases):
    """Check a historical pair. Do not grant the runner permission to repeat it."""
    invalid = ResponseStreamProtocolError('Invalid registered client action history', rid)
    if (not isinstance(row, dict) or not _stored_tool_json(row, local=reference)
            or 'created_by' in row or (row.get('caller') not in (None, {'type':'direct'}) and
                                       _field(row.get('caller'), 'type') != 'program')):
        raise invalid
    kind, key, item_id = row['type'], row.get('call_id'), row.get('id')
    if not reference and not _conversation_shape(row, _ACTION_INPUT_SHAPES[kind]):
        raise invalid
    if kind in ('computer_call', 'local_shell_call', 'local_shell_call_output') and not _application_id(item_id):
        raise invalid
    # Use the stored input shape for validation, retaining omissions in the
    # original. The input page binds each service-assigned ID separately.
    view = dict(row, id=item_id or 'shape_only')
    if kind in ('computer_call_output', 'shell_call', 'shell_call_output') and row.get('status') is None:
        view['status'] = 'completed'
    if kind == 'shell_call':
        if not isinstance(row.get('action'), dict):
            raise invalid
        view.setdefault('environment', None)
        view['action'] = dict(row['action'])
        view['action'].setdefault('timeout_ms', None)
        view['action'].setdefault('max_output_length', None)
    elif kind == 'shell_call_output':
        view.setdefault('max_output_length', None)
    elif kind == 'computer_call_output' and view.get('acknowledged_safety_checks') is None:
        view.pop('acknowledged_safety_checks', None)
    elif kind == 'local_shell_call_output' and 'call_id' not in row:
        key = view['call_id'] = aliases.get(item_id)
    allowed = {'shell_call': ('completed','incomplete'), 'shell_call_output': ('completed','incomplete'),
               'apply_patch_call_output': ('completed','failed'), 'local_shell_call_output': (None,'completed')}
    if (not _short_text(key, 256) or view.get('status') not in allowed.get(kind, ('completed',))
            or not _response_reference(view)):
        raise invalid
    if kind in _REGISTERED_ACTION_CALLS:
        if key in seen:
            raise invalid
        if kind == 'computer_call':
            _computer_snapshot(view, rid, None)
        if kind == 'local_shell_call':
            if key in aliases or item_id in aliases:
                raise invalid
            aliases[item_id] = aliases[key] = key
        seen.add(key)
        pending[key] = row
    else:
        target = pending.pop(key, None)
        if not target or target['type'] + '_output' != kind:
            raise invalid
        if kind == 'local_shell_call_output' and (aliases.get(key) != key or aliases.get(item_id, key) != key):
            raise invalid
        if kind == 'computer_call_output' and (
                not _screenshot_source(view['output'], allow_hidden=reference)
                or not _computer_confirmed(view, _computer_checks(target['pending_safety_checks']))):
            raise invalid
    return view


def _registered_mcp(rows, prior, request, rid, *, followup):
    """Compare retained MCP records without promoting historical decisions."""
    if not any(_field(t, 'type') in _REGISTERED_MCP for t in rows):
        return rows
    invalid = ResponseStreamProtocolError('Invalid registered MCP history', rid)
    records = _McpApprovals([], None, rid)
    targets = set()
    for item in prior:
        if _field(item, 'type') in _REGISTERED_MCP:
            records.observe(item, rid)
    # Only an authenticated compaction can make a decision historical.
    # The service authenticates the envelope. We require its public identity.
    body = request.get('input')
    sealed = isinstance(body, (list, tuple)) and any(
        _field(t, 'type') == 'compaction' and _compaction_id(t) for t in body)
    for row in reversed(rows):
        kind = _field(row, 'type')
        if kind == 'compaction':
            sealed = True
        if kind not in _REGISTERED_MCP:
            continue
        if not isinstance(row, dict) or not _stored_tool_json(row, local=True):
            raise invalid
        key = row.get('approval_request_id')
        view = row
        if kind == 'mcp_approval_response':
            # The tool-only continuation verifies reviewed decisions against
            # the actual submission. An extra live template decision is not
            # one of those submitted outputs.
            if followup and not sealed:
                raise invalid
            view = dict(row, id='shape_only' if row.get('id') is None else row['id'])
            view.setdefault('request_id', key)
            if not _short_text(key, 1024):
                raise invalid
        else:
            _hosted_identity(row, kind, rid)
            if kind == 'mcp_list_tools':
                _mcp_directory(row, rid)
            else:
                status = row.get('status')
                if status not in ('incomplete', 'in_progress'):
                    _json_object(row.get('arguments'), rid, 'MCP arguments')
                if kind == 'mcp_approval_request':
                    key = row.get('id')
                else:
                    if key is not None and not _short_text(key, 1024):
                        raise invalid
                    if isinstance(row.get('error'), str):
                        raise invalid  # New definitions must contain an object.
                    _mcp_receipt(view, rid, projected=True)
        if not _application_id(view.get('id')) or not _response_reference(view):
            raise invalid
        if key is not None:
            targets.add(key)
        records.observe(view, rid)
    records.check_local(rid, targets)
    return rows


def _registered_history(row, rid):
    """Preserve literal input. Only the service can authenticate an opaque prefix."""
    invalid = ResponseStreamProtocolError('Invalid registered history item', rid)
    if not isinstance(row, dict) or 'created_by' in row or not _stored_tool_json(row):
        raise invalid
    if row['type'] == 'compaction':
        identity = _compaction_id(row)
        if identity is None:
            raise invalid
        # CanonicalItem takes an omitted ID from the compaction envelope.
        row = dict(row, id=identity)
    if not _application_id(row.get('id')) or not _response_reference(row):
        raise invalid
    return row


def _registered_rows(rows, request, history, rid, exact):
    """Resolve only the registered part. The full input consumes each original once."""
    invalid = ResponseStreamProtocolError('Invalid registered item reference', rid)
    refs = [t for t in rows if _item_reference(t) or _projected_result(t)]
    if not refs and not exact and (not rows or _field(rows[0], 'type') != 'compaction'):
        return rows
    if not all(isinstance(t, dict) and _application_id(t.get('id')) for t in refs):
        raise invalid
    originals = history.get('referenced_items', ()) if isinstance(history, Mapping) else ()
    if not isinstance(originals, (list, tuple)) or len(originals) > 4096:
        raise invalid
    if not exact:
        # Parent and single readers share the list with ordinary input.
        keys = {t['id'] for t in refs}
        originals = [t for t in originals if _application_id(_field(t, 'id')) and _field(t, 'id') in keys]
    leading = rows[0] if rows else None
    if leading is not None and _item_reference(leading):
        leading = next((t for t in originals if _field(t, 'id') == leading['id']), None)
    local = dict(referenced_items=originals)
    if _field(leading, 'type') == 'compaction' and isinstance(history, Mapping):
        # Keep both the original seal and its independent binding. Trim the
        # verified prefix here because the full catalog consumes it later.
        local.update({k: history[k] for k in ('inherited', 'sealed_prefix') if k in history})
    resolved = _tool_inputs(dict(request, input=rows), local, rid)
    if len(resolved) > len(rows):
        resolved = resolved[len(resolved) - len(rows):]
    for i, (source, item) in enumerate(zip(rows, resolved)):
        # Local shell also accepts a legacy result named for its call.
        # Its alias is checked against the pending invocation below.
        if _field(source, 'type') == 'function_call_output' and _projected_result(source) and _projected_result(item):
            raise invalid
        if not _item_reference(source):
            continue
        kind = _field(item, 'type')
        if kind == 'message':
            # _tool_inputs checked the original. Its URL or scores may
            # legitimately differ from their later public projection.
            continue
        if (not isinstance(item, dict) or not _stored_tool_json(item, local=True) or 'created_by' in item
                or kind not in ('additional_tools', *_REGISTERED_LITERALS)):
            raise invalid
        view = dict(_mcp_page_item(item, rid))
        if kind == 'additional_tools' and item.get('role') != 'developer':
            raise invalid
        if kind in _REGISTERED_CALLS and item.get('status') != 'completed':
            raise invalid
        if kind.startswith('custom_'):
            # Input-list copies have status, the conversation shape does not.
            view.pop('status')
        public = dict(view)
        if ((not _agent_history_row(view) and not _response_reference(_search_shape(view))) or not _write_projection(public, ())
                or not _write_value_matches(public, view)):
            raise invalid
        resolved[i] = view
    return resolved


def _registered_calls(rows, request, history, rid, *, materialize=False, outputs=None, check_tools=None,
                      multi_agent=None, defaults=None):
    """Resolve settled direct calls in a private copy. Never dispatch history."""
    sources = rows
    rows = _registered_rows(rows, request, history, rid, materialize)
    discovery = _history_has(_search_history_row, sources, request, history)
    tail = _registered_tail(sources, request, history, rid, multi_agent, materialize, discovery, defaults or {})
    if not rows and not tail and not discovery and not _history_has(_agent_history_row, (), None, history):
        return rows
    invalid = ResponseStreamProtocolError('Unverified registered client call history', rid)
    prior = _field(_field(history, 'inherited'), 'items')
    if prior is None:
        prior = []
    if not isinstance(prior, (tuple, list)):
        raise invalid
    prefix = _field(_field(history, 'sealed_prefix'), 'items')
    if prefix is not None:
        if not isinstance(prefix, (list, tuple)) or len(prefix) + len(prior) + len(rows) > 4096:
            raise invalid
        prior = [*prefix, *prior]
    rows = _registered_mcp(rows, prior, request, rid, followup=materialize)
    program_rows = list(rows) if _registered_programs(rows, prior, sources, rid) else None
    seen = {_field(t, 'call_id') for t in prior if isinstance(_field(t, 'call_id'), str)}
    ids = {_field(t, 'id') for t in prior if isinstance(_field(t, 'id'), str)}
    # ResponsesInput keeps one batch across all three segments. Only the
    # registered rows are projected, so submitted inputs stay in their own slots.
    waiting = set()
    # A discovery can close alongside ordinary calls. Keep their original
    # targets after the first return so neither ID nor result can be reused.
    siblings = {}
    agent_waits = {}
    searches = 0
    returning = steering = automatic = False

    def observe(row, *, inherited=False):
        nonlocal returning, steering, automatic, searches
        kind, key = _field(row, 'type'), _field(row, 'call_id')
        if kind == 'local_shell_call_output' and key is None:
            key = aliases.get(_field(row, 'id'))
        active = bool(waiting or searches)
        child = _field(_field(row, 'caller'), 'type') == 'program'
        call = not child and kind in (*_CALL_TYPES, *_REGISTERED_ACTION_CALLS)
        if _consume_wait_child(agent_waits, waiting, row):
            return
        if active and kind == 'message' and _agent_history_row(row):
            raise invalid
        terminal = _mcp_has_result(row)
        if terminal:
            identity = _field(row, 'id')
            if not _application_id(identity) or identity in seen:
                raise invalid
            seen.add(identity)
        if discovery and child and isinstance(key, str) and key in siblings:
            raise invalid
        if active and (not inherited or searches):
            if kind in ('message', None):
                parts = row.get('content')
                if row.get('role') == 'user' and 'agent' not in row:
                    steering = True
                elif not (row.get('role') == 'assistant' and not steering and not returning
                          and (row.get('status') or 'completed') == 'completed' and 'agent' not in row
                          and isinstance(parts, list) and parts
                          and all(_field(p, 'type') == 'output_text' for p in parts)):
                    raise invalid
            elif kind in _REGISTERED_MCP:
                if steering and kind != 'mcp_approval_response' or terminal and returning:
                    raise invalid
            elif kind in _REGISTERED_AUTOMATIC:
                if steering:
                    raise invalid
            elif kind == 'multi_agent_call' or kind == 'program_output' or child and kind.endswith('_call'):
                if steering:
                    raise invalid
            elif kind in ('reasoning', 'tool_search_call', 'program'):
                if returning or automatic or steering:
                    raise invalid
            elif kind == 'additional_tools' or call and (returning or steering):
                raise invalid
        if not active and (kind in (None, 'message', 'additional_tools', 'reasoning', 'tool_search_call',
                                    'program', 'multi_agent_call') or call and returning):
            returning = automatic = steering = False
        if kind == 'multi_agent_call':
            waiting.add(key)
            _queue_agent_wait(agent_waits, row, key, rid)
        elif kind == 'multi_agent_call_output':
            waiting.discard(key)
            automatic = True
            if not waiting and not searches:
                steering = False
        elif kind == 'mcp_approval_response' and active:
            steering = True
        elif kind in _REGISTERED_AUTOMATIC or terminal or kind == 'program_output':
            automatic = True
        elif kind == 'tool_search_call' and (_field(row, 'status') or 'completed') == 'completed':
            searches += 1
        elif kind == 'tool_search_output' and _field(row, 'status') != 'in_progress':
            if searches:
                searches -= 1
            # A discovery result closes the batch only after all synchronous
            # calls (including calls in the previous response) have settled.
            returning = bool(waiting or searches)
            if not returning:
                automatic = steering = False
        elif kind in (*_REGISTERED_CALLS, *_REGISTERED_ACTIONS) and not child:
            if not _short_text(key, 256):
                raise invalid
            if discovery:
                if call:
                    if key in siblings:
                        raise invalid
                    if kind in _CALL_TYPES:
                        _call_item(dict(row, id=row.get('id') or 'shape_only'), rid)
                    siblings[key] = row
                else:
                    target = siblings.get(key)
                    if not target or kind != target['type'] + '_output':
                        raise invalid
                    if kind in _REGISTERED_CALLS:
                        if (row.get('caller') not in (None, {'type': 'direct'})
                                or not isinstance(row.get('output'), (str, list))
                                or any(row.get(k) is not None and row[k] != (target.get(k) or '')
                                       for k in ('name', 'namespace'))):
                            raise invalid
                    siblings[key] = None
            if call:
                if _call_async(row, rid) is not True:
                    waiting.add(key)
            else:
                waiting.discard(key)
                returning = True
                if not waiting and not searches:
                    steering = False
        elif inherited and kind == 'message' and _field(row, 'role') == 'user':
            steering = active

    aliases = {}
    for item in prior:
        if _field(item, 'type') == 'local_shell_call':
            pair = (_field(item, 'id'), _field(item, 'call_id'))
            if tail and any(not _short_text(alias, 256) or alias in aliases for alias in pair):
                raise invalid
            for alias in pair:
                if isinstance(alias, str):
                    aliases[alias] = pair[1]
        observe(item, inherited=True)
    pending, projected, calls, inferred = {}, [], [], set()
    stored_calls = set()
    for index, (source, row) in enumerate(zip(sources, rows)):
        reference = _item_reference(source) or _projected_result(source)
        kind = _field(row, 'type')
        if kind in _REGISTERED_HISTORY and kind not in (*_REGISTERED_ACTIONS, *_REGISTERED_MCP):
            row = _registered_history(row, rid)
        if kind in ('additional_tools', 'tool_search_output'):
            if check_tools:
                check_tools(row.get('tools'), reference)
            else:
                _registered_public_tools(row.get('tools'), rid, local=reference)
        item_id = _field(row, 'id')
        if item_id is not None:
            if not _application_id(item_id) or item_id in ids:
                raise invalid
            ids.add(item_id)
        call = kind in _CALL_TYPES
        if kind in ('program', 'multi_agent_call'):
            if row['call_id'] in seen:
                raise invalid
            seen.add(row['call_id'])
        if kind == 'tool_search_call' and (row.get('status') or 'completed') == 'completed':
            if row.get('execution', 'client') == 'client':
                key = row.get('call_id')
                if not _short_text(key, 256) or key in seen:
                    raise invalid
                seen.add(key)
        if kind not in _REGISTERED_CALLS:
            observe(_registered_action(row, rid, reference, pending, seen, aliases)
                    if kind in _REGISTERED_ACTIONS else row)
            projected.append(source if reference and not materialize else row)
            continue
        if (not isinstance(row, dict) or not _stored_tool_json(row, local=reference) or 'created_by' in row
                or (row.get('caller') not in (None, {'type': 'direct'}) and
                    _field(row.get('caller'), 'type') != 'program')
                or (kind != 'function_call_output' and 'id' in row and item_id is None)):
            raise invalid
        view = dict(row, id=item_id or 'shape_only')
        if kind.startswith('custom_'):
            if 'status' in row:
                raise invalid
        elif kind == 'function_call_output' and row.get('status') is None:
            view['status'] = 'completed'
        elif view.setdefault('status', 'completed') != 'completed':
            raise invalid
        key = row.get('call_id')
        if kind == 'function_call_output':
            for field in ('name', 'namespace'):
                if view.get(field) is None:
                    view.pop(field, None)
            if key is None:
                # First identify an independent local pair. Check it against
                # every inherited rival at the original position below.
                owner = _field(row.get('caller'), 'caller_id')
                matches = [k for k, t in pending.items() if t['type'] == 'function_call'
                           and _field(t.get('caller'), 'caller_id') == owner and all(f not in view or view[f] == t.get(f, '') for f in ('name', 'namespace'))]
                if item_id is not None or len(matches) != 1:
                    raise invalid
                key = view['call_id'] = matches[0]
                row = dict(row, call_id=key)
                if program_rows is not None:
                    program_rows[index] = row
                inferred.add(len(calls))
        if not _short_text(key, 256) or not _response_reference(view):
            raise invalid
        if call:
            if (key in seen or not _tool_name(row['name']) or
                    'namespace' in row and not _tool_name(row['namespace'])):
                raise invalid
            seen.add(key)
            pending[key] = row
            if reference:
                stored_calls.add(key)
        else:
            target = pending.pop(key, None)
            if (not target or target['type'] + '_output' != kind or
                    any(f in view and view[f] != target.get(f, '') for f in ('name', 'namespace'))):
                raise invalid
            if key in stored_calls:
                # A referenced invocation carries its own private result
                # contract. Only accept an independently saved historical pair.
                if not reference:
                    raise invalid
            elif (kind == 'function_call_output' and outputs is not None and
                  _field(row.get('caller'), 'type') != 'program'):
                outputs[key] = row['output']
        observe(row)
        projected.append(source if reference and not materialize else row)
        calls.append(view)
    if pending:
        raise invalid
    if inferred:
        posted = dict(request)
        posted.pop('prompt', None)
        _check_pending_targets(prior, posted, history, calls, inferred, {}, rid)
    if program_rows is not None:
        _pending_program_children([*prior, *program_rows], rid, None, {})
    # A legacy local result names a preceding call by its item ID or its
    # call ID. Only the private batch receives the resolved target.
    local = {row['call_id']: row for row in prior if _field(row, 'type') == 'local_shell_call'
             and _field(row, 'call_id') in waiting} if tail else {}
    for index, row in enumerate(tail):
        if row.get('type') in ('local_shell_call', 'local_shell_call_output'):
            source = request['input'][index]
            reference = _item_reference(source) or _projected_result(source) and row is not source
            row = _registered_action(row, rid, reference, local, seen, aliases)
        observe(row)
    # The tool-only follow-up validates its submitted results separately.
    if discovery and not materialize and waiting:
        raise invalid
    return projected


def _registered_file_search(tool, rid, top, *, local=False):
    """Validate a retained file_search without accessing a vector store."""
    invalid = ResponseStreamProtocolError('Invalid registered file search declaration', rid)
    # Top-level REST filters default to eq. A stored input item still
    # needs its exact item shape. Do not change the retained declaration.
    predicate = _field(tool, 'filters')
    shape = tool
    if top and isinstance(predicate, dict) and 'type' not in predicate:
        shape = dict(tool, filters=dict(predicate, type='eq'))
    view = dict(type='additional_tools', id='shape_only', role='developer', tools=[shape])
    if (not isinstance(tool, dict) or not _stored_tool_json(tool, local=local)
            or not _write_reference(_search_shape(view) if local else view, ())):
        raise invalid
    stores = tool['vector_store_ids']
    if (len(stores) > 16 or len(set(stores)) != len(stores)
            or any(not _application_id(k) or not k.startswith('vs_') for k in stores)):
        raise invalid
    _file_limit(tool, rid, wire=not local, local=local)
    hybrid = tool.get('ranking_options', {}).get('hybrid_search')
    if hybrid is not None:
        weights = (hybrid['embedding_weight'], hybrid['text_weight'])
        try:
            if any(v < 0 or not math.isfinite(v) or v and not float(v) for v in weights) or not any(weights):
                raise invalid
        except OverflowError:
            raise invalid from None


_DIRECT_SELECTIONS = ('code_interpreter', 'local_shell', 'shell', 'apply_patch',
                      'programmatic_tool_calling', *_COMPUTER_TOOLS)


def _registered_direct_slots(tools, rid, *, public):
    """Record explicit direct-call slots. Later groups replace only the types they contain."""
    slots = {}
    invalid = ResponseStreamProtocolError('Invalid registered action declaration', rid)
    for tool in tools:
        kind = _field(tool, 'type')
        if kind not in _DIRECT_SELECTIONS:
            continue
        if not isinstance(tool, dict) or kind in slots:
            raise invalid
        callers = tool.get('allowed_callers')
        if callers is not None and (not isinstance(callers, list) or not callers
                                    or any(v not in ('direct', 'programmatic') for v in callers)
                                    or len(set(callers)) != len(callers)):
            raise invalid
        # Validate closed field sets even for a declaration superseded later.
        view = dict(type='additional_tools', id='shape_only', role='developer', tools=[tool])
        if not _stored_tool_json(tool) or not _write_reference(view, ()):
            raise invalid
        slots[kind] = callers is None or 'direct' in callers
        if kind in _COMPUTER_TOOLS:
            _computer_declaration(tool, rid)
        if kind == 'shell':
            env = tool.get('environment')
            if _field(env, 'type') == 'local' and len(env.get('skills', ())) > 200:
                raise invalid
            owner = env['container_id'] if _field(env, 'type') == 'container_reference' else env
        elif kind == 'code_interpreter':
            owner = tool['container']
        else:
            continue
        if isinstance(owner, str) and (not _application_id(owner) or not owner.startswith('cntr_')):
            raise invalid
        policy = _field(owner, 'network_policy')
        grants = _field(policy, 'domain_secrets')
        if grants and (public or any(not g['domain'] or g['domain'] not in policy['allowed_domains'] for g in grants)):
            raise invalid
    return _check_direct_slots(slots, rid)


def _check_direct_slots(slots, rid):
    # The regular and preview declarations share a single native tool.
    if all(kind in slots for kind in _COMPUTER_TOOLS):
        raise ResponseStreamProtocolError('Duplicate computer tool', rid)
    return slots


def _registered_web_search(tool, rid, top):
    """Check the original web declaration without opening any source."""
    invalid = ResponseStreamProtocolError('Invalid registered web search declaration', rid)
    if not isinstance(tool, dict) or not _stored_tool_json(tool):
        raise invalid
    shape = tool
    # The legacy preview REST endpoint accepts this boolean but always uses
    # live access. It is not a field of the stored preview item schema.
    if top and tool['type'].startswith('web_search_preview') and 'external_web_access' in tool:
        if type(tool['external_web_access']) is not bool:
            raise invalid
        shape = dict(tool)
        del shape['external_web_access']
    view = dict(type='additional_tools', id='shape_only', role='developer', tools=[shape])
    if not _write_reference(view, ()):
        raise invalid
    _web_limit(tool, rid)


def _registered_public_tools(tools, rid, *, top=False, local=False):
    actions, _ = _registered_public_group(tools, rid, top=top, local=local)
    return actions


def _registered_public_group(tools, rid, *, top=False, local=False, history=()):
    """Check public registration originals before applying live overrides."""
    invalid = ResponseStreamProtocolError('Invalid registered tool declaration', rid)
    if not isinstance(tools, list) or len(tools) > 128:
        raise invalid
    labels = set()
    for tool in tools:
        if _field(tool, 'type') == 'namespace' and isinstance(_field(tool, 'tools'), list):
            if any(_field(t, 'type') in ('mcp', 'file_search', *_DIRECT_SELECTIONS, *_WEB_SEARCH_TYPES) for t in tool['tools']):
                raise invalid
        if _field(tool, 'type') == 'file_search':
            _registered_file_search(tool, rid, top, local=local)
            continue
        if _field(tool, 'type') in _WEB_SEARCH_TYPES:
            _registered_web_search(tool, rid, top)
            continue
        if _field(tool, 'type') != 'mcp':
            continue
        # PlanResponsesMcpDefinition also validates directories which never
        # activate. An omitted endpoint is only valid on a redacted live request.
        view = dict(type='additional_tools', id='shape_only', role='developer', tools=[tool])
        if (not isinstance(tool, dict) or not _stored_tool_json(tool)
                or not _write_reference(view, ()) or not _short_text(tool.get('server_label'), 256)
                or tool['server_label'] in labels or _mcp_target_pin(tool, rid, False) is None
                or tool.get('authorization', '') != '' or tool.get('headers') not in (None, {})
                or len(tool.get('server_description', '').encode()) > 65536
                or len(json.dumps(tool, ensure_ascii=False, separators=(',', ':')).encode()) > 1 << 20):
            raise invalid
        labels.add(tool['server_label'])
        if 'tunnel_id' in tool and not _short_text(tool['tunnel_id'], 256):
            raise invalid
        if 'server_url' in tool:
            url = tool['server_url']
            if len(url) > 8192 or re.search(r'[^\x21-\x7e]|\\', url):
                raise invalid
            # Validate the authority without normalizing the saved target.
            authority = re.match(r'https?://[^/?#]+', url.lower())
            if not authority:
                raise invalid
            _web_host(authority[0] + '/', rid)
        _tool_rows([tool], rid)
        _McpPolicy(tool, rid)
    return (_registered_direct_slots(tools, rid, public=True),
            _registered_clients(tools, rid, initial=top, history=history))


def _registered_public_catalog(definition, rid):
    """Resolve the public selectors visible at registration, before overrides."""
    # The registry limits each original definition before live overrides.
    # Runtime variables, expanded instructions and the other turn are separate.
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    remaining = 256 * 1024
    try:
        for part in _history_json(definition, encoder):
            remaining -= len(part.encode())
            if remaining < 0:
                break
    except (ValueError, TypeError, RecursionError):
        raise ResponseStreamProtocolError('Invalid registered prompt definition', rid) from None
    if remaining < 0:
        raise ResponseStreamProtocolError('Registered prompt definition exceeds 256 KiB', rid)
    settings = definition['request']
    fields = {*_REGISTERED_OPTIONS, 'input', 'text', 'tools', 'tool_choice', 'parallel_tool_calls',
              'max_tool_calls', 'top_logprobs', 'include'}
    if definition.keys() - {'api', 'request', 'variables'} or settings.keys() - fields:
        raise ResponseStreamProtocolError('Invalid registered prompt definition fields', rid)
    # Live overrides cannot repair invalid original limits or include selectors.
    _tool_settings(settings, rid, stored=True)
    if not _RETRIEVAL_FIELDS.issuperset(_score_options(settings, rid)[1]):
        raise ResponseStreamProtocolError('Invalid registered prompt selectors', rid)
    invalid = ResponseStreamProtocolError('Invalid registered tool selection', rid)
    tools = settings.get('tools', [])
    rows = settings.get('input')
    if isinstance(rows, list) and len(rows) > 512:
        raise invalid
    history = rows if isinstance(rows, list) else ()
    actions, clients = _registered_public_group(tools, rid, top=True, history=history)
    _check_catalog_capacity(tools, history, rid)
    active = {t['server_label']: t for t in tools
              if _field(t, 'type') == 'mcp' and not t.get('defer_loading')}
    files = sum(_field(t, 'type') == 'file_search' for t in tools)
    # SameSlot replaces one exact type. Public choice expands to the whole
    # family, including the dated alias, only after those replacements.
    web = {kind: sum(_field(t, 'type') == kind for t in tools) for kind in _WEB_SEARCH_TYPES}
    if isinstance(rows, list):
        for row in rows:
            kind = _field(row, 'type')
            if kind not in ('additional_tools', 'tool_search_output'):
                continue
            # At registration item references have not been resolved.
            group = _field(row, 'tools')
            slot, additions = _registered_public_group(group, rid)
            if slot or additions:
                if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                    actions = _check_direct_slots(actions | slot, rid)
                    clients.update(additions)
            for tool in group:
                family = _field(tool, 'type')
                if family in _WEB_SEARCH_TYPES:
                    if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                        web[family] = web[family] or 1
                if _field(tool, 'type') == 'file_search':
                    if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                        files = files or 1
                if _field(tool, 'type') == 'mcp':
                    if kind == 'additional_tools' or _field(row, 'status') in (None, 'completed'):
                        active[tool['server_label']] = tool
    selectors = _registered_selectors(settings.get('tool_choice', 'auto'), rid)
    _registered_hosted_selection(selectors, files, web, actions, True, rid)
    _registered_client_selection(selectors, clients, rid, registration=True)
    for selector in selectors:
        if _field(selector, 'type') != 'mcp':
            continue
        label, name = _field(selector, 'server_label'), _field(selector, 'name')
        if (not isinstance(selector, dict) or selector.keys() - {'type', 'server_label', 'name'}
                or not isinstance(label, str) or label not in active
                or name is not None and (not isinstance(name, str) or not name)):
            raise invalid
        policy = _McpPolicy(active[label], rid)
        if not policy.direct or name is not None and not policy.allowed(name, None):
            raise invalid


def _prompt_catalog(version, rid):
    """Only independently retained declarations. Never read response.tools."""
    if version is None:
        return None
    settings = _field(_field(version, 'definition'), 'request')
    if not isinstance(settings, Mapping):
        raise ResponseStreamProtocolError('Invalid registered prompt catalog', rid)
    # Registration checks the original configuration even if the request
    # overrides it. A matching response echo cannot repair a damaged record.
    tools = settings.get('tools', [])
    _registered_public_catalog(version['definition'], rid)
    search = False
    for tool in tools:
        if _field(tool, 'type') != 'tool_search':
            continue
        if (search or not isinstance(tool, dict) or not _stored_tool_json(tool)
                or tool.keys() - {'type', 'execution', 'description', 'parameters'}
                or tool.get('execution', 'server') not in ('server', 'client')
                or (tool.get('description') is not None and not isinstance(tool['description'], str))
                or (tool.get('parameters') is not None and not isinstance(tool['parameters'], (dict, bool)))):
            raise ResponseStreamProtocolError('Invalid registered search configuration', rid)
        search = True
    rows = settings.get('input')
    if isinstance(rows, str):
        # PromptRegistry prepends a user message even for an empty string.
        rows = [dict(role='user', content=rows)]
    if rows is None:
        rows = []
    if not isinstance(rows, list) or len(rows) > 512:
        raise ResponseStreamProtocolError('Invalid registered prompt input', rid)
    prefix = []
    for row in rows:
        if _item_reference(row) or _field(row, 'type') in _REGISTERED_LITERALS:
            prefix.append(row)
        elif _field(row, 'type') == 'additional_tools':
            if _field(row, 'role') != 'developer' or not isinstance(_field(row, 'tools'), list):
                raise ResponseStreamProtocolError('Invalid registered declaration', rid)
            prefix.append(row)
        elif _field(row, 'type') == 'message' or (_field(row, 'type') is None and _field(row, 'role')):
            # Keep message order in the cursor and in the pending-call check.
            prefix.append(row)
        else:
            # An unverified row cannot erase the catalog or the cursor binding.
            raise ResponseStreamProtocolError('Unverified registered prompt context', rid)
    # A complete q4t definition always contains the variable type table.
    # A historical probability-only record cannot prove an empty catalog.
    fields = ('tools', 'tool_choice', 'parallel_tool_calls', 'max_tool_calls', 'prompt_cache_options')
    defaults = {k: settings[k] for k in fields if k in settings}
    if isinstance(_field(version['definition'], 'variables'), Mapping):
        defaults.setdefault('tools', [])
    return (defaults, prefix) if defaults or prefix else None


def _registered_request(request, response_id, tool_history, prompt_version, outputs=None):
    """Use the same private prefix for parent validation and submitted targets."""
    registered = _prompt_catalog(prompt_version, response_id)
    request = _with_prompt_text(request, prompt_version)
    if registered is None and _history_has(_agent_history_row, (), None, tool_history):
        # A wait and its children may all be resolved from the local history.
        # Apply the same batch check without synthesizing a template.
        _registered_calls([], request, tool_history, response_id)
    if registered is not None:
        defaults, prefix = registered
        prefix = _registered_calls(prefix, request, tool_history, response_id, outputs=outputs,
                                   defaults=defaults)
        request = {**defaults, **request}
        # Partial records can constrain choice without proving a full catalog.
        if 'tools' in defaults:
            request.pop('prompt', None)
        # InputItems(null) contributes no items. Keep the original cursor spelling.
        rows = [] if request.get('input') is None else request['input']
        if isinstance(rows, str):
            rows = [dict(role='user', content=rows)]
        if not isinstance(rows, (list, tuple)):
            raise ResponseStreamProtocolError('Invalid registered request input', response_id)
        request['input'] = [*prefix, *rows]
    return request


def _calls_for(request, suffix=False, response_id=None, mcp_approval_requests=None, tool_history=None,
               projection=None, prompt_version=None):
    """Freeze identities and direct-call limits before consuming the first event."""
    outputs = {}
    request = _registered_request(request, response_id, tool_history, prompt_version, outputs)
    tools, choice = request.get('tools'), request.get('tool_choice')
    single = request.get('parallel_tool_calls') is False
    # A reasoning item can prevent catalog projection without affecting cache options.
    settings = prompt_version['definition']['request'] if prompt_version is not None else {}
    cache = request.get('prompt_cache_options', settings.get('prompt_cache_options'))
    prewarm = _field(cache, 'prewarm') is True
    plain = tools is None and choice is None and not single and not prewarm and request.get('max_tool_calls') is None
    # Make the empty input local to the catalog. The original request and
    # its checkpoint signature must distinguish omission from an empty list.
    source = dict(request, input=[]) if 'input' not in request and _fresh_input(request) else request
    registered = settings.get('input')
    # A verified empty template still binds this turn. A partial legacy
    # scoring record alone cannot establish the absence of decisions.
    count = len(registered) if isinstance(registered, list) and registered else None
    if count is None and isinstance(_field(_field(prompt_version, 'definition'), 'variables'), Mapping):
        count = 0
    catalog = _Catalog(source, response_id, mcp_approval_requests, tool_history, outputs, count)
    if 'tool_choice' in request:
        _check_original_choice(catalog, choice, response_id)
    plain = plain and not catalog.approvals.decisions
    permits, named, required = _call_selection(catalog, choice)
    return _Calls(catalog, permits, suffix, single=single or named, required=required,
                  prewarm=prewarm, plain=plain, projection=projection)


def _check_original_choice(catalog, choice, rid):
    """Resolve the submitted selector before the first event can change the directory."""
    selectors = _registered_selectors(choice, rid)
    known = catalog.client_catalog_complete and catalog.known_prefix and catalog.has_input
    if not selectors:
        # Hosted agent operations and server search may satisfy required.
        if (known and choice == 'required' and not catalog.append_agent_tools
                and not (catalog.program or catalog.execution or catalog.file_limits or catalog.web_limits
                         or any('direct' in owners for owners in catalog.actions.values())
                         or any(r[0] in ('function', 'custom') and r[3] for r in catalog.active)
                         or any(catalog.mcp[label].selectable for label in catalog.loaded_mcp))):
            raise ResponseStreamProtocolError('Required tool choice has no callable tool', rid)
        return
    clients = {(name, space): (family, direct) for family, name, space, direct, *_ in catalog.active
               if family in ('function', 'custom')}
    actions = {k: 'direct' in owners for k, owners in catalog.actions.items()}
    actions['programmatic_tool_calling'] = bool(catalog.program)
    preview = sum(row[0] for row in catalog.web_limits)
    web = {'web_search': len(catalog.web_limits) - preview, 'web_search_preview': preview}
    _registered_client_selection(selectors, clients, rid, known=known)
    _registered_hosted_selection(selectors, len(catalog.file_limits), web, actions, known, rid)
    # Different spellings can select the same callable. A whole-server
    # selector includes every named selector on that MCP server.
    selected, servers = set(), {}
    for item in selectors:
        if not isinstance(item, dict):
            raise ResponseStreamProtocolError('Invalid tool selector', rid)
        kind = item['type']
        if kind == 'mcp':
            label, name = item.get('server_label'), item.get('name')
            if (item.keys() - {'type', 'server_label', 'name'}
                    or not _short_text(label, 256) or name is not None and not _short_text(name, 256)):
                raise ResponseStreamProtocolError('Invalid MCP selector', rid)
            seen = servers.setdefault(label, set())
            if None in seen or name in seen or name is None and seen:
                raise ResponseStreamProtocolError('Duplicate MCP selector', rid)
            seen.add(name)
            if known:
                policy = catalog.mcp.get(label)
                if (label not in catalog.loaded_mcp or not policy or not policy.selectable
                        or name is not None and not policy.allowed(name, None)):
                    raise ResponseStreamProtocolError('MCP selector conflicts with request', rid)
            continue
        if kind in _WEB_SEARCH_TYPES:
            kind = 'web_search_preview' if kind.startswith('web_search_preview') else 'web_search'
        key = kind, item.get('name')
        if key in selected:
            raise ResponseStreamProtocolError('Duplicate tool selector', rid)
        selected.add(key)


def _call_selection(catalog, choice):
    selectors = None
    local = catalog.shell_env is not None and catalog.shell_env[0]
    direct_types = (*_DIRECT_TOOLS, 'shell') if local else _DIRECT_TOOLS
    named = _field(choice, 'type') in direct_types
    # A hosted action or program can satisfy required without a direct call.
    direct_only = catalog.direct_only and not catalog.append_agent_tools and (catalog.shell_env is None or local)
    required = named or (choice == 'required' and catalog.closed and direct_only)
    if choice == 'none':
        selectors = ()
    elif _field(choice, 'type') == 'allowed_tools':
        allowed = _field(choice, 'tools')
        selectors = allowed if isinstance(allowed, (tuple, list)) else ()
        required = _field(choice, 'mode') == 'required' and all(
            _field(t, 'type') in direct_types for t in selectors)
    elif _field(choice, 'type') is not None:
        # A forced hosted tool is also an allowlist for new direct calls.
        selectors = [choice]
    if selectors is not None:
        # PlanGeneration appends agent operations only for auto or required.
        catalog.agent_enabled = False
        catalog.mcp_choices = tuple((_field(t, 'server_label'), _field(t, 'name'))
                                    for t in selectors if _field(t, 'type') == 'mcp')
        selectors = [(_field(t, 'type'), _field(t, 'name')) for t in selectors]
        catalog.action_choices = tuple(t for t, _ in selectors)
        if not any(t == 'programmatic_tool_calling' for t, _ in selectors):
            catalog.program = False
        catalog.blocked = not any(t == 'tool_search' for t, _ in selectors)

    def resolve(family, target, candidate):
        # Native ToolSelection prefers global, then qualified, then unique bare names.
        members = [(n, ns) for t, n, ns, *_ in catalog.active
                   if t == family and (n, ns) in catalog.loaded]
        # Hidden history can add the candidate, but cannot erase a visible
        # global match or resolve an ambiguous unqualified name.
        if not catalog.client_catalog_complete and candidate not in members:
            members.append(candidate)
        matches = _client_matches(members, target)
        return (family, *matches[0]) if len(matches) == 1 else None

    def permits(identity, parents):
        kind, _, _, name, space, asynchronous, owner, parent = identity
        family = 'function' if kind == 'function_call' else 'custom'
        # A resumed program has a sealed catalog from its original turn.
        if owner == 'program' and parent in catalog.prior_programs:
            return parent in parents
        if catalog.reserved_agent_function(family, name, space, owner != 'program'):
            return False
        if catalog.client_catalog_complete or (name, space) in catalog.loaded:
            matches = [row for row in catalog.active if row[:3] == (family, name, space)]
            if len(matches) != 1:
                return False
            _, _, _, direct, child, declared_async, _ = matches[0]
            if asynchronous != declared_async:
                return False
            if owner == 'program':
                return child and (not catalog.closed or (catalog.program and parent in parents))
            if not direct:
                return False
        return owner == 'program' or selectors is None or any(
            t == family and resolve(t, target, (name, space)) == (family, name, space) for t, target in selectors)
    return permits, named, required


def _directory_only(output):
    # MCP discovery can publish directories before generation or prewarm.
    return isinstance(output, list) and all(_field(t, 'type') == 'mcp_list_tools' for t in output)


def _refused(output):
    """A native refusal may replace a forced call, even after reasoning."""
    visible = [item for item in output if _field(item, 'type') not in ('reasoning', 'mcp_list_tools')
               and not (_field(item, 'type') == 'message' and
                        ((_field(item, 'agent') is not None and
                          _field(_field(item, 'agent'), 'agent_name') != 'root')
                         or _field(item, 'phase') == 'commentary'))]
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

    def __init__(self, catalog, permits, suffix, *, single, required, prewarm, plain, projection):
        self.output_bindings = None
        self.capture_programs = None
        self.projection = projection
        self.catalog = catalog
        self.plain = plain
        self.permits = permits
        self.suffix = suffix
        self.single = single
        self.required = required
        # Missing history can hide a name, not the current turn's obligation.
        self.required_any = catalog.require_dispatch
        self.prewarm = prewarm
        self.legacy_failure = False
        self.rows = {}
        self.intervals = {}
        self.event_order = 0
        self.managed_events = []
        self.size = 0

    def restrict_prompt(self, resource, policy, rid):
        # Only narrow an omitted option. Never import declarations, schemas
        # or execution rights from the response's tools array.
        seen = policy['prompt_tools']
        if seen is None:
            return
        choice = _field(resource, 'tool_choice')
        if policy['choice'] is None and 'tool_choice' in seen:
            if choice is None:
                raise ResponseStreamProtocolError('Missing resolved prompt tool choice', rid)
            self.permits, named, self.required = _call_selection(self.catalog, choice)
            self.catalog.force_first |= choice == 'required'
            self.catalog.constrained |= _field(choice, 'type') is not None
            self.single |= named
            if self.required:
                self.plain = False
            if choice == 'none':
                self.catalog.agent_enabled = False
        if choice == 'required' or (_field(choice, 'type') == 'allowed_tools'
                                    and _field(choice, 'mode') == 'required'):
            self.required_any = True
            self.plain = False
        # PublicPromptCacheOptions does not echo the template's prewarm flag.
        if (policy['may_prewarm'] and _directory_only(_field(resource, 'output'))
                and _field(_field(resource, 'usage'), 'output_tokens') == 0):
            self.prewarm = True
        if seen.get('parallel_tool_calls') is False:
            self.single = True
            self.catalog.parallel = False
            self.catalog.constrained = True
        if seen.get('format') in ('json_object', 'json_schema'):
            self.catalog.constrained = True
        if seen.get('max_tool_calls') is not None:
            self.catalog.max_calls = min(self.catalog.max_calls, seen['max_tool_calls'])

    def accept(self, kind, event, response_id):
        self.event_order += 1  # Include intervening non-tool events.
        # A legacy interrupted owner may leave only a sequence-zero failure.
        if kind == 'response.failed' and _field(event, 'sequence_number') == 0:
            self.legacy_failure = True
        item = _field(event, 'item')
        argument = _ARG_EVENTS.get(kind)
        hosted = _HOSTED_EVENTS.get(kind)
        managed = _managed_prefix(item)
        if not argument and not hosted and (kind not in ('response.output_item.added', 'response.output_item.done')
                             or (not managed and _field(item, 'type') not in _DISPATCH_TYPES)):
            return False
        index = _field(event, 'output_index')
        if not _valid_sequence(index) or index >= 512:
            raise ResponseStreamProtocolError('Invalid tool output index', response_id)
        # Every direct call starts with item.added. A contiguous suffix
        # that first sees an argument or completion started inside the call.
        start = 0 if self.suffix and kind != 'response.output_item.added' else self.event_order
        interval = self.intervals.setdefault(index, [start, None])
        if kind == 'response.output_item.done':
            interval[1] = self.event_order
        row = self.rows.setdefault(index, {'parts': []})
        if 'done' in row:
            raise ResponseStreamProtocolError('Event after tool completion', response_id)
        if managed or row.get('managed'):
            key = 'start' if kind.endswith('.added') else 'done'
            if (not managed or hosted or argument or
                    (len(row) > 1 and (not row.get('managed') or key == 'start'))):
                raise ResponseStreamProtocolError('Conflicting managed function event', response_id)
            row['managed'] = True
            row[key] = _managed_snapshot(item, managed, response_id)
            self.managed_events.append((index, key, self.event_order))
            data = json.dumps(row[key], ensure_ascii=False, separators=(',', ':'))
        elif hosted:
            if len(row) > 1 and 'snapshot' not in row:
                raise ResponseStreamProtocolError('Hosted event replaces tool', response_id)
            data = _hosted_event(row, event, *hosted, response_id)
            if (kind == 'response.mcp_call_arguments.done' and 'start' in row
                    and row['start'][0] == 'mcp_call'):
                self.catalog.approvals.match(row['start'][5][0], data, response_id)
        elif not argument and _field(item, 'type') in _SNAPSHOT_TYPES:
            key = 'start' if kind.endswith('.added') else 'done'
            if len(row) > 1 and ('snapshot' not in row or key == 'start'):
                raise ResponseStreamProtocolError('Conflicting tool snapshot', response_id)
            row['snapshot'] = True
            row[key] = _snapshot_item(item, response_id, self.catalog, self.projection)
            if _field(item, 'type') in ('multi_agent_call', 'multi_agent_call_output'):
                if _agent_owner(event, response_id) != _agent_owner(item, response_id):
                    raise ResponseStreamProtocolError('Agent event owner differs from item', response_id)
            if _field(item, 'type') == 'mcp_call':
                # An interrupted item is diagnostic. The terminal budget check
                # still forbids unfinished calls on a completed response.
                if key == 'done' and row[key][4] in ('in_progress', 'calling'):
                    raise ResponseStreamProtocolError('Open MCP item marked done', response_id)
                partial = key == 'start' or row[key][4] == 'incomplete'
                decision = self.catalog.approvals.match(*row[key][5], response_id, partial=partial)
                receipt = _mcp_receipt(item, response_id, decision)
                self.catalog.approvals.check_receipt(row[key], receipt, response_id)
                if key == 'done':
                    row['receipt'] = receipt
            data = json.dumps(row[key], ensure_ascii=False, separators=(',', ':'))
        elif 'snapshot' in row:
            raise ResponseStreamProtocolError('Tool replaces snapshot', response_id)
        elif argument:
            tool, action = argument
            identity = (tool, _field(event, 'item_id'))
            if ('end' in row or row.setdefault('argument', identity) != identity
                    or not _short_text(identity[1], 256)):
                raise ResponseStreamProtocolError('Conflicting tool argument event', response_id)
            field = 'arguments' if tool == 'function_call' else 'input'
            data = _field(event, 'delta' if action == 'delta' else field)
            if not isinstance(data, str):
                raise ResponseStreamProtocolError('Invalid tool argument data', response_id)
            _call_event_identity(row, event, response_id)
            if action == 'done':
                row['end'] = data
            else:
                if data and 'program_input' in row:
                    raise ResponseStreamProtocolError('Program child input was already published', response_id)
                row['parts'].append(data)
        else:
            identity, data, status = _call_item(item, response_id)
            if kind.endswith('.added'):
                if len(row) != 1:
                    raise ResponseStreamProtocolError('Duplicate or late tool start', response_id)
                row['start'] = identity
                if identity[6] == 'program':
                    row['program_input'] = data
                elif data or status not in (None, 'in_progress'):
                    raise ResponseStreamProtocolError('Invalid direct tool start', response_id)
            else:
                if status == 'in_progress' or (status == 'incomplete' and 'end' in row):
                    raise ResponseStreamProtocolError('Invalid tool completion status', response_id)
                row['done'] = (identity, data, status)
            _call_event_identity(row, event, response_id)
        try:
            self.size += len(data.encode()) + 1
        except UnicodeError:
            raise ResponseStreamProtocolError('Invalid tool text', response_id) from None
        if self.size > 32 * 1024 * 1024:
            raise ResponseStreamProtocolError('Tool stream capacity exceeded', response_id)
        return True

    def _interval(self, row, identity, data, rid, *, allow_open, truncated=False):
        if (row is None or ('start' not in row and not self.suffix)
                or ('done' not in row and not allow_open)
                or ('end' not in row and not truncated and ('done' in row or not allow_open)
                    and ('start' in row or 'argument' in row))):
            raise ResponseStreamProtocolError('Missing tool event', rid)
        if (row.get('start', identity) != identity
                or ('done' in row and row['done'][:2] != (identity, data))
                or row.get('argument', identity[:2]) != identity[:2]
                or any(identity[i] != value for i, value in row.get('echo', {}).items())
                or row.get('end', data) != data):
            raise ResponseStreamProtocolError('Tool call differs from terminal', rid)
        # Program children are published atomically. A suffix may omit the
        # start, but cannot append bytes to a completed argument.
        if identity[6] == 'program':
            if row.get('program_input', data) != data or any(row['parts']):
                raise ResponseStreamProtocolError('Program child input differs from terminal', rid)
            return
        if not _matches_segment(''.join(row['parts']), data, begins='start' in row,
                                ends='end' in row or truncated):
            raise ResponseStreamProtocolError('Tool fragments differ from terminal', rid)

    def _mcp_call(self, snapshot, row, item, receipts, rid, *, partial=False):
        decision = self.catalog.approvals.match(*snapshot[5], rid, partial=partial)
        key = _field(item, 'approval_request_id')
        if key is not None:
            if decision is None:
                decision = self.catalog.approvals.echoes.get(key)
            if key in receipts:
                raise ResponseStreamProtocolError('Duplicate MCP approval receipt', rid)
            receipts.add(key)
        receipt = _mcp_receipt(item, rid, decision)
        self.catalog.approvals.check_receipt(snapshot, receipt, rid)
        if row is not None and 'done' in row and row.get('receipt') != receipt:
            raise ResponseStreamProtocolError('MCP receipt differs from terminal', rid)

    def _interrupted_mcp(self, row, item, directories, parents, receipts, rid):
        snapshot = _snapshot_item(item, rid, self.catalog, self.projection)
        kind, _, _, _, status, (identity, _) = snapshot
        partial = kind == 'mcp_call' and status in ('in_progress', 'incomplete') and 'end' not in row
        self.catalog.verify_mcp(snapshot, directories, parents, rid, partial=partial)
        if kind == 'mcp_call':
            self._mcp_call(snapshot, row, item, receipts, rid, partial=partial)
        if not row:
            return  # The journal may stop before the item is published.
        start = row.get('start')
        if (not row.get('snapshot') or row.get('done', snapshot) != snapshot
                or (start and start[:2] != snapshot[:2])):
            raise ResponseStreamProtocolError('MCP item differs from terminal', rid)
        if start:
            opened = snapshot
            if kind == 'mcp_call':
                opened = snapshot[:4] + ('in_progress', (identity, start[5][1]))
            elif kind == 'mcp_list_tools':
                opened = snapshot[:5] + ((identity, (None, ())),)
            if start != opened:
                raise ResponseStreamProtocolError('MCP start differs from terminal', rid)
        _verify_hosted(row, snapshot, item, rid)

    def _managed_interval(self, results, rid, stored):
        # Each checkpoint appends call.added/done then result.added/done.
        # Compare the observed slice in wire order, across all such pairs.
        seen = self.managed_events
        if not seen:
            return
        expected = [(idx, edge) for end in results for idx in (end - 1, end) for edge in ('start', 'done')]
        offset = 0
        if self.suffix and seen[0][:2] in expected:
            offset = expected.index(seen[0][:2])
        # Other events can occur between whole checkpoints. A cut inside
        # the four frames must actually touch the edge of the observed slice.
        if offset % 4 and seen[0][2] != 1:
            raise ResponseStreamProtocolError('Missing managed function event', rid)
        for i, (index, edge, position) in enumerate(seen):
            slot = offset + i
            if (slot >= len(expected) or expected[slot] != (index, edge)
                    or i and slot % 4 and position != seen[i - 1][2] + 1):
                raise ResponseStreamProtocolError('Reordered managed function events', rid)
        end = offset + len(seen)
        if end != len(expected) and (not stored or (end % 4 and seen[-1][2] != self.event_order)):
            raise ResponseStreamProtocolError('Missing managed function event', rid)

    def _interrupted(self, output, rid, state, *, stored):
        # Bind the observed interval without parsing or dispatching partial calls.
        for index, row in self.rows.items():
            if row.get('snapshot') and any(row[k][0] in _MCP_TYPES
                                           for k in ('start', 'hosted', 'done') if k in row):
                if (not isinstance(output, list) or index >= len(output)
                        or _field(output[index], 'type') not in _MCP_TYPES):
                    raise ResponseStreamProtocolError('MCP item missing from terminal', rid)
                continue  # Check all visible MCP items in output order below.
            if not isinstance(output, list) or index >= len(output):
                raise ResponseStreamProtocolError(f'Tool missing from {state} response', rid)
            item = output[index]
            kind, identifier = _field(item, 'type'), _field(item, 'id')
            prefix = _managed_prefix(item)
            if row.get('managed'):
                continue  # Bind both items in output order, including after a GET.
            if row.get('snapshot'):
                owner = (kind, None if kind == 'shell_call' else identifier)
                if (kind not in _SNAPSHOT_TYPES or row.get('hosted', owner) != owner
                        or 'start' in row and row['start'][:2] != (kind, identifier)):
                    raise ResponseStreamProtocolError('Interrupted tool identity changed', rid)
                if kind in _EXECUTION_ITEMS:
                    snapshot = _snapshot_item(item, rid, self.catalog, self.projection)
                    if (row.get('done', snapshot) != snapshot
                            or ('start' in row and row['start'] != _execution_start(snapshot))):
                        raise ResponseStreamProtocolError('Interrupted execution item changed', rid)
                    _verify_hosted(row, snapshot, item, rid)
                    continue
                if kind in _SEARCH_TYPES:
                    continue  # Verify both snapshots and pairing in output order.
                if kind == 'apply_patch_call' and 'start' in row:
                    final = _snapshot_item(item, rid, self.catalog, self.projection)
                    if (row['start'][2] is not None or final[2] is not None) and row['start'] != final:
                        raise ResponseStreamProtocolError('Interrupted program patch changed', rid)
                immutable = kind in _PROGRAM_TYPES
                expected = row.get('done', row.get('start') if immutable else None)
                if expected is not None and expected != _snapshot_item(item, rid, self.catalog, self.projection):
                    raise ResponseStreamProtocolError('Tool snapshot differs from terminal', rid)
            else:
                if prefix or kind not in _CALL_TYPES:
                    raise ResponseStreamProtocolError(f'Missing {state} call', rid)
                identity, data, status = _call_item(item, rid)
                if (('done' in row and row['done'][2] != status)
                        or (status == 'incomplete' and 'end' in row)):
                    raise ResponseStreamProtocolError(f'{state.capitalize()} call status changed', rid)
                # CloseItem ends a truncated item without arguments/input.done.
                # ProjectValue removes status from both public custom items.
                projected = kind == 'custom_tool_call' and status is None
                truncated = (state == 'incomplete' and 'done' in row
                             and (status == 'incomplete' or projected))
                # A truncated stream still closes each observed call. A GET
                # can bridge missing events, and failures can stop mid-item.
                self._interval(row, identity, data, rid,
                               allow_open=stored or state != 'incomplete', truncated=truncated)

    def verify(self, resource, response_id, *, stored):
        if response_id in self.catalog.origins:
            raise ResponseStreamProtocolError('Reused original program response ID', response_id)
        output = _field(resource, 'output')
        state = _field(resource, 'status')
        interrupted = state != 'completed'
        running = state in ('queued', 'in_progress')
        if (self.prewarm and state in ('completed', 'incomplete')
                and (not _directory_only(output) or _wire_text(resource)
                     or _field(resource, 'q4t_audio') is not None
                     or _field(resource, 'usage') is not None and not _zero_usage(_field(resource, 'usage'), 'output_tokens'))):
            raise ResponseStreamProtocolError('Unexpected prewarm output', response_id)
        if interrupted:
            self._interrupted(output, response_id, state, stored=stored)
            if not isinstance(output, list):
                return
        if not isinstance(output, list) or len(output) > 512:
            raise ResponseStreamProtocolError('Invalid response output', response_id)
        ids, matched, receipts = set(), set(), set()
        directories = self.catalog.prior_directories.copy()
        parents = self.catalog.prior_programs - self.catalog.ended_programs
        programs = dict(self.catalog.dispatches or {})
        call_ids = parents | self.catalog.ended_programs
        # Direct diagnostics can be partial. Their visible IDs still
        # cannot also belong to a fully published program child.
        interrupted_ids = Counter(_visible_client_ids(output)) if interrupted else None
        declared = {_field(t, 'call_id') for t in output
                    if _field(t, 'type') == 'program' and isinstance(_field(t, 'call_id'), str)}

        pending_programs = self.catalog.pending_programs.copy()
        program_events = {}

        def observed(parent, index):
            # A suffix can omit the parent, never reverse two observed
            # items from the same ordered program publication.
            if index not in self.intervals:
                return
            start, end = self.intervals[index]
            if parent in program_events and (program_events[parent] is None or program_events[parent] >= start):
                raise ResponseStreamProtocolError('Program events out of order', response_id)
            program_events[parent] = end

        def require_parent(parent):
            if parent not in parents:
                if self.catalog.program_history_complete or parent in call_ids or parent in declared:
                    raise ResponseStreamProtocolError('Unexpected or ended program', response_id)
                # An opaque prior turn can own a continuation without a new program item.
                parents.add(parent)
                call_ids.add(parent)

        def program(snapshot):
            kind, _, _, call, _, _ = snapshot
            if kind == 'program':
                if self.catalog.program is False or (
                        self.catalog.client_catalog_complete and not self.catalog.program):
                    raise ResponseStreamProtocolError('Unexpected new program', response_id)
                if call in call_ids or call in self.catalog.prior_owners[0]:
                    raise ResponseStreamProtocolError('Duplicate program call', response_id)
                parents.add(call)
                if self.output_bindings is not None or self.capture_programs is not None:
                    programs[call] = self.catalog.program_outputs()
            else:
                require_parent(call)
                if call in pending_programs and snapshot[4] == 'completed':
                    raise ResponseStreamProtocolError('Program completed before child result', response_id)
                parents.remove(call)
            call_ids.add(call)

        def shell(item):
            nonlocal direct
            parent, _ = _shell_source(item)
            if parent is None and _field(_field(item, 'environment'), 'type') == 'local':
                direct += 1
                if self.single and direct > 1:
                    raise ResponseStreamProtocolError('Multiple direct calls', response_id)
            if not self.catalog.permits_action('shell_call', parent):
                raise ResponseStreamProtocolError('Shell call conflicts with request', response_id)

        direct = 0
        managed, conditional = {}, {}
        pending = None
        other_calls = None
        for index, item in enumerate(output):
            # History has a single item ID namespace across messages and tools.
            if _field(item, 'type') in ('mcp_list_tools', 'tool_search_call', 'message', 'reasoning'):
                self.catalog.outgoing_mcp.clear()
            identifier = _field(item, 'id')
            if isinstance(identifier, str):
                if identifier in ids:
                    raise ResponseStreamProtocolError('Duplicate output item ID', response_id)
                ids.add(identifier)
            row = self.rows.get(index)
            prefix = _managed_prefix(item)
            if prefix:
                snapshot = _managed_snapshot(item, prefix, response_id)
                self.catalog.check_agent_continuation(response_id, exhausted=False)
                kind, _, _, name, call_id, data = snapshot
                if self.catalog.closed or (prefix.startswith('agentop_') and not self.catalog.agent_enabled):
                    raise ResponseStreamProtocolError('Unexpected managed function identity', response_id)
                if row is not None:
                    if (not row.get('managed') or row.get('start', snapshot) != snapshot
                            or row.get('done', snapshot) != snapshot or ('start' not in row and not self.suffix)
                            or ('done' not in row and not stored)):
                        raise ResponseStreamProtocolError('Managed function differs from terminal', response_id)
                    matched.add(index)
                elif not stored and not self.suffix and not self.legacy_failure:
                    raise ResponseStreamProtocolError('Missing managed function event', response_id)
                # The writer publishes a contiguous pair in one checkpoint.
                if kind == 'function_call':
                    if other_calls is None:
                        other_calls = set(_visible_client_ids(output))
                        for other in output:
                            tag = _field(other, 'type')
                            if tag in ('multi_agent_call', 'shell_call', 'program', 'mcp_call'):
                                key = _field(other, 'id' if tag == 'mcp_call' else 'call_id')
                                if isinstance(key, str):
                                    other_calls.add(key)
                    if (pending or call_id in call_ids or call_id in other_calls
                            or call_id in self.catalog.prior_owners[0]):
                        raise ResponseStreamProtocolError('Duplicate managed function call', response_id)
                    _json_object(data, response_id, 'managed arguments')
                    call_ids.add(call_id)
                    pending = prefix, name, call_id
                else:
                    if pending != (prefix, name, call_id):
                        raise ResponseStreamProtocolError('Unpaired managed function result', response_id)
                    managed[index] = _managed_charge(prefix, data, response_id)
                    pending = None
                continue
            if pending or (row is not None and row.get('managed')):
                raise ResponseStreamProtocolError('Missing managed function result', response_id)
            # An interrupted call is diagnostic, but its visible parent
            # must still be live. Client results arrive on the next request.
            kind = _field(item, 'type')
            if interrupted and kind in _CALL_TYPES:
                # A lookup or terminal-only suffix can lack the entire
                # interval. Its partial payload need not be parseable.
                _check_call_origin(item, response_id)
            if kind in _PROGRAM_TYPES and isinstance(_field(item, 'call_id'), str):
                observed(_field(item, 'call_id'), index)
            if kind in (*_CALL_TYPES, 'apply_patch_call', 'shell_call', 'shell_call_output'):
                caller = _field(item, 'caller')
                if _field(caller, 'type') == 'program':
                    parent = _field(caller, 'caller_id')
                    if not _short_text(parent, 256):
                        raise ResponseStreamProtocolError('Invalid program caller', response_id)
                    require_parent(parent)
                    observed(parent, index)
                    if kind in (*_CALL_TYPES, 'apply_patch_call') or (
                            kind == 'shell_call' and _field(_field(item, 'environment'), 'type') == 'local'):
                        pending_programs.add(parent)
                    if interrupted and kind == 'apply_patch_call':
                        snapshot = _snapshot_item(item, response_id, self.catalog, self.projection)
                        if snapshot[4] != 'completed' or not self.catalog.permits_action(kind, parent):
                            raise ResponseStreamProtocolError('Client action conflicts with request', response_id)
                    if interrupted and kind in _CALL_TYPES:
                        identity, data, _ = _call_item(item, response_id)
                        if not self.permits(identity, parents):
                            raise ResponseStreamProtocolError('Tool call conflicts with the request', response_id)
                        if self.catalog.dispatches is not None and parent in self.catalog.prior_programs:
                            self.catalog.arguments(identity, data, response_id)
                    if interrupted and kind in (*_CALL_TYPES, 'apply_patch_call'):
                        key = _field(item, 'call_id')
                        if key in call_ids or key in self.catalog.prior_owners[0] or interrupted_ids[key] != 1:
                            raise ResponseStreamProtocolError('Duplicate interrupted program child', response_id)
                        call_ids.add(key)
            # A batch opens its searches before publishing results. A
            # later root search, agent, interpreter or hosted shell therefore
            # proves a continuation with budget left. Program children and
            # MCP can still be published by the batch that did the search.
            if self.catalog.agent_discovery and (
                    kind in (*_HOSTED_SEARCH, 'tool_search_call', 'multi_agent_call')
                    or kind == 'code_interpreter_call' and isinstance(identifier, str)
                    and not re.fullmatch(r'ci_p_[0-9a-f]{56}', identifier)
                    or kind == 'shell_call' and self.catalog.shell_env and not self.catalog.shell_env[0]
                    and _field(_field(item, 'caller'), 'type') != 'program'):
                self.catalog.check_agent_continuation(response_id, exhausted=False)
            # Stored progress can already publish a program child or an
            # approval execution. Other hosted work can still be open.
            if running and kind not in (*_MCP_TYPES, *_PROGRAM_TYPES, *_SEARCH_TYPES):
                continue
            if interrupted and kind not in _SEARCH_TYPES:
                if (state == 'incomplete' and kind in _CALL_TYPES
                        and _field(item, 'status') == 'in_progress'):
                    raise ResponseStreamProtocolError('Unfinished tool in incomplete response', response_id)
                if kind == 'code_interpreter_call' and _field(item, 'status') not in (
                        'completed', 'failed', 'incomplete'):
                    raise ResponseStreamProtocolError('Unfinished interpreter in terminal', response_id)
                if kind in _PROGRAM_TYPES:
                    snapshot = _snapshot_item(item, response_id, self.catalog, self.projection)
                    if row and (not row.get('snapshot') or any(
                            row.get(k, snapshot) != snapshot for k in ('start', 'done'))):
                        raise ResponseStreamProtocolError('Program differs from terminal', response_id)
                    program(snapshot)
                if kind in _MCP_TYPES:
                    self._interrupted_mcp(row or {}, item, directories, parents, receipts, response_id)
                if kind == 'shell_call' and _field(item, 'status') == 'completed':
                    _snapshot_item(item, response_id, self.catalog, self.projection)
                    shell(item)
                # A later failure does not change the visibility of a completed tool.
                if _field(item, 'type') in (*_HOSTED_SEARCH, 'code_interpreter_call', 'shell_call_output',
                                             'multi_agent_call', 'multi_agent_call_output'):
                    receipt = _snapshot_item(item, response_id, self.catalog, self.projection)
                    if kind in (*_HOSTED_SEARCH, 'code_interpreter_call') and not self.catalog.permits_hosted(
                            kind, identifier, parents):
                        raise ResponseStreamProtocolError('Hosted call conflicts with request', response_id)
                    row = self.rows.get(index, {})
                    if (row.get('done', receipt) != receipt or (
                            receipt[0] in ('multi_agent_call', 'multi_agent_call_output')
                            and row.get('start', receipt) != receipt)):
                        raise ResponseStreamProtocolError('Hosted result differs from terminal', response_id)
                    if receipt[0] == 'web_search_call' and 'start' in row:
                        identity, (action, _) = receipt[5]
                        opened = receipt[:4] + ('in_progress', (identity, (action, None)))
                        if row['start'] != opened:
                            raise ResponseStreamProtocolError('Web action differs from terminal', response_id)
                continue
            if _field(item, 'type') in _SNAPSHOT_TYPES:
                snapshot = _snapshot_item(item, response_id, self.catalog, self.projection)
                kind, _, _, call_id, _, _ = snapshot
                if kind in _MCP_TYPES:
                    self.catalog.verify_mcp(snapshot, directories, parents, response_id)
                if kind == 'mcp_call':
                    self._mcp_call(snapshot, row, item, receipts, response_id)
                if kind != 'program_output' and call_id in call_ids:
                    raise ResponseStreamProtocolError('Duplicate tool snapshot identity', response_id)
                if row is not None:
                    start = snapshot
                    if kind == 'mcp_list_tools':
                        start = snapshot[:5] + ((snapshot[5][0], (None, ())),)
                    elif kind == 'computer_call' and row.get('start', (None,))[0] == kind:
                        # The opening event can precede the action batch
                        # or pending checks. Never replace a published value.
                        opened = row['start'][5]
                        start = snapshot[:4] + ('in_progress', tuple(
                            value if seen is not None else None for seen, value in zip(opened, snapshot[5])))
                    elif kind == 'local_shell_call':
                        start = snapshot[:4] + ('in_progress', ((), (), None, None, None))
                    elif kind == 'apply_patch_call' and snapshot[2] is None:
                        # Program children are published complete in both events.
                        start = snapshot[:4] + ('in_progress', snapshot[5])
                    elif kind == 'tool_search_call':
                        start = snapshot[:4] + ('in_progress', '{}')
                    elif kind in _EXECUTION_ITEMS:
                        start = _execution_start(snapshot)
                    elif kind in _HOSTED_RUNNING:
                        identity, data = snapshot[5]
                        if kind == 'file_search_call':
                            data = None
                        elif kind == 'web_search_call':
                            data = (data[0], None)
                        elif kind == 'mcp_call' and 'start' in row and row['start'][0] == kind:
                            data = row['start'][5][1]  # Resumed calls can start with complete arguments.
                        start = snapshot[:4] + ('in_progress', (identity, data))
                    open_failure = (state == 'failed' and kind == 'tool_search_call'
                                    and snapshot[4:] == ('incomplete', '{}'))
                    if (not row.get('snapshot') or row.get('start', start) != start
                            or row.get('done', snapshot) != snapshot or ('start' not in row and not self.suffix)
                            or ('done' not in row and not stored and not open_failure)):
                        raise ResponseStreamProtocolError('Tool snapshot differs from terminal', response_id)
                    if kind in _HOSTED_TYPES:
                        _verify_hosted(row, snapshot, item, response_id)
                    elif 'hosted' in row:
                        raise ResponseStreamProtocolError('Hosted event replaces snapshot', response_id)
                    matched.add(index)
                elif not stored and not self.suffix and not (self.legacy_failure and kind in _SEARCH_TYPES):
                    raise ResponseStreamProtocolError('Missing tool snapshot', response_id)
                if kind in _ACTION_TYPES:
                    parent = snapshot[2]
                    if parent is None:
                        direct += 1
                    computer = snapshot[5][0] if kind == 'computer_call' else None
                    if (snapshot[4] != 'completed' or not self.catalog.permits_action(kind, parent, computer)
                            or (self.single and direct > 1)):
                        raise ResponseStreamProtocolError('Client action conflicts with request', response_id)
                elif kind == 'shell_call':
                    shell(item)
                elif kind in (*_HOSTED_SEARCH, 'code_interpreter_call'):
                    if not self.catalog.permits_hosted(kind, identifier, parents):
                        raise ResponseStreamProtocolError('Hosted call conflicts with request', response_id)
                elif kind in _PROGRAM_TYPES:
                    program(snapshot)
                elif kind in _SEARCH_TYPES:
                    self.catalog.search(snapshot, response_id, native=_progress_has(resource, 'created_at'),
                                        allow_start=state in ('in_progress', 'cancelled')
                                        and not (row and 'done' in row))
                if call_id is not None:
                    call_ids.add(call_id)
                continue
            if _field(item, 'type') not in _CALL_TYPES:
                continue
            if row is not None and row.get('snapshot'):
                raise ResponseStreamProtocolError('Snapshot replaced by tool call', response_id)
            identity, data, status = _call_item(item, response_id)
            _, _, call_id, _, _, _, owner, parent = identity
            if not self.permits(identity, parents):
                raise ResponseStreamProtocolError('Tool call conflicts with the request', response_id)
            # Count the full terminal, including items before a saved cursor.
            if owner == 'direct':
                direct += 1
                if self.single and direct > 1:
                    raise ResponseStreamProtocolError('Multiple direct tool calls forbidden', response_id)
            if call_id in call_ids or status not in (None, 'completed'):
                raise ResponseStreamProtocolError('Duplicate or unfinished tool call', response_id)
            pending_check = self.catalog.arguments(identity, data, response_id)
            if pending_check is not None:
                conditional[index] = pending_check
            if self.output_bindings is not None:
                # Capture in item order. Later search results may replace this slot.
                kind, _, _, name, space, asynchronous, _, _ = identity
                if parent is not None:
                    binding = _program_declaration(programs, identity, response_id)
                    schema = binding.output if binding is not None else None
                elif (name, space) not in self.catalog.result_slots:
                    raise ResponseStreamProtocolError('Missing original tool declaration', response_id)
                else:
                    schema = self.catalog.schemas[name, space].output if kind == 'function_call' else None
                self.output_bindings[call_id] = (identity, schema)
            call_ids.add(call_id)
            if row is None and (stored or self.suffix or (self.plain and not self.catalog.closed)):
                continue
            self._interval(row, identity, data, response_id, allow_open=stored)
            if 'done' in row and row['done'][2] not in (None, 'completed'):
                raise ResponseStreamProtocolError('Tool call differs from terminal', response_id)
            matched.add(index)
        # An opaque history can explain a receipt, but it cannot make the
        # same approval ID pending again, in either output order.
        if receipts and any(_field(t, 'type') == 'mcp_approval_request' and _field(t, 'id') in receipts
                            for t in output):
            raise ResponseStreamProtocolError('MCP proposal already has a receipt', response_id)
        if running:
            return  # No terminal pairs, dispatch or final usage to assert yet.
        _check_shell_pairs(output, self.catalog, declared, response_id, interrupted, self.rows)
        if self.capture_programs is not None:
            self.capture_programs.update((key, programs[key]) for key in declared)
        if self.output_bindings is not None:
            for key, (identity, _) in list(self.output_bindings.items()):
                if identity[7] is not None and identity[7] not in parents:
                    del self.output_bindings[key]
        # The native server commits each completed search and its result
        # together, even when a later part of the response fails.
        if self.catalog.pending:
            raise ResponseStreamProtocolError('Missing server search output', response_id)
        if pending:
            raise ResponseStreamProtocolError('Missing managed function result', response_id)
        self._managed_interval(managed, response_id, stored)
        if self.catalog.agent_enabled:
            _check_agent_receipts(output, response_id, managed, interrupted)
        if not interrupted and not self.prewarm and self.catalog.approvals.decisions.keys() - receipts:
            raise ResponseStreamProtocolError('Missing MCP approval receipt', response_id)
        exhausted = _check_native_budget(output, self.catalog.max_calls, response_id, managed,
                                         self.catalog.mcp_requires_program, conditional, self.intervals,
                                         interrupted=interrupted)
        self.catalog.check_agent_continuation(response_id, exhausted)
        if interrupted:
            return
        if matched != self.rows.keys():
            raise ResponseStreamProtocolError('Tool missing from terminal', response_id)
        if self.required and not self.prewarm and not direct and not _refused(output):
            raise ResponseStreamProtocolError('Required direct tool call missing', response_id)
        if (self.required_any and not self.prewarm and not _refused(output)
                and not any(_field(item, 'type') in _DISPATCH_TYPES
                            and _field(item, 'type') != 'mcp_list_tools' for item in output)):
            raise ResponseStreamProtocolError('Required tool call missing', response_id)


def _schema_ref(root, ref):
    if (not isinstance(ref, str) or not ref.startswith('#')
            or re.search(r'%(?![0-9a-fA-F]{2})', ref)):
        raise ValueError
    pointer = urllib.parse.unquote(ref[1:], errors='strict')
    if not pointer:
        return root
    if not pointer.startswith('/') or re.search(r'~(?![01])', pointer):
        raise ValueError
    node = root
    for token in pointer[1:].split('/'):
        key = token.replace('~1', '/').replace('~0', '~')
        if isinstance(node, Mapping):
            node = node[key]
        elif isinstance(node, (list, tuple)) and re.fullmatch('0|[1-9][0-9]{0,19}', key):
            node = node[int(key)]
        else:
            raise ValueError
    return node


def _answer_format(request, rid, prompt_version=None):
    """Check root references and freeze all constraints before the first event."""
    request = _with_prompt_text(request, prompt_version)
    fmt = _field(request.get('text'), 'format')
    kind = _field(fmt, 'type')
    if fmt is None or kind == 'text':
        return None
    if kind == 'json_object':
        return kind, None
    if kind != 'json_schema':
        raise ResponseStreamProtocolError('Invalid response text format', rid)
    root = node = _field(fmt, 'schema')
    seen = set()
    while True:
        if not isinstance(node, Mapping) or id(node) in seen:
            raise ResponseStreamProtocolError('Invalid response schema root', rid)
        keys = node.get('required', [])
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise ResponseStreamProtocolError('Invalid required properties', rid)
        if node.get('additionalProperties') is False:
            props = node.get('properties', {})
            if not isinstance(props, Mapping):
                raise ResponseStreamProtocolError('Invalid response schema properties', rid)
        if '$ref' not in node:
            return kind, deepcopy(dict(root))
        seen.add(id(node))
        try:
            if len(seen) > 64:
                raise ValueError
            node = _schema_ref(root, node['$ref'])
        except (KeyError, IndexError, ValueError):
            raise ResponseStreamProtocolError('Invalid local response schema reference', rid) from None


def _json_object(text, rid, label='structured response', *, exact=True):
    """Inspect a JSON object without rounding or rewriting the SDK payload."""
    return _receipt_json(text, rid, label, dict, exact)


def _receipt_json(text, rid, label, root_type, exact=True, *, string_bytes=16 << 20, wire=False, widths=None):
    def pairs(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError
        return result

    def integer(token):
        # Keep the wire bound even when Python's integer limit is disabled.
        if len(token) > 16384:
            raise ValueError
        return int(token)

    def number(token):
        if len(token) > 16384:
            raise ValueError
        if exact:
            exponent = token.lower().partition('e')[2]
            if exponent and abs(float(exponent)) > 1000000:
                raise ValueError
            result = Decimal(token)
            if widths is not None:
                widths[id(result)] = len(token)
            return result

    def invalid(_):
        raise ValueError

    remaining = 65536

    def visit(value, depth):
        nonlocal remaining, string_bytes
        remaining -= 1 + (len(value) if isinstance(value, dict) else 0)
        if remaining < 0:
            raise ValueError
        if isinstance(value, str):
            string_bytes -= len(value.encode())
        if isinstance(value, (list, dict)):
            if depth >= 64:
                raise ValueError
            if isinstance(value, dict):
                for key in value:
                    string_bytes -= len(key.encode())
                value = value.values()
            for child in value:
                visit(child, depth + 1)

    try:
        if not isinstance(text, str):
            raise ValueError
        data = json.loads(text, object_pairs_hook=pairs, parse_constant=invalid,
                          parse_int=integer if wire else number, parse_float=number)
        if not isinstance(data, root_type):
            raise ValueError
        visit(data, 0)
        if string_bytes < 0:
            raise ValueError
        return data
    except (ValueError, InvalidOperation, RecursionError):
        raise ResponseStreamProtocolError('Invalid ' + label + ' JSON', rid) from None


def _multiple_of(value, divisor):
    """Compare decimal coefficients without expanding a large exponent."""
    if divisor <= 0:
        return False
    if not value:
        return True

    def parts(number):
        _, digits, power = number.as_tuple()
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
        return int(Decimal((0, digits[:end], 0))), power + len(digits) - end

    left, power = parts(value)
    right, base = parts(divisor)
    return power >= base and left * pow(10, power - base, right) % right == 0


# BEGIN shared receipt strings (also shipped as standalone Responses reader)
# Match src/server/schema_string.cpp locally. No DNS, locale or network I/O.
_LEAP_DATES = frozenset("""
1972-06-30 1972-12-31 1973-12-31 1974-12-31 1975-12-31 1976-12-31 1977-12-31
1978-12-31 1979-12-31 1981-06-30 1982-06-30 1983-06-30 1985-06-30 1987-12-31
1989-12-31 1990-12-31 1992-06-30 1993-06-30 1994-06-30 1995-12-31 1997-06-30
1998-12-31 2005-12-31 2008-12-31 2012-06-30 2015-06-30 2016-12-31
""".split())


def _schema_clock(value, day=None):
    match = re.fullmatch(r"([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?"
                         r"(?:[Zz]|([+-])([0-9]{2}):([0-9]{2}))", value)
    if not match:
        return False
    h, m, s, sign, oh, om = match.groups("0")
    if int(h) > 23 or int(m) > 59 or int(oh) > 23 or int(om) > 59:
        return False
    if s != "60":
        return int(s) < 60
    offset = (int(oh) * 60 + int(om)) * (-1 if sign == "-" else 1)
    shift, minute = divmod(int(h) * 60 + int(m) - offset, 1440)
    return minute == 1439 and (day is None or (1972 <= day.year <= 2017 and
                               (day + timedelta(days=shift)).isoformat() in _LEAP_DATES))


_DURATION_UNIT = re.compile(r"[0-9]+([A-Z])")


def _duration_part(text, order):
    pos, last = 0, None
    while pos < len(text):
        match = _DURATION_UNIT.match(text, pos)
        if not match:
            return False
        unit = order.find(match[1])
        if unit < 0 or (last is not None and unit != last + 1):
            return False
        pos, last = match.end(), unit
    return True


def _schema_ip(value, version):
    if not 0 < len(value) <= 45 or "%" in value or "\0" in value or not value.isascii():
        return False
    try:
        socket.inet_pton(socket.AF_INET if version == 4 else socket.AF_INET6, value)
        return True
    except OSError:
        return False


# Unicode 15.1.0, Scripts, DerivedJoiningType, DerivedCoreProperties and
# HangulSyllableType. Only needed for ASCII punycode labels (RFC 5892).
# UNICODE LICENSE V3
#
# COPYRIGHT AND PERMISSION NOTICE
#
# Copyright © 1991-2023 Unicode, Inc.
#
# NOTICE TO USER: Carefully read the following legal agreement. BY
# DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
# SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
# TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
# DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.
#
# Permission is hereby granted, free of charge, to any person obtaining a
# copy of data files and any associated documentation (the "Data Files") or
# software and any associated documentation (the "Software") to deal in the
# Data Files or Software without restriction, including without limitation
# the rights to use, copy, modify, merge, publish, distribute, and/or sell
# copies of the Data Files or Software, and to permit persons to whom the
# Data Files or Software are furnished to do so, provided that either (a)
# this copyright and permission notice appear with all copies of the Data
# Files or Software, or (b) this copyright and permission notice appear in
# associated Documentation.
#
# THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
# KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
# THIRD PARTY RIGHTS.
#
# IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
# BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
# OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
# WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
# ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
# FILES OR SOFTWARE.
#
# Except as contained in this notice, the name of a copyright holder shall
# not be used in advertising or otherwise to promote the sale, use or other
# dealings in these Data Files or Software without prior written
# authorization of the copyright holder.
_JOIN_LEFT = re.compile(
    r"[\u0620\u0626\u0628\u062a-\u062e\u0633-\u063f\u0641-\u0647\u0649-\u064a\u066e-\u066f"
    r"\u0678-\u0687\u069a-\u06bf\u06c1-\u06c2\u06cc\u06ce\u06d0-\u06d1\u06fa-\u06fc\u06ff"
    r"\u0712-\u0714\u071a-\u071d\u071f-\u0727\u0729\u072b\u072d-\u072e\u074e-\u0758"
    r"\u075c-\u076a\u076d-\u0770\u0772\u0775-\u0777\u077a-\u077f\u07ca-\u07ea\u0841-\u0845"
    r"\u0848\u084a-\u0853\u0855\u0860\u0862-\u0865\u0868\u0886\u0889-\u088d\u08a0-\u08a9"
    r"\u08af-\u08b0\u08b3-\u08b8\u08ba-\u08c8\u1807\u1820-\u1878\u1887-\u18a8\u18aa"
    r"\ua840-\ua872\U00010ac0-\U00010ac4\U00010acd\U00010ad3-\U00010adc"
    r"\U00010ade-\U00010ae0\U00010aeb-\U00010aee\U00010b80\U00010b82\U00010b86-\U00010b88"
    r"\U00010b8a-\U00010b8b\U00010b8d\U00010b90\U00010bad-\U00010bae\U00010d00-\U00010d21"
    r"\U00010d23\U00010f30-\U00010f32\U00010f34-\U00010f44\U00010f51-\U00010f53"
    r"\U00010f70-\U00010f73\U00010f76-\U00010f81\U00010fb0\U00010fb2-\U00010fb3\U00010fb8"
    r"\U00010fbb-\U00010fbc\U00010fbe-\U00010fbf\U00010fc1\U00010fc4\U00010fca-\U00010fcb"
    r"\U0001e900-\U0001e943]")
_JOIN_RIGHT = re.compile(
    r"[\u0620\u0622-\u063f\u0641-\u064a\u066e-\u066f\u0671-\u0673\u0675-\u06d3\u06d5"
    r"\u06ee-\u06ef\u06fa-\u06fc\u06ff\u0710\u0712-\u072f\u074d-\u077f\u07ca-\u07ea"
    r"\u0840-\u0858\u0860\u0862-\u0865\u0867-\u086a\u0870-\u0882\u0886\u0889-\u088e"
    r"\u08a0-\u08ac\u08ae-\u08c8\u1807\u1820-\u1878\u1887-\u18a8\u18aa\ua840-\ua871"
    r"\U00010ac0-\U00010ac5\U00010ac7\U00010ac9-\U00010aca\U00010ace-\U00010ad6"
    r"\U00010ad8-\U00010ae1\U00010ae4\U00010aeb-\U00010aef\U00010b80-\U00010b91"
    r"\U00010ba9-\U00010bae\U00010d01-\U00010d23\U00010f30-\U00010f44\U00010f51-\U00010f54"
    r"\U00010f70-\U00010f81\U00010fb0\U00010fb2-\U00010fb6\U00010fb8-\U00010fbf"
    r"\U00010fc1-\U00010fc4\U00010fc9-\U00010fca\U0001e900-\U0001e943]")
_GREEK = re.compile(
    r"[\u0370-\u0373\u0375-\u0377\u037a-\u037d\u037f\u0384\u0386\u0388-\u038a\u038c\u038e-\u03a1"
    r"\u03a3-\u03e1\u03f0-\u03ff\u1d26-\u1d2a\u1d5d-\u1d61\u1d66-\u1d6a\u1dbf\u1f00-\u1f15"
    r"\u1f18-\u1f1d\u1f20-\u1f45\u1f48-\u1f4d\u1f50-\u1f57\u1f59\u1f5b\u1f5d\u1f5f-\u1f7d"
    r"\u1f80-\u1fb4\u1fb6-\u1fc4\u1fc6-\u1fd3\u1fd6-\u1fdb\u1fdd-\u1fef\u1ff2-\u1ff4"
    r"\u1ff6-\u1ffe\u2126\uab65\U00010140-\U0001018e\U000101a0\U0001d200-\U0001d245]")
_HEBREW = re.compile(
    r"[\u0591-\u05c7\u05d0-\u05ea\u05ef-\u05f4\ufb1d-\ufb36\ufb38-\ufb3c\ufb3e\ufb40-\ufb41"
    r"\ufb43-\ufb44\ufb46-\ufb4f]")
_KANA_HAN = re.compile(
    r"[\u2e80-\u2e99\u2e9b-\u2ef3\u2f00-\u2fd5\u3005\u3007\u3021-\u3029\u3038-\u303b"
    r"\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fd-\u30ff\u31f0-\u31ff\u32d0-\u32fe"
    r"\u3300-\u3357\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufa6d\ufa70-\ufad9\uff66-\uff6f"
    r"\uff71-\uff9d\U00016fe2-\U00016fe3\U00016ff0-\U00016ff1\U0001aff0-\U0001aff3"
    r"\U0001aff5-\U0001affb\U0001affd-\U0001affe\U0001b000-\U0001b122\U0001b132"
    r"\U0001b150-\U0001b152\U0001b155\U0001b164-\U0001b167\U0001f200\U00020000-\U0002a6df"
    r"\U0002a700-\U0002b739\U0002b740-\U0002b81d\U0002b820-\U0002cea1\U0002ceb0-\U0002ebe0"
    r"\U0002ebf0-\U0002ee5d\U0002f800-\U0002fa1d\U00030000-\U0003134a\U00031350-\U000323af]")
_DISALLOWED = re.compile(
    r"[\u00ad\u034f\u061c\u0640\u07fa\u1100-\u11ff\u17b4-\u17b5\u180b-\u180f\u200b-\u200f"
    r"\u202a-\u202e\u2060-\u206f\u20d0-\u20ff\u302e-\u302f\u3031-\u3035\u303b\u3164"
    r"\ua960-\ua97c\ud7b0-\ud7c6\ud7cb-\ud7fb\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    r"\U0001bca0-\U0001bca3\U0001d100-\U0001d24f\U000e0000-\U000e0fff]")


def _join_context(word, i):
    # RFC 5892 Appendix A. Transparent joining marks can surround ZWNJ.
    if i and unicodedata.combining(word[i - 1]) == 9:
        return True
    if word[i] != "\u200c":
        return False

    def neighbour(step):
        j = i + step
        while 0 <= j < len(word):
            c = word[j]
            if unicodedata.category(c) not in ("Mn", "Me", "Cf") or c in "\u200c\u200d":
                return c
            j += step
        return ""

    return bool(_JOIN_LEFT.fullmatch(neighbour(-1)) and _JOIN_RIGHT.fullmatch(neighbour(1)))


def _schema_alabel(label):
    # Punycode, not the stdlib IDNA 2003 codec (which maps e.g. sharp S to ss).
    try:
        word = label[4:].encode("ascii").decode("punycode")
    except (UnicodeError, OverflowError, IndexError):
        return False
    if (not word or word.isascii() or word.encode("punycode").decode("ascii") != label[4:]
            or word[2:4] == "--" or word.startswith("-") or word.endswith("-")
            or unicodedata.category(word[0]).startswith("M")
            or not unicodedata.is_normalized("NFC", word)):
        return False
    if re.search("[٠-٩]", word) and re.search("[۰-۹]", word):
        return False
    # Unicode 15.1 CJK Extension I is absent from Python 3.12's UCD.
    # All 622 scalars are NFC-stable Lo with Bidi_Class=L.
    def extension_i(char):
        return 0x2EBF0 <= ord(char) <= 0x2EE5D

    for i, c in enumerate(word):
        if c in "-ßς۽۾་〇" or extension_i(c):
            continue
        if c in "\u200c\u200d":
            ok = _join_context(word, i)
        elif c == "·":
            ok = word[max(0, i-1):i+2] == "l·l"
        elif c == "͵":
            ok = _GREEK.fullmatch(word[i+1:i+2])
        elif c in "׳״":
            ok = i and _HEBREW.fullmatch(word[i-1])
        elif c == "・":
            ok = _KANA_HAN.search(word)
        else:
            normal = unicodedata.normalize("NFKC", c)
            ok = (unicodedata.category(c) in ("Ll", "Lu", "Lo", "Nd", "Lm", "Mn", "Mc")
                  and unicodedata.normalize("NFKC", normal.casefold()) == c
                  and not _DISALLOWED.search(c))
        if not ok:
            return False
    # RFC 5893, section 2, for labels containing right-to-left characters.
    bidi = ["L" if extension_i(c) else unicodedata.bidirectional(c) for c in word]
    if not {"R", "AL", "AN"}.intersection(bidi):
        return True
    return (bidi[0] in ("R", "AL") and not {"EN", "AN"}.issubset(bidi)
            and set(bidi) <= {"R", "AL", "AN", "EN", "ES", "CS", "ET", "ON", "BN", "NSM"}
            and next(b for b in reversed(bidi) if b != "NSM") in ("R", "AL", "EN", "AN"))


def _schema_host(value):
    if not 0 < len(value) <= 253 or not value.isascii():
        return False
    for label in value.lower().split("."):
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label):
            return False
        if label.startswith("xn--") and not _schema_alabel(label):
            return False
    return True


def _schema_email(value):
    if not 0 < len(value) <= 254 or not value.isascii():
        return False
    if value.startswith('"'):
        prefix = re.match(r'"(?:[ !#-\[\]-~]|\\[ -~])*"@', value)
        if not prefix:
            return False
        at = prefix.end() - 1
    else:
        at = value.find("@")
        if not all(re.fullmatch(r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+", part)
                   for part in value[:at].split(".")):
            return False
    if not 0 < at <= 64:
        return False
    domain = value[at+1:]
    if not (domain.startswith("[") and domain.endswith("]")):
        return _schema_host(domain)
    literal = domain[1:-1]
    if literal[:5].lower() == "ipv6:":
        return _schema_ip(literal[5:], 6)
    return _schema_ip(literal, 4) or bool(re.fullmatch(r"[0-9A-Za-z-]*[0-9A-Za-z]:[!-Z^-~]+", literal))


def _schema_format_valid(fmt, value):
    if fmt in ("date", "date-time"):
        prefix = value[:10]
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", prefix):
            return False
        try:
            year, month, day = map(int, prefix.split("-"))
            parsed = date(year or 400, month, day)  # Gregorian year 0000 is a leap year.
        except ValueError:
            return False
        if fmt == "date":
            return len(value) == 10
        return len(value) >= 20 and value[10] in "Tt" and _schema_clock(value[11:], parsed)
    if fmt == "time":
        return _schema_clock(value)
    if fmt == "duration":
        if len(value) < 3 or value[0] != "P":
            return False
        if value.endswith("W"):
            return bool(re.fullmatch(r"P[0-9]+W", value))
        days, sep, clock = value[1:].partition("T")
        return _duration_part(days, "YMD") and (not sep or bool(clock) and _duration_part(clock, "HMS"))
    if fmt == "uuid":
        return bool(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value))
    if fmt in ("ipv4", "ipv6"):
        return _schema_ip(value, 4 if fmt == "ipv4" else 6)
    if fmt == "hostname":
        return _schema_host(value)
    return fmt == "email" and _schema_email(value)


def _literal_matches(value, pattern):
    # Only compare anchored literals. Never compile an untrusted schema regex.
    if not (pattern.startswith("^") and pattern.endswith("$") and
            re.fullmatch(r"(?:[^\\.*+?()[\]{}|^$]|\\[\\.*+?()[\]{}|^$/-])*", pattern[1:-1])):
        return True
    return value == re.sub(r"\\(.)", r"\1", pattern[1:-1])
# END shared receipt strings


def _check_schema_value(data, root, rid, reason):
    """Validate against the request. General regex stays in the worker."""
    remaining = 8 << 20

    def charge(cost):
        nonlocal remaining
        remaining -= cost
        if remaining < 0:
            raise ValueError

    def equal(value, expected):
        charge(1)
        if isinstance(value, Decimal):
            return type(expected) in (int, float, Decimal) and value == Decimal(str(expected))
        if isinstance(value, list):
            return (isinstance(expected, (list, tuple)) and len(value) == len(expected)
                    and all(equal(a, b) for a, b in zip(value, expected)))
        if isinstance(value, dict):
            return (isinstance(expected, Mapping) and value.keys() == expected.keys()
                    and all(equal(v, expected[k]) for k, v in value.items()))
        if isinstance(value, str):
            charge(len(value))
        return type(value) is type(expected) and value == expected

    def matches(value, node, hops=0):
        charge(1)
        if isinstance(node, bool):
            return node
        if not isinstance(node, Mapping) or hops >= 64:
            raise ValueError
        if '$ref' in node and not matches(value, _schema_ref(root, node['$ref']), hops + 1):
            return False
        if 'anyOf' in node and not any(matches(value, n, hops + 1) for n in node['anyOf']):
            return False
        if 'const' in node and not equal(value, node['const']):
            return False
        if 'enum' in node and not any(equal(value, v) for v in node['enum']):
            return False
        if 'type' in node:
            types = node['type']
            if isinstance(types, str):
                types = (types,)
            kind = {Decimal: 'number', str: 'string', dict: 'object', list: 'array',
                    bool: 'boolean', type(None): 'null'}[type(value)]
            if kind not in types and not (kind == 'number' and 'integer' in types
                                          and value == value.to_integral_value()):
                return False
        if isinstance(value, dict):
            if any(k not in value for k in node.get('required', ())):
                return False
            props = node.get('properties', {})
            default = node.get('additionalProperties', True)
            return all(matches(v, props.get(k, default)) for k, v in value.items())
        if isinstance(value, list):
            return (node.get('minItems', 0) <= len(value) <= node.get('maxItems', len(value))
                    and all(matches(v, node.get('items', True)) for v in value))
        if isinstance(value, str):
            pattern = node.get('pattern', '')
            charge(len(value) + len(pattern))
            return (node.get('minLength', 0) <= len(value) <= node.get('maxLength', len(value))
                    and ('format' not in node or _schema_format_valid(node['format'], value))
                    and _literal_matches(value, pattern))
        if isinstance(value, Decimal):
            return (('minimum' not in node or value >= Decimal(str(node['minimum'])))
                    and ('maximum' not in node or value <= Decimal(str(node['maximum'])))
                    and ('exclusiveMinimum' not in node or value > Decimal(str(node['exclusiveMinimum'])))
                    and ('exclusiveMaximum' not in node or value < Decimal(str(node['exclusiveMaximum'])))
                    and ('multipleOf' not in node or _multiple_of(value, Decimal(str(node['multipleOf'])))))
        return True

    try:
        if matches(data, root):
            return
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, InvalidOperation, RecursionError):
        pass
    raise ResponseStreamProtocolError(reason, rid)


def _ended_programs(output):
    return {_field(t, 'call_id') for t in output if _field(t, 'type') == 'program_output'
            and isinstance(_field(t, 'call_id'), str)}


def _awaits_client(item, ended=()):
    """Only an outstanding client action can replace a structured answer."""
    caller = _field(item, 'caller')
    if ended and _field(caller, 'type') == 'program' and _field(caller, 'caller_id') in ended:
        return False
    kind = _field(item, 'type')
    status = _field(item, 'status')
    if kind == 'mcp_approval_request':
        return status is None
    if kind in _CALL_TYPES:
        return not _managed_prefix(item) and status in (None, 'completed')
    if status != 'completed':
        return False
    return (kind in _ACTION_TYPES
            or (kind == 'tool_search_call' and _field(item, 'execution') == 'client')
            or (kind == 'shell_call' and _field(_field(item, 'environment'), 'type') == 'local'))


def _check_text_states(resource, rid):
    """A child can be truncated even when the parent finishes normally."""
    outer, output = _field(resource, 'status'), _field(resource, 'output')
    if not isinstance(output, list):
        return
    native = _progress_has(resource, 'created_at')
    for item in output:
        kind = _field(item, 'type')
        if kind not in ('message', 'reasoning'):
            continue
        owner = _agent_owner(item, rid)
        if outer not in ('completed', 'incomplete'):
            continue
        if not native and not _progress_has(item, 'status'):
            continue
        status = _field(item, 'status')
        child = kind == 'message' and owner not in (None, 'root')
        if status != 'completed' and not (status == 'incomplete' and (child or outer == 'incomplete')):
            raise ResponseStreamProtocolError('Invalid terminal text item status', rid)


def _check_projection(resource, rid):
    """Check all speakers' visible text even on an incomplete terminal."""
    projected = _wire_text(resource)
    if projected is None:
        return
    output = _field(resource, 'output')
    if not isinstance(projected, str) or not isinstance(output, list):
        raise ResponseStreamProtocolError('Invalid output_text projection', rid)
    offset = 0
    for item in output:
        if _field(item, 'type') != 'message':
            continue
        parts = _field(item, 'content')
        if not isinstance(parts, list):
            raise ResponseStreamProtocolError('Invalid output_text projection', rid)
        for part in parts:
            if _field(part, 'type') != 'output_text':
                continue
            text = _field(part, 'text')
            if not isinstance(text, str) or not projected.startswith(text, offset):
                raise ResponseStreamProtocolError('Invalid output_text projection', rid)
            offset += len(text)
    if offset != len(projected):
        raise ResponseStreamProtocolError('Invalid output_text projection', rid)


def _dispatch_answer(item, rid, structured):
    """Only ordinary unphased text can introduce a tool without ending the turn."""
    declined = any(map(_refusal_marker, _field(item, 'content')))
    if declined and not _refused([item]):
        raise ResponseStreamProtocolError('Invalid refusal with client action', rid)
    return structured or declined or _field(item, 'phase') is not None


def _verify_answer(resource, rid, fmt, calls):
    if _field(resource, 'status') != 'completed':
        return
    # An echoed format can reveal a conflict, never validate an answer.
    structured = fmt is not None or _field(_field(_field(resource, 'text'), 'format'), 'type') in (
        'json_schema', 'json_object')
    output = _field(resource, 'output')
    if not isinstance(output, list):
        if not structured:
            return
        raise ResponseStreamProtocolError('Missing structured response output', rid)
    ended = _ended_programs(output)
    pending = any(_awaits_client(item, ended) for item in output)
    if fmt is None and not pending:
        return
    # Only the parent answers the request. Never parse the SDK aggregate.
    check = _Messages(False)
    parent = None
    blocked = False
    commentary_refused = False
    label = 'structured' if structured else 'final'
    for item in output:
        if _awaits_client(item, ended):
            # Only an all-async dispatch can precede an independent answer.
            if (parent is not None or _field(item, 'type') not in _CALL_TYPES
                    or _call_async(item, rid) is not True):
                blocked = True
            continue
        if _field(item, 'type') != 'message':
            continue
        content = check._content(item, rid)
        if check._speaker(item, rid) in (None, 'root'):
            phase = _field(item, 'phase')
            if pending and not _dispatch_answer(item, rid, structured):
                continue
            if phase == 'commentary':
                if parent is not None:
                    raise ResponseStreamProtocolError(f'Commentary after {label} answer', rid)
                if any(kind == 'refusal' for kind, _, _ in content):
                    commentary_refused = True
                continue
            if parent is not None or _field(item, 'status') not in (None, 'completed'):
                raise ResponseStreamProtocolError(f'Missing or ambiguous {label} response', rid)
            parent, parts = item, content
    if parent is not None and blocked:
        raise ResponseStreamProtocolError(f'{label.title()} answer conflicts with client action', rid)
    if fmt is None:
        return
    _, schema = fmt
    if parent is None:
        if (calls is not None and calls.prewarm) or pending:
            return
        raise ResponseStreamProtocolError('Missing or ambiguous structured response', rid)
    if _refused([parent]):
        return
    if any(tag != 'output_text' for tag, _, _ in parts):
        raise ResponseStreamProtocolError('Structured answer mixed with refusal', rid)
    text = ''.join(value for _, value, _ in parts)
    if not _short_text(text, 1024 * 1024):
        raise ResponseStreamProtocolError('Invalid structured response text', rid)
    value = _json_object(text, rid, exact=schema is not None)
    if schema is not None:
        _check_schema_value(value, schema, rid, 'Structured response fields differ from request')
    # Keep the checked terminal for recovery. Later JSON cannot undo a refusal.
    return None if commentary_refused else text


# Public ResponseErrorCode values from ResponsesFailureCode. Native reasons
# can travel in error.type. In-band error events have their own code space.
_FAILURE_CODES = frozenset((
    'server_error', 'rate_limit_exceeded', 'invalid_prompt', 'data_residency_mismatch',
    'bio_policy', 'misalignment_policy_violation', 'vector_store_timeout', 'invalid_image',
    'invalid_image_format', 'invalid_base64_image', 'invalid_image_url', 'image_too_large',
    'image_too_small', 'image_parse_error', 'image_content_policy_violation', 'invalid_image_mode',
    'image_file_too_large', 'unsupported_image_media_type', 'empty_image_file',
    'failed_to_download_image', 'image_file_not_found',
))


def _check_terminal_details(resource, status, rid):
    error = _field(resource, 'error')
    details = _field(resource, 'incomplete_details')
    if ((status != 'completed' and _field(resource, 'completed_at') is not None)
            or (status != 'failed' and error is not None)
            or (status != 'incomplete' and details is not None)):
        raise ResponseStreamProtocolError('Conflicting response terminal details', rid)
    # A projected event may carry only the ID and status. Fields synthesized
    # by an SDK do not establish that a diagnostic was on the wire.
    if not any(_progress_has(resource, k) for k in ('error', 'incomplete_details', 'completed_at')):
        # Some SDKs keep the native store flag only in model_extra on GET.
        extra = getattr(resource, 'model_extra', None)
        stored_field = _progress_has(resource, 'store') or (isinstance(extra, Mapping) and 'store' in extra)
        if not stored_field or not _progress_has(resource, 'created_at'):
            return
    if status == 'failed':
        code, cause = _field(error, 'code'), _field(error, 'type')
        if (not isinstance(code, str) or code not in _FAILURE_CODES
                or (cause is not None and (not isinstance(cause, str) or not cause))
                or ((_field(resource, 'object') == 'response' or _progress_has(error, 'message'))
                    and not isinstance(_field(error, 'message'), str))):
            raise ResponseStreamProtocolError('Invalid response failure details', rid)
    elif status == 'incomplete':
        fields = _supplied_fields(details, rid, 'incomplete response details')
        # Assistant prompt exhaustion has an empty object and no output reason.
        if fields.get('reason') not in (None, 'max_output_tokens', 'content_filter'):
            raise ResponseStreamProtocolError('Invalid incomplete response reason', rid)


def _check_response_origin(identifier, context, known, *, resource=None, origins=(), identity=None,
                           snapshot=None):
    """Do not let an earlier response establish a new recovery target."""
    if not isinstance(identifier, str) or not identifier:
        return  # The caller checks missing and malformed IDs separately.
    if (identifier == context.get('previous_response_id')
            or identifier == _field(resource, 'previous_response_id')
            or identity and 'previous_response_id' in identity
            and identity['previous_response_id'] == _tool_digest(identifier, known)):
        raise ResponseStreamProtocolError('Response reuses its previous response ID', known)
    if identifier in origins:
        raise ResponseStreamProtocolError('Reused original program response ID', known)
    # A distinct ID may still belong to a different parent. Check the
    # normalized request against a saved position or the incoming frame.
    for key in ('previous_response_id', 'conversation'):
        if key not in context:
            continue
        if identity and key in identity and identity[key] != _tool_digest(context[key], known):
            raise ResponseStreamProtocolError('Response context differs from request', known)
        if snapshot is not None:
            _check_context_field(resource, known, key, context[key], snapshot)


def _verify_terminal(resource, response_id, policy, saw_output=False, speech=None, calls=None,
                     messages=None, *, stored, context, answer_format, probabilities,
                     structured_text=False):
    if not isinstance(response_id, str) or not response_id or _field(resource, 'id') != response_id:
        raise ResponseStreamProtocolError('Invalid terminal response identity', response_id)
    _check_response_origin(response_id, context, response_id, resource=resource)
    _check_context(resource, response_id, context, history=calls.catalog.prior_owners if calls else None)
    if calls is not None:
        calls.catalog.check_result_sources(resource, response_id, calls.projection)
        calls.restrict_prompt(resource, context['tool_policy'], response_id)
    # Preserve projected stream notifications with no object tag or dispatchable tools.
    output = _field(resource, 'output')
    dispatch = isinstance(output, list) and any(_field(t, 'type') in _DISPATCH_TYPES or _managed_prefix(t) for t in output)
    if calls is not None and calls.plain and not calls.rows and not dispatch:
        calls = None
    if _field(resource, 'object') != 'response':
        if stored or calls is not None or _has_field(resource, 'object') or dispatch:
            raise ResponseStreamProtocolError('Invalid terminal response object', response_id)
    status = _field(resource, 'status')
    if not isinstance(status, str) or status not in _STORED_TERMINALS:
        raise ResponseStreamProtocolError('Response has no terminal status', response_id)
    _check_terminal_details(resource, status, response_id)
    _check_usage(resource, response_id)
    _review(resource, policy, response_id, saw_output)
    _check_projection(resource, response_id)
    if messages is not None:
        messages.verify_phases(output, response_id, complete=not stored and status == 'completed')
        messages.verify(resource, response_id, stored=stored)
        _check_container_owners(resource, response_id, calls.catalog.shells.calls if calls else {})
    if calls is not None:
        calls.verify(resource, response_id, stored=stored)
        calls.catalog.approvals.check_local(response_id)
        _check_file_citations(resource, response_id)
        _check_web_citations(resource, response_id, calls.catalog)
    _check_text_states(resource, response_id)
    if probabilities is not None:
        probabilities.verify(resource, response_id)
    answer = _verify_answer(resource, response_id, answer_format, calls)
    checked = _audio(resource, response_id, speech, stored=stored)
    return answer if structured_text else checked


def _read_resource(resource, request, response_id, retrieval_include, mcp_approval_requests, tool_history,
                   *, structured_text, output_bindings=None, approval_targets=None, legacy_queue=None,
                   prompt_version=None, capture_programs=None):
    if response_id is None:
        response_id = _field(resource, 'id')
    original = request
    request = _posted(request, response_id)
    context = _request_context(request, response_id, history=tool_history, legacy_queue=legacy_queue,
                               prompt_version=prompt_version)
    scores = _Probabilities.for_request(request if original is not None else None, retrieval_include,
                                        response_id, context.get('prompt_scores'))
    fmt = _answer_format(request, response_id, prompt_version)
    if structured_text and fmt is None:
        raise ResponseStreamProtocolError('Original structured text format required', response_id)
    speech = _Speech() if request.get('q4t_audio') is not None else None
    messages = _ProjectedAnnotations(False)
    if scores is not None and _progress_has(resource, 'created_at') and isinstance(_field(resource, 'output'), list):
        messages = _Messages(False, scores, scores.include, retrieval_include)
    calls = _calls_for(request, response_id=response_id, mcp_approval_requests=mcp_approval_requests,
                       tool_history=tool_history, projection=_tool_projection(retrieval_include, scores),
                       prompt_version=prompt_version)
    calls.output_bindings = output_bindings
    calls.catalog.approval_targets = approval_targets
    if capture_programs is not None:
        if not (calls.catalog.program and calls.catalog.client_catalog_complete and calls.catalog.known_prefix):
            raise ResponseStreamProtocolError('Incomplete original program catalog', response_id)
        calls.capture_programs = capture_programs
    if output_bindings is not None or capture_programs is not None:
        calls.catalog.ambiguous_outputs = set()
    return _verify_terminal(resource, response_id, context['tool_policy']['review'],
                            context=context,
                            answer_format=fmt, probabilities=scores, structured_text=structured_text,
                            speech=speech, calls=calls, messages=messages, stored=True)


def read_response_resource(resource, *, request=None, response_id=None, retrieval_include=None,
                           mcp_approval_requests=None, tool_history=None, legacy_queue=None, prompt_version=None):
    """Check a resource. Pass the GET selectors as retrieval_include for a stored projection."""
    return _read_resource(resource, request, response_id, retrieval_include, mcp_approval_requests,
                          tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version, structured_text=False)


def response_structured_text(resource, *, request, response_id=None, retrieval_include=None,
                             mcp_approval_requests=None, tool_history=None, legacy_queue=None, prompt_version=None):
    """Check a structured response and return the parent's original JSON or None for a non-answer."""
    return _read_resource(resource, request, response_id, retrieval_include, mcp_approval_requests,
                          tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version, structured_text=True)


def response_client_calls(resource, *, request=None, response_id=None, retrieval_include=None,
                          mcp_approval_requests=None, tool_history=None, legacy_queue=None, prompt_version=None):
    """Select client function/custom calls. Check the business ledger before executing a replay."""
    read_response_resource(resource, request=request, response_id=response_id, retrieval_include=retrieval_include,
                           mcp_approval_requests=mcp_approval_requests, tool_history=tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)
    if _field(resource, 'status') != 'completed':
        return []
    output = _field(resource, 'output')
    if not isinstance(output, list):
        raise ResponseStreamProtocolError('Missing response output', _field(resource, 'id'))
    ended = _ended_programs(output)
    return [item for item in output if _field(item, 'type') in _CALL_TYPES and _awaits_client(item, ended)]


def _check_mcp_source(request, rid):
    # Missing history may hide a declaration. A damaged input or tools value
    # must not create that exception for a native Responses request.
    body = _posted(request, rid)
    invalid = ResponseStreamProtocolError('Invalid original MCP request', rid)
    if ('agent' in body or 'session' in body
            or not any(body.get(k) is not None for k in
                       ('input', 'instructions', 'previous_response_id', 'conversation', 'prompt'))):
        raise invalid
    for key in ('previous_response_id', 'conversation'):
        value = body.get(key)
        if value is None:
            continue
        if key == 'conversation' and not isinstance(value, str):
            fields = _supplied_fields(value, rid, 'conversation')
            if set(fields) != {'id'}:
                raise invalid
            value = fields['id']
        if not _application_id(value):
            raise invalid
    tools = body.get('tools', ())
    if not isinstance(tools, (tuple, list)) or any(not isinstance(_field(t, 'type'), str) for t in tools):
        raise invalid
    items = body.get('input', ())
    if isinstance(items, str) or items is None and body.get('prompt') is not None:
        return
    if not isinstance(items, (tuple, list)):
        raise invalid
    for item in items:
        if _item_reference(item):
            if (not _application_id(_field(item, 'id'))
                    or _supplied_fields(item, rid, 'reference').keys() - {'type', 'id'}):
                raise invalid
        elif _field(item, 'type') == 'compaction' and _compaction_id(item) is None:
            raise invalid


def response_mcp_decisions(resource, decisions, *, request, response_id, retrieval_include=None,
                           mcp_approval_requests=None, tool_history=None, legacy_queue=None, prompt_version=None):
    """Pair explicit decisions with the proposals actually reviewed, without I/O.

    Only input belongs in the next request. Retain mcp_approval_requests locally
    for receipt validation. The application owns authorization and its ledger.
    """
    return _reviewed_decisions(resource, decisions, request, response_id, retrieval_include,
                               mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)


def _reviewed_decisions(resource, decisions, request, rid, retrieval_include, mcp_approval_requests,
                        tool_history, *, output_bindings=None, approval_targets=None, legacy_queue=None, prompt_version=None):
    if not _application_id(rid) or not isinstance(decisions, (list, tuple)) or not 1 <= len(decisions) <= 64:
        raise ResponseStreamProtocolError('Expected original request, response ID and MCP decisions', rid)
    _check_mcp_source(request, rid)
    # A complete instructions-only body has no implicit input history.
    # Make that explicit for the local catalog, never in the submitted body.
    if 'input' not in _posted(request, rid):
        request = dict(request, input=[])
    _read_resource(resource, request, rid, retrieval_include, mcp_approval_requests, tool_history,
                   legacy_queue=legacy_queue, prompt_version=prompt_version, structured_text=False, output_bindings=output_bindings, approval_targets=approval_targets)
    output = _field(resource, 'output')
    if _field(resource, 'status') != 'completed' or not isinstance(output, list):
        raise ResponseStreamProtocolError('Expected completed MCP proposals', rid)

    pending = {}
    for decision in decisions:
        if (not isinstance(decision, Mapping) or set(decision) not in
                ({'proposal', 'approve'}, {'proposal', 'approve', 'reason'})):
            raise ResponseStreamProtocolError('Invalid MCP decision fields', rid)
        proposal = dict(_supplied_fields(decision['proposal'], rid, 'reviewed MCP proposal'))
        key = proposal.get('id')
        if (set(proposal) != {'type', 'id', 'server_label', 'name', 'arguments'}
                or not _application_id(key) or key in pending or type(decision['approve']) is not bool):
            raise ResponseStreamProtocolError('Invalid or duplicate MCP decision', rid)
        item = dict(type='mcp_approval_response', approval_request_id=key, approve=decision['approve'])
        if 'reason' in decision:
            reason = decision['reason']
            if reason is not None and reason != '' and not _short_text(reason, 65536):
                raise ResponseStreamProtocolError('Invalid MCP approval reason', rid)
            item['reason'] = reason
        pending[key] = proposal, item

    inputs, reviewed = [], []
    for current in output:
        if _field(current, 'type') != 'mcp_approval_request':
            continue
        pair = pending.pop(_field(current, 'id'), None)
        if pair is None:
            continue
        proposal, item = pair
        if proposal != _supplied_fields(current, rid, 'MCP proposal'):
            raise ResponseStreamProtocolError('Reviewed MCP proposal changed', rid)
        inputs.append(item)
        reviewed.append(proposal)
    if pending:
        raise ResponseStreamProtocolError('Unknown MCP proposal', rid)
    _McpApprovals(inputs, reviewed, rid)
    return dict(input=inputs, mcp_approval_requests=reviewed)


def response_tool_outputs(resource, results, *, request, response_id, confirmed_call_ids=(),
                          retrieval_include=None, mcp_approval_requests=None, tool_history=None,
                          conversation_id=None, partial_append=False, legacy_queue=None, prompt_version=None):
    """Build new input items from original declarations and results keyed by call_id.

    Supply confirmed_call_ids only from a verified earlier write for this response.
    Pass conversation_id only for a direct append with the stricter item shape.
    Use partial_append=True only to store a subset before a later complete turn.
    No lookup, execution or submission is performed.
    """
    bindings = _result_bindings(resource, results, request, response_id, retrieval_include,
                                mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)
    if conversation_id is not None:
        _check_result_owner(request, resource, conversation_id, response_id)
    return _bound_results(resource, results, confirmed_call_ids, bindings, response_id,
                          append=conversation_id is not None, partial_append=partial_append)


def _result_owner(value, rid):
    if isinstance(value, Mapping) and set(value) == {'id'}:
        value = value['id']
    if not isinstance(value, str) or not value:
        raise ResponseStreamProtocolError('Tool submission differs from the original calls', rid)
    return value


def _check_result_owner(request, resource, conversation_id, rid):
    original = _posted(request, rid).get('conversation')
    destination = _result_owner(original, rid) if original is not None else None
    if conversation_id is not None and (
            not _application_id(conversation_id) or conversation_id != destination
            or conversation_id != _field(_field(resource, 'conversation'), 'id')):
        raise ResponseStreamProtocolError('Tool submission differs from the original calls', rid)


def _result_bindings(resource, results, request, rid, retrieval_include, mcp_approval_requests, tool_history,
                     legacy_queue=None, prompt_version=None):
    if not isinstance(request, Mapping) or not isinstance(rid, str) or not rid or not results:
        raise ResponseStreamProtocolError('Expected original request, response ID and tool results', rid)
    bindings = {}
    _read_resource(resource, request, rid, retrieval_include, mcp_approval_requests, tool_history,
                   legacy_queue=legacy_queue, prompt_version=prompt_version, structured_text=False, output_bindings=bindings)
    return bindings


def _check_function_result(value, schema, rid):
    if schema is not None and isinstance(value, str):
        parsed = _receipt_json(value, rid, 'tool result', object)
        _check_schema_value(parsed, schema, rid, 'Tool result differs from declaration')


def _bound_results(resource, results, confirmed_call_ids, bindings, rid, *, immutable_parent=False,
                   append=False, partial_append=False):
    if (type(partial_append) is not bool or partial_append and not append
            or not isinstance(results, Mapping) or not isinstance(confirmed_call_ids, (list, tuple))
            or not all(isinstance(k, str) for k in confirmed_call_ids)):
        raise ResponseStreamProtocolError('Invalid tool result mapping or confirmed calls', rid)
    confirmed = set(confirmed_call_ids)
    if (_field(resource, 'status') != 'completed' or len(confirmed) != len(confirmed_call_ids)
            or confirmed.intersection(results) or (confirmed | set(results)) - bindings.keys()):
        raise ResponseStreamProtocolError('Unknown, repeated or unfinished tool result', rid)
    items = []
    for key, (identity, schema) in bindings.items():
        kind, _, _, _, _, asynchronous, _, parent = identity
        # A sibling write never adds results to the specified parent.
        if key in confirmed and immutable_parent and not asynchronous and parent is None:
            raise ResponseStreamProtocolError('Missing synchronous tool result for parent response', rid)
        # A partial write does not change the pending set. Only IDs from
        # verified earlier writes may remove rivals during target inference.
        if key in confirmed or (asynchronous or partial_append) and key not in results:
            continue
        if key not in results:
            raise ResponseStreamProtocolError('Missing synchronous tool result', rid)
        tag = kind + '_output'
        value = results[key]
        _check_result_content(value, tag, rid, strict=append)
        _check_function_result(value, schema, rid)
        item = dict(type=tag, call_id=key, output=deepcopy(value))
        if parent is not None:
            item['caller'] = dict(type='program', caller_id=parent)
        items.append(item)
    if append and len(items) > 20:
        raise ResponseStreamProtocolError('Too many items for a conversation append', rid)
    return items


def _check_approval_targets(body, proposals, targets, rid, *, defaults=None, template=()):
    invalid = ResponseStreamProtocolError('Approval submission differs from the reviewed target', rid)
    # Only the approval comparison sees the effective registered settings.
    # Receipt replay, pages and checkpoint identity use the original body.
    defaults = defaults or {}
    tools = body.get('tools', defaults.get('tools', []))
    limit = body.get('max_tool_calls', defaults.get('max_tool_calls'))
    if limit is not None and (type(limit) not in (int, float)
                              or not len(proposals) <= limit <= 2**31 - 1 or int(limit) != limit):
        raise invalid
    _tool_rows(tools, rid)
    declarations = {}
    deferred = set()
    for tool in tools:
        if _field(tool, 'type') != 'mcp':
            continue
        label = tool.get('server_label')
        if not _short_text(label, 256) or label in declarations:
            raise invalid
        declarations[label] = _McpPolicy(tool, rid)
        if tool.get('defer_loading'):
            deferred.add(label)
    activated = {}
    for row in template:
        if (row.get('type') == 'additional_tools' or row.get('type') == 'tool_search_output'
                and row.get('status') in (None, 'completed')):
            for tool in row['tools']:
                if tool['type'] == 'mcp':
                    activated[tool['server_label']] = _McpPolicy(tool, rid)
    for proposal in proposals:
        label = proposal['server_label']
        name = proposal['name']
        original, direct, program, hint, history = targets[proposal['id']]
        if not direct and not program:
            raise invalid
        # ResolveResponsesToolHistory starts with eager declarations and
        # merges completed searches and additional_tools in history order.
        posted = declarations.get(label)
        current = activated.get(label) or history.get(label, None if label in deferred else posted)
        if current is None and not direct and posted is None:
            # Only a sealed program can use its saved definition.
            continue
        if current is None or original is None or original.target is None:
            raise invalid
        # A reused directory may hide the hint. Require every possible
        # original value to remain allowed until the caller supplies it.
        hints = (hint,) if hint is not None else (True, False)
        # A superseded default is not a second explicit grant.
        for policy in (current, posted if 'tools' in body else None):
            if policy is not None and (policy.target != original.target
                    or direct and not policy.direct or program and not policy.programmatic
                    or any(original.allowed(name, h) and not policy.allowed(name, h) for h in hints)):
                raise invalid


def _result_namespace(kind, space):
    # Native function selectors name the global namespace with an empty string.
    return '' if kind == 'function_call_output' and space is None else space


def _submitted_result_matches(row, expected, binding, *, append):
    # Match the submitted input, not the server's canonical stored item.
    # A concrete item ID would also need its own trusted original.
    identity, _ = binding
    kind, _, _, name, namespace, _, _, parent = identity
    if parent is None and 'caller' in row:
        expected['caller'] = None if row['caller'] is None else {'type': 'direct'}
    if kind == 'function_call':
        if 'id' in row:
            expected['id'] = None
        for field, value in (('name', name), ('namespace', _result_namespace(expected['type'], namespace))):
            if field in row:
                expected[field] = None if row[field] is None else value
        # Status describes the submitted item, not the execution outcome.
        if 'status' in row:
            # A program may resume only after its child has completed.
            if (row['status'] not in (None, 'completed') and
                    (parent is not None and not append or row['status'] not in ('in_progress', 'incomplete'))):
                return False
            expected['status'] = row['status']
    return _write_value_matches(row, expected)


def _pending_functions(prefix, posted, history, rid, slots=None, start=0, *, persisted=False):
    """Normalize the public selectors, retaining the source index for fresh implicit results."""
    invalid = ResponseStreamProtocolError('Unproven pending function target', rid)
    if (any(posted.get(k) is not None for k in ('prompt', 'session', 'agent')) or
            any(posted.get(k) is not None for k in ('conversation', 'previous_response_id'))
            and (not history or 'inherited' not in history)):
        raise invalid
    # Include all possible rivals. An unanswered async call is pending even
    # if this particular submission intentionally supplies no result for it.
    # ResolveFunctionOutputIds precedes unsealing. Only persisted calls
    # compete for the target, even if a private prefix also contains calls.
    seal = _field(history, 'sealed_prefix')
    omitted = len(seal['items']) if seal and not persisted else 0
    prior = []
    for index, item in enumerate(prefix):
        if index < omitted:
            continue
        kind = _field(item, 'type')
        if _item_reference(item):
            raise invalid
        # The retained seal proves the omitted prefix. Later encrypted
        # reasoning (including fresh output) has its own ciphertext.
        if kind == 'compaction' and (not _compaction_id(item) or index == omitted and not seal):
            raise invalid
        if kind == 'reasoning' and _field(item, 'encrypted_content') is not None:
            opaque = _field(item, 'encrypted_content')
            if not _application_id(_field(item, 'id')) or not isinstance(opaque, str) or not opaque:
                raise invalid
        if kind not in (*_CALL_TYPES, 'function_call_output'):
            continue
        key = _field(item, 'call_id')
        row = dict(type=kind, call_id=key)
        if (slots is not None and index >= start and kind == 'function_call_output'
                and key is None and _field(item, 'id') is None):
            slots[len(prior)] = index
            row.update(name=_field(item, 'name'), namespace=_field(item, 'namespace'))
        elif not _short_text(key, 256):
            raise invalid
        caller = _field(item, 'caller')
        if caller is not None:
            caller = dict(_supplied_fields(caller, rid, 'tool caller'))
            if caller != {'type': 'direct'} and not (
                    set(caller) == {'type', 'caller_id'} and caller['type'] == 'program'
                    and _short_text(caller['caller_id'], 256)):
                raise invalid
            row['caller'] = caller
        if kind == 'function_call':
            name, space = _field(item, 'name'), _field(item, 'namespace')
            status = _field(item, 'status')
            if (not _tool_name(name) or space is not None and not _tool_name(space)
                    or status not in (None, 'completed', 'in_progress', 'incomplete')):
                raise invalid
            row.update(name=name, namespace=space or '', status=status or 'completed')
        prior.append(row)
    return prior


def _check_pending_targets(prefix, posted, history, outputs, inferred, confirmed, rid, *, persisted=False):
    """Check the original selectors before accepting a locally recorded target."""
    prior = _pending_functions(prefix, posted, history, rid, persisted=persisted)
    invalid = ResponseStreamProtocolError('Unproven pending function target', rid)
    # A confirmed sibling write changes a mutable conversation only.
    for key in confirmed:
        prior.append(dict(type='function_call_output', call_id=key, caller=confirmed[key]))
    if not _write_inferred_targets(prior + outputs, {len(prior) + i for i in inferred}, {}):
        raise invalid


def _result_page_item(row, item_id, append):
    # CanonicalItem removes null selectors. Only the conversation view
    # hides the custom status. Never apply these defaults to the write.
    expected = dict(row, id=item_id)
    if row['type'] == 'function_call_output':
        for name in ('name', 'namespace'):
            if expected.get(name) is None:
                expected.pop(name, None)
        if expected.get('status') is None:
            expected['status'] = 'completed'
    elif not append:
        expected['status'] = 'completed'
    return expected


def _submission_rows(rows, targets, resource, request, history, bindings, confirmed, mutable, append, rid,
                     prompt_version):
    """Resolve on private comparison copies only. Never rewrite the operation."""
    if targets is None:
        return rows
    invalid = ResponseStreamProtocolError('Invalid saved tool submission targets', rid)
    if (not isinstance(targets, dict) or not targets.keys() <= {'call_ids', 'stored_items', 'resolved_items'}
            or not all(isinstance(row, dict) for row in rows)):
        raise invalid
    try:
        if not _stored_tool_json(targets):
            raise invalid
    except RecursionError:
        raise invalid from None
    submitted = [row for row in rows if row.get('type') != 'mcp_approval_response']
    keys = targets.get('call_ids')
    if (not isinstance(keys, list) or not keys or len(keys) != len(submitted)
            or not all(_short_text(key, 256) for key in keys) or len(set(keys)) != len(keys)):
        raise invalid
    stored = targets.get('stored_items', [])
    if (not isinstance(stored, list) or 'stored_items' in targets and not stored
            or len(stored) > len(submitted)):
        raise invalid
    originals = {}
    for saved in stored:
        if not isinstance(saved, dict) or not _application_id(saved.get('id')) or saved['id'] in originals:
            raise invalid
        originals[saved['id']] = saved
    observed = targets.get('resolved_items')
    if 'resolved_items' in targets and (not isinstance(observed, list) or len(observed) != len(keys)):
        raise invalid
    if mutable and observed is None and any(row.get('call_id') is None for row in submitted):
        raise invalid
    checked, inferred, ids = [], set(), set()
    posted = _registered_request(_posted(request, rid), rid, history, prompt_version)
    inputs = _tool_inputs(posted, history, rid)
    # Instructions alone do not erase inherited items.
    if isinstance(inputs, str) or (inputs is None and _fresh_input(posted)):
        inputs = []
    output = _field(resource, 'output')
    if not isinstance(inputs, (list, tuple)) or len(inputs) + len(output) + len(rows) > 4096:
        raise invalid
    prefix = [*inputs, *output]
    # Both input pages and conversation appends require distinct item IDs.
    # These IDs occupy a separate namespace from the tool call IDs.
    for item in prefix:
        item_id = _field(item, 'id')
        if item_id is not None:
            if not _application_id(item_id) or item_id in ids:
                raise invalid
            ids.add(item_id)
    for index, (source, key) in enumerate(zip(submitted, keys)):
        # Only a trusted existing identity can bypass pending-call inference.
        saved, row = None, source
        item_id = source.get('id')
        if item_id is not None:
            if not _application_id(item_id) or item_id not in originals:
                raise invalid
            saved = originals.pop(item_id)
            if _item_reference(source):
                if source.keys() - {'type', 'id'}:
                    raise invalid
                row = saved
            row = {k: v for k, v in row.items() if k != 'id'}
            if _item_reference(source) and not append and row.get('type') == 'custom_tool_call_output':
                if row.pop('status', None) != 'completed':
                    raise invalid
        elif source.get('call_id') is None:
            inferred.add(index)
        kind = row.get('type')
        if (kind not in ('function_call_output', 'custom_tool_call_output')
                or row.get('call_id') != key and not (kind == 'function_call_output' and row.get('call_id') is None)):
            raise invalid
        row = dict(row, call_id=key)
        checked.append(row)
        # Validate the result (including media) against its original call below.
        if observed is not None or saved is not None:
            actual = observed[index] if observed is not None else saved
            if (not isinstance(actual, dict) or not _application_id(actual.get('id'))
                    or actual['id'] in ids or item_id is not None and item_id != actual['id']):
                raise invalid
            ids.add(actual['id'])
            expected = _result_page_item(row, actual['id'], append)
            if (not _write_value_matches(actual, expected)
                    or saved is not None and not _write_value_matches(saved, expected)):
                raise invalid
    if originals:
        raise invalid
    if inferred:
        previous = {}
        if mutable:
            for key in confirmed:
                identity, _ = bindings[key]
                if identity[0] == 'function_call':
                    previous[key] = dict(type='program', caller_id=identity[-1]) if identity[-1] else None
        _check_pending_targets(prefix, posted, history, checked, inferred, previous, rid)
    replacements = iter(checked)
    return [row if row.get('type') == 'mcp_approval_response' else next(replacements) for row in rows]


def verified_response_tool_submission(resource, results, submitted, *, request, response_id,
                                      conversation_id=None, partial_append=False, confirmed_call_ids=(), retrieval_include=None,
                                      mcp_approval_requests=None, tool_history=None, mcp_decisions=None,
                                      legacy_queue=None, prompt_version=None, submission_targets=None):
    """Check a saved tool-only write and return its original body for lookup.

    The tool builder emits call order, but the receipt binds submitted order.
    For an items append pass the original target conversation ID. This does
    not confirm that the write succeeded, or perform any I/O. Supply this
    write's mcp_decisions separately from any approvals of the parent turn.
    Only a direct items append can use partial_append=True.
    For implicit targets supply the original ordered call_ids independently of
    the body. A mutable conversation also requires verified resolved_items.
    Supply trusted stored_items separately for existing item identities.
    """
    return _verify_followup_submission(
        resource, results, submitted, request=request, response_id=response_id, conversation_id=conversation_id,
        partial_append=partial_append, confirmed_call_ids=confirmed_call_ids, retrieval_include=retrieval_include,
        mcp_approval_requests=mcp_approval_requests, tool_history=tool_history, mcp_decisions=mcp_decisions,
        legacy_queue=legacy_queue, prompt_version=prompt_version, submission_targets=submission_targets)


def _verify_followup_submission(resource, results, submitted, *, request, response_id,
                                conversation_id=None, partial_append=False, confirmed_call_ids=(),
                                retrieval_include=None, mcp_approval_requests=None, tool_history=None,
                                mcp_decisions=None, legacy_queue=None, prompt_version=None, submission_targets=None,
                                defaults=None, template=()):
    rid = response_id
    invalid = ResponseStreamProtocolError('Tool submission differs from the original calls', rid)
    try:
        if not isinstance(submitted, dict) or _LOCAL_HISTORY_KEYS & submitted.keys() or not _stored_tool_json(submitted):
            raise invalid
        body = deepcopy(submitted) if conversation_id is not None else _stored_request(submitted, rid)
    except RecursionError:
        raise invalid from None
    approvals = {}
    if mcp_decisions is None:
        bindings = _result_bindings(resource, results, request, rid, retrieval_include,
                                    mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)
    else:
        if conversation_id is not None or {'mcp_decisions', 'mcpDecisions', 'mcp_approval_requests',
                                           'mcpApprovalRequests'} & body.keys():
            raise invalid
        bindings, targets = {}, {}
        batch = _reviewed_decisions(resource, mcp_decisions, request, rid, retrieval_include,
                                    mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version,
                                    output_bindings=bindings,
                                    approval_targets=targets)
        _check_approval_targets(body, batch['mcp_approval_requests'], targets, rid,
                                defaults=defaults, template=template)
        approvals = {item['approval_request_id']: item for item in batch['input']}
    outputs = _bound_results(resource, results, confirmed_call_ids, bindings, rid,
                             immutable_parent=body.get('previous_response_id') is not None,
                             append=conversation_id is not None, partial_append=partial_append)
    if conversation_id is not None:
        rows = body.get('items')
        if set(body) != {'items'} or not isinstance(rows, list) or len(rows) > 20:
            raise invalid
    else:
        rows = body.get('input')
        if not isinstance(rows, list) or 'items' in body:
            raise invalid
        if body.get('previous_response_id') is not None:
            # HTTP receipt lookup cannot use a connection-local WebSocket parent.
            if (body['previous_response_id'] != rid or body.get('conversation') is not None
                    or _posted(request, rid).get('store') is False or _field(resource, 'store') is False):
                raise invalid
        else:
            conversation_id = _result_owner(body.get('conversation'), rid)
    _check_result_owner(request, resource, conversation_id, rid)
    rows = _submission_rows(rows, submission_targets, resource, request, tool_history,
                            bindings, confirmed_call_ids, conversation_id is not None, 'items' in body, rid,
                            prompt_version)
    pending = {row['call_id']: row for row in outputs}
    for row in rows:
        if _field(row, 'type') == 'mcp_approval_response':
            key = row.get('approval_request_id')
            if not isinstance(key, str) or key not in approvals:
                raise invalid
            expected = approvals.pop(key)
            if 'request_id' in row:
                expected['request_id'] = key
            if 'id' in row:
                expected['id'] = None
            if not _write_value_matches(row, expected):
                raise invalid
            continue
        key = _field(row, 'call_id')
        if (not isinstance(key, str) or key not in pending or
                not _submitted_result_matches(row, pending.pop(key), bindings[key], append='items' in body)):
            raise invalid
    if pending or approvals:
        raise invalid
    return body


def _valid_sequence(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


_CURSOR_PHASES = ('created', 'starting', 'queued', 'in_progress', 'projected', 'terminal')


def _checkpoint_mac(key, scope, rid, body):
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError('Expected at least 32 bytes of checkpoint key material')
    if any(not _short_text(v, 512) or '\0' in v for v in (scope, rid)):
        raise ValueError('Expected a checkpoint scope and response ID')
    data = '\0'.join(('q4t.responses.cursor.v1', scope, rid, body)).encode()
    return hmac.digest(key, data, 'sha256').hex()


def _checkpoint_prompt_options(seen):
    """Keep omission distinct from an observed null limit. Store no tool names."""
    if not seen:
        return ()
    limit = seen.get('max_tool_calls', ...)
    return (seen['tool_choice'].hex() if 'tool_choice' in seen else '-',
            str(int(seen['parallel_tool_calls'])) if 'parallel_tool_calls' in seen else '-',
            '-' if limit is ... else 'n' if limit is None else str(int(limit)),
            seen.get('format', '-'))


def _restore_prompt_options(parts, invalid):
    choice, parallel, limit, fmt = parts
    if (all(value == '-' for value in parts)
            or (choice != '-' and not re.fullmatch('[0-9a-f]{64}', choice))
            or parallel not in ('-', '0', '1')
            or (limit not in ('-', 'n') and (
                not re.fullmatch('[1-9][0-9]{0,9}', limit) or int(limit) > 2**31 - 1))
            or fmt not in ('-', 'text', 'json_object', 'json_schema')):
        raise invalid
    seen = {}
    if choice != '-':
        seen['tool_choice'] = bytes.fromhex(choice)
    if parallel != '-':
        seen['parallel_tool_calls'] = parallel == '1'
    if limit != '-':
        seen['max_tool_calls'] = None if limit == 'n' else int(limit)
    if fmt != '-':
        seen['format'] = fmt
    return seen


_RESPONSE_IDENTITY = ('created_at', 'model', 'previous_response_id', 'conversation')


_TURN_VERBOSITY = ('-', 'low', 'medium', 'high')
_TURN_FORMAT = ('-', 'text', 'json_object', 'json_schema')


def _pack_turn_checkpoint(fields, identity):
    # rc6 combines both limits in 11 characters, one more than the largest
    # decimal tool limit. Keep all nine digests and the original authenticator.
    _, seq, output, phase, prompt, version, fmt, verbosity, pin, *options = fields
    choice, parallel, limit, kind = options or ('-',) * 4
    image = {None: '-', 'enabled': 'e', 'disabled': 'd'}[identity.get('image')]
    flags = (str(_CURSOR_PHASES.index(phase)) + output + str(_TURN_VERBOSITY.index(verbosity))
             + image + parallel + str(_TURN_FORMAT.index(kind)))
    tag = 'q4t_rc5'
    if 'max_output_tokens' in identity:
        tag = 'q4t_rc6'
        calls = 0 if limit == '-' else 2**31 if limit == 'n' else int(limit)
        packed = struct.pack('>II', identity['max_output_tokens'], calls)
        limit = base64.urlsafe_b64encode(packed).decode().rstrip('=')
    return [tag, format(int(seq), 'x'), flags, prompt, version, fmt, pin, choice, limit,
            *(identity[k].hex() if k in identity else '-' for k in _RESPONSE_IDENTITY),
            identity['turns'].hex() if 'turns' in identity else '-']


def _unpack_turn_checkpoint(fields, invalid):
    if (len(fields) != 14 or not re.fullmatch('0|[1-9a-f][0-9a-f]{0,13}', fields[1])
            or not re.fullmatch('[0-5][01][0-3][ed-][01-][0-3]', fields[2])):
        raise invalid
    tag, seq, flags, prompt, version, fmt, pin, choice, limit, *digests = fields
    budget = None
    if tag == 'q4t_rc6':
        if not re.fullmatch('[A-Za-z0-9_-]{11}', limit):
            raise invalid
        packed = base64.urlsafe_b64decode(limit + '=')
        budget, calls = struct.unpack('>II', packed)
        if (base64.urlsafe_b64encode(packed).decode() != limit + '='
                or not 1 <= budget < 2**31 or calls > 2**31):
            raise invalid
        limit = '-' if calls == 0 else 'n' if calls == 2**31 else str(calls)
    phase, output, verbosity, image, parallel, kind = flags
    options = [choice, parallel, limit, _TURN_FORMAT[int(kind)]]
    fields[:] = ['q4t_rc3', str(int(seq, 16)), output, _CURSOR_PHASES[int(phase)],
                 prompt, version, fmt, _TURN_VERBOSITY[int(verbosity)], pin]
    if options != ['-'] * 4:
        fields.extend(options)
    if image != '-':
        fields[0] = 'q4t_rc4'
        fields.append(image)
    fields.extend(digests[:-1])
    raw = digests[-1]
    if budget is not None and raw == '-':
        return None, budget
    if not re.fullmatch('[A-Za-z0-9_-]{43}', raw):
        raise invalid
    receipt = base64.urlsafe_b64decode(raw + '=')
    if base64.urlsafe_b64encode(receipt).decode() != raw + '=':
        raise invalid
    return receipt, budget


def _compact_checkpoint(fields, identity):
    # Keep every digest intact within the original 512-character token limit.
    if identity:
        if 'turns' in identity or 'max_output_tokens' in identity:
            fields = _pack_turn_checkpoint(fields, identity)
        else:
            fields[0] = 'q4t_rc4' if 'image' in identity else 'q4t_rc3'
            if 'image' in identity:
                fields.append({'enabled': 'e', 'disabled': 'd'}[identity['image']])
            fields.extend(identity[k].hex() if k in identity else '-' for k in _RESPONSE_IDENTITY)
        for i, value in enumerate(fields):
            if len(value) == 64:
                fields[i] = base64.urlsafe_b64encode(bytes.fromhex(value)).decode().rstrip('=')
    return '.'.join(fields)


def _expand_checkpoint(fields, invalid):
    turns = budget = None
    if fields[0] in ('q4t_rc5', 'q4t_rc6'):
        turns, budget = _unpack_turn_checkpoint(fields, invalid)
    image = None
    if fields[0] == 'q4t_rc4':
        if len(fields) not in (14, 18) or fields[-5] not in ('e', 'd'):
            raise invalid
        image = 'enabled' if fields.pop(-5) == 'e' else 'disabled'
    elif fields[0] != 'q4t_rc3':
        return {}
    if len(fields) not in (13, 17):
        raise invalid
    for i, value in enumerate(fields):
        if len(value) < 43:
            continue
        if not re.fullmatch('[A-Za-z0-9_-]{43}', value):
            raise invalid
        raw = base64.urlsafe_b64decode(value + '=')
        if base64.urlsafe_b64encode(raw).decode() != value + '=':
            raise invalid
        fields[i] = raw.hex()
    parts = fields[-4:]
    del fields[-4:]
    if ((image is None and turns is None and budget is None and all(v == '-' for v in parts))
            or any(v != '-' and len(v) != 64 for v in parts)):
        raise invalid
    fields[0] = 'q4t_rc2' if len(fields) == 13 else 'q4t_rc1'
    identity = {k: bytes.fromhex(v) for k, v in zip(_RESPONSE_IDENTITY, parts) if v != '-'}
    if budget is not None:
        identity['max_output_tokens'] = budget
    if turns is not None:
        identity['turns'] = turns
    if image is not None:
        identity['image'] = image
    return identity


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
        # A reconstructed cursor has no snapshot history. Reusing this object
        # also preserves the last verified transition across a disconnect.
        self._progress = 'resumed' if sequence_number is not None else None
        self._can_checkpoint = sequence_number is None
        self._prompt = ...  # Unknown until a full snapshot has been checked.
        self._text = None
        self._tool_pin = None
        self._prompt_tools = {}  # Only values observed on this response.
        self._replay_check = None
        self._progress_identity = {}  # Field digests and the resolved image mode only.

    @property
    def response_id(self):
        return self._response_id

    @property
    def sequence_number(self):
        return self._sequence_number

    @property
    def saw_output(self):
        return self._saw_output

    @property
    def terminal(self):
        """A terminal SSE event was verified. This cursor cannot advance again."""
        return self._progress == 'terminal'

    def checkpoint(self, *, key, scope):
        """Authenticate the public resume point for private application storage."""
        if not self._can_checkpoint or self._progress not in _CURSOR_PHASES:
            raise ValueError('Expected a verified response checkpoint')
        prompt = 'u' if self._prompt is ... else '-' if self._prompt is None else self._prompt[0].hex()
        fmt, verbosity = self._text or (None, None)
        options = _checkpoint_prompt_options(self._prompt_tools)
        fields = ['q4t_rc2' if options else 'q4t_rc1', str(self.sequence_number),
                  str(int(self.saw_output)), self._progress, prompt, self.prompt_version or '-',
                  fmt.hex() if fmt else '-', verbosity or '-', self._tool_pin.hex(), *options]
        body = _compact_checkpoint(fields, self._progress_identity)
        return body + '.' + _checkpoint_mac(key, scope, self.response_id, body)

    @classmethod
    def from_checkpoint(cls, token, *, key, scope, response_id):
        """Use a trusted tenant/workflow scope and ID, independent of the token."""
        invalid = ResponseStreamProtocolError('Invalid response checkpoint', response_id)
        if not isinstance(token, str) or len(token) > 512 or not token.isascii():
            raise invalid
        body, _, tag = token.rpartition('.')
        expected = _checkpoint_mac(key, scope, response_id, body)
        if not hmac.compare_digest(tag, expected):
            raise invalid
        fields = body.split('.')
        identity = _expand_checkpoint(fields, invalid)
        if (fields[0], len(fields)) not in (('q4t_rc1', 9), ('q4t_rc2', 13)):
            raise invalid
        _, number, output, phase, prompt, version, fmt, verbosity, pin, *options = fields
        digest = re.compile('[0-9a-f]{64}').fullmatch
        if (not re.fullmatch('0|[1-9][0-9]{0,15}', number) or not _valid_sequence(int(number))
                or output not in ('0', '1') or phase not in _CURSOR_PHASES
                or (prompt not in ('-', 'u') and not digest(prompt))
                or (version != '-' and (prompt in ('-', 'u') or not re.fullmatch('[1-9][0-9]{0,8}', version)))
                or (fmt != '-' and not digest(fmt)) or verbosity not in ('-', 'low', 'medium', 'high')
                or not digest(pin)):
            raise invalid
        cursor = cls(response_id, int(number), saw_output=output == '1')
        cursor._can_checkpoint = True
        cursor._progress = phase
        if prompt != 'u':
            cursor._prompt = None if prompt == '-' else (
                bytes.fromhex(prompt), None if version == '-' else version)
        if fmt != '-' or verbosity != '-':
            cursor._text = (None if fmt == '-' else bytes.fromhex(fmt),
                            None if verbosity == '-' else verbosity)
        cursor._tool_pin = bytes.fromhex(pin)
        cursor._progress_identity = identity
        if options:
            cursor._prompt_tools = _restore_prompt_options(options, invalid)
        return cursor

    @property
    def prompt_version(self):
        """Persist this version with the original request before numeric-only resume."""
        return self._prompt[1] if self._prompt not in (..., None) else None

    def _check_id(self, identifier):
        if not isinstance(identifier, str) or not identifier:
            raise ResponseStreamProtocolError('Missing response ID for stream cursor', self.response_id)
        if self.response_id is not None and identifier != self.response_id:
            raise ResponseStreamProtocolError('Response ID differs from stream cursor', self.response_id)

    def _bind(self, identifier):
        self._check_id(identifier)
        self._response_id = identifier

    def _record(self, identifier, sequence, *, commit, progress, saw_output=False):
        expected = 0 if self.sequence_number is None else self.sequence_number + 1
        if not _valid_sequence(sequence) or sequence != expected:
            raise ResponseStreamProtocolError('Unexpected response event sequence', self.response_id or identifier)
        self._bind(identifier)
        if commit:
            self._sequence_number = sequence
            self._saw_output |= saw_output
            self._progress = progress


def _check_progress(kind, resource, rid, previous, saw_output, sequence):
    # ID-only SDK notifications omit the snapshot. A native resource includes
    # creation time and must carry the lifecycle envelope.
    native = _progress_has(resource, 'created_at')
    status = _field(resource, 'status')
    if (((native or _progress_has(resource, 'object')) and _field(resource, 'object') != 'response')
            or ((native or _progress_has(resource, 'output'))
                and not isinstance(_field(resource, 'output'), list))
            or any(_field(resource, k) is not None
                   for k in ('error', 'incomplete_details', 'completed_at'))):
        raise ResponseStreamProtocolError('Invalid progress response snapshot', rid)
    if native or _progress_has(resource, 'status'):
        allowed = ('queued', 'in_progress') if kind == 'response.created' else (kind[9:],)
        if status not in allowed:
            raise ResponseStreamProtocolError('Progress event and resource status differ', rid)
    if (saw_output or (kind == 'response.created' and previous is not None)
            or (kind == 'response.queued' and (previous not in (None, 'created', 'resumed')
                                                or sequence not in (None, 1)))
            or (kind == 'response.in_progress' and previous == 'in_progress')):
        raise ResponseStreamProtocolError('Unexpected response progress transition', rid)
    if kind == 'response.created':
        return 'starting' if status == 'in_progress' else 'created'
    return kind[9:]


class _Terminal:
    def __init__(self, response_id, cursor, can_retrieve, request, retrieval_include, mcp_approval_requests,
                 tool_history, legacy_queue=None, prompt_version=None, *, stored_stream=False):
        self.cursor = cursor
        self.can_retrieve = can_retrieve
        if cursor is not None and response_id is not None:
            cursor._check_id(response_id)
        self.response_id = cursor.response_id if cursor is not None and response_id is None else response_id
        if cursor is not None and cursor.terminal:
            raise ResponseStreamProtocolError('Event after terminal response', self.response_id)
        original = request
        request = _posted(request, self.response_id)
        self.lookup = None
        # Bind full creation bodies, including instructions-only requests
        # and requests whose input comes from the stored history.
        complete = can_retrieve and request.get('stream') is True and (
            request.get('background') is True or _creation_source(request))
        if complete:
            # The operation and tool settings are already frozen by _request_context.
            self.lookup = {k: request.get(k) for k in _GENERATION_SETTINGS}
        self.context = _request_context(request, self.response_id, cursor, tool_history,
                                        mcp_approval_requests, stored=self.lookup is not None,
                                        legacy_queue=legacy_queue, prompt_version=prompt_version)
        self.probabilities = _Probabilities.for_request(
            request if original is not None else None, retrieval_include, self.response_id,
            self.context.get('prompt_scores'))
        self.answer_format = _answer_format(request, self.response_id, prompt_version)
        self.policy = self.context['tool_policy']['review']
        self.checkpoint = cursor
        # Pending calls can switch to a private cursor. Keep the original
        # binding until the terminal and EOF have both been verified.
        self.identity = dict(cursor._progress_identity) if cursor is not None else {}
        self.progress = cursor._progress if cursor is not None else None
        _check_queue(self.progress, self.context['operation'].get('background'), self.response_id)
        self.saw_output = cursor.saw_output if cursor is not None else False
        # A verified progress-only prefix skipped no output. A numeric-only
        # position has no event history and can start inside an output item.
        suffix = self.saw_output or self.progress == 'resumed'
        # A foreground GET can stream a journal even if the POST returned JSON.
        streaming = stored_stream or request.get('stream') is True
        self.messages = (_Messages(suffix, self.probabilities, self.probabilities.include, retrieval_include)
                         if streaming else _ProjectedAnnotations(suffix))
        self.speech = _Speech(suffix, requested=self.context['operation'].get('q4t_audio'),
                               streaming=streaming)
        self.calls = _calls_for(request, suffix, self.response_id, mcp_approval_requests, tool_history,
                                _tool_projection(retrieval_include, self.probabilities), prompt_version)
        _check_response_origin(self.response_id, self.context, self.response_id, identity=self.identity)
        self.calls.catalog.approvals.check_local(self.response_id)
        # An explicit target guides validation and fallback reads. Only
        # a checked event may publish it to an initially empty cursor.
        # Even a prompt-only request with auto selection must prove every
        # dispatched item on a full GET. A terminal projection cannot do so.
        if cursor is not None and cursor._replay_check is not None:
            self.calls.plain = False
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
        if not kind.startswith('response.'):
            raise ResponseStreamProtocolError('Unexpected response event type', self.response_id)
        numbered = _progress_has(event, 'sequence_number')
        if self.progress is None and numbered and self.cursor is None:
            # Apply the same sequence checks when no public checkpoint is requested.
            self.cursor = ResponseStreamCursor()
        if self.progress is None and self.cursor is not None and kind not in _TERMINALS:
            if kind != 'response.created' and (self.response_id is None
                    or kind in ('response.queued', 'response.in_progress')):
                raise ResponseStreamProtocolError('Missing initial response.created', self.response_id)
        lifecycle = kind in _TERMINALS or kind in ('response.created', 'response.queued', 'response.in_progress')
        if lifecycle:
            resource = _field(event, 'response')
            identifier = _field(resource, 'id')
            if not isinstance(identifier, str) or not identifier:
                raise ResponseStreamProtocolError('Response event has no resource ID', self.response_id)
            if self.response_id is not None and identifier != self.response_id:
                raise ResponseStreamProtocolError('Response ID changed in stream', self.response_id)
            _check_response_origin(identifier, self.context, self.response_id, resource=resource,
                                   origins=self.calls.catalog.origins, snapshot=kind not in _TERMINALS)
        pending = False
        if self.messages is not None:
            # Retain explicit phases even in projected streams without a request.
            if kind in ('response.output_item.added', 'response.output_item.done', 'response.compaction.compacting'):
                pending |= self.messages.remember_output(
                    _field(event, 'output_index'), _field(event, 'item'), self.response_id, event,
                    self.calls.projection)
            elif kind in ('response.created', 'response.queued', 'response.in_progress'):
                snapshot = _field(event, 'response')
                output = _field(snapshot, 'output')
                if isinstance(output, list):
                    for index, item in enumerate(output):
                        pending |= self.messages.remember_phase(index, item, _field(snapshot, 'id'))
        if self.calls is not None:
            pending |= self.calls.accept(kind, event, self.response_id)
        if self.messages is not None:
            pending |= self.messages.accept(kind, event, self.response_id)
        self.speech.accept(kind, event, self.response_id)
        if self.speech.requested or self.speech.phase:
            pending |= kind.startswith('response.audio.') or kind in (
                'response.output_text.done', 'response.refusal.done')
        if pending and self.cursor is not None and self.cursor is self.checkpoint:
            # Hold the public position before any unverified output.
            self.cursor = ResponseStreamCursor(self.cursor.response_id,
                self.cursor.sequence_number, saw_output=self.cursor.saw_output)
        if (kind.endswith('.delta') or kind.startswith('response.output_item.')
                or _field(event, 'output_index') is not None):
            self.saw_output = True
        if lifecycle:
            self.response_id = identifier
            if self.cursor is None and _progress_has(resource, 'created_at'):
                raise ResponseStreamProtocolError('Missing response event sequence', identifier)
            if kind not in _TERMINALS:
                self.progress = _check_progress(kind, resource, identifier, self.progress,
                                                self.saw_output, _field(event, 'sequence_number'))
                _check_queue(self.progress, self.context['operation'].get('background'), identifier)
                _check_context(resource, identifier, self.context, snapshot=True)
                _check_usage(resource, identifier)
                _bind_response_identity(self.identity, resource, identifier, partial=True)
                if self.probabilities is not None and _progress_has(resource, 'top_logprobs'):
                    self.probabilities.check_top(resource, identifier)
            if kind in _TERMINALS:
                if _field(resource, 'status') != _TERMINALS[kind]:
                    raise ResponseStreamProtocolError(
                        'Terminal event and resource status differ', identifier)
                # Even an uncommitted terminal frame can bind the public ID.
                # Check before recording it in case the transport fails next.
                _check_operation(resource, self.context['operation'], identifier)
                _check_tool_policy(resource, identifier, self.context['tool_policy'])
                _check_native_defaults(resource, self.context.get('native_defaults', {}), identifier)
                _check_usage(resource, identifier)
                _bind_output_limit(self.identity, resource, identifier, not _has_field(resource, 'object'),
                                   self.context.get('generation', {}).get('max_output_tokens'))
                if 'prompt_scores' in self.context:
                    _match_prompt(self.context['prompt'], _prompt_signature(
                        _field(resource, 'prompt'), identifier, resolved=True), identifier)
                    _check_prompt_top(resource, self.context['prompt_scores'], identifier)
                self.response = resource
            elif (_field(resource, 'output') or _field(resource, 'q4t_audio') is not None
                  or _wire_text(resource)):
                self.saw_output = True
        if numbered != (self.cursor is not None):
            raise ResponseStreamProtocolError('Inconsistent response event numbering', self.response_id)
        if self.progress is None:
            self.progress = 'projected'
        if self.cursor is not None:
            sequence = _field(event, 'sequence_number')
            self.cursor._record(self.response_id, sequence, commit=self.response is None,
                                progress=self.progress, saw_output=self.saw_output)
            # Pending output can switch to a private cursor. Keep the original
            # replay constraints through that switch and through terminal EOF.
            if self.checkpoint is not None and self.checkpoint._replay_check is not None:
                self.checkpoint._replay_check(sequence, kind, self.progress, self.saw_output,
                                              self.response)
            if self.response is not None:
                self.terminal_sequence = sequence
            else:
                self.cursor._prompt = self.context.get('prompt', ...)
                self.cursor._text = self.context.get('text')
                self.cursor._tool_pin = self.context['tool_policy']['pin']
                self.cursor._prompt_tools = dict(self.context['tool_policy']['prompt_tools'] or {})
                self.cursor._progress_identity = dict(self.identity)

    def verify(self, resource, *, stored):
        # Both Python SDK styles return a synchronous parse() on their
        # with_raw_response wrapper. Inspect that same GET before parsing.
        # Never treat extra JSON fields on a typed resource as methods.
        if (stored and not isinstance(resource, Mapping)
                and callable(getattr(type(resource), 'parse', None)) and hasattr(resource, 'http_response')):
            if iscoroutinefunction(resource.parse):
                raise ResponseStreamProtocolError('Expected a buffered SDK lookup', self.response_id)
            policy = self.context['tool_policy']
            searches = policy['searches'] if policy['client_tools'] is not None else None
            resource = _checked_recovery_json(resource, self.response_id, searches)
        # Untagged notifications may omit fields but must not contradict
        # prior observations, even if the stream has no numeric cursor.
        partial = not stored and not _has_field(resource, 'object')
        _bind_response_identity(self.identity, resource, self.response_id, partial=partial)
        if stored and self.lookup is not None:
            _check_recovery_binding(resource, self.lookup, self.response_id, self.context)
        verified = _verify_terminal(resource, self.response_id, self.policy, self.saw_output,
                                    self.speech, self.calls, self.messages, stored=stored,
                                    context=self.context, answer_format=self.answer_format,
                                    probabilities=self.probabilities)
        # A verified GET can establish the limit, but has no SSE position.
        if stored and self.checkpoint is not None and self.checkpoint.response_id == self.response_id:
            _bind_output_limit(self.checkpoint._progress_identity, self.identity, self.response_id, False)
        return verified

    def finish(self):
        if self.response is None:
            if self.can_retrieve and isinstance(self.response_id, str) and self.response_id:
                return None
            raise ResponseStreamProtocolError(
                'Stream ended before a terminal response', self.response_id)
        # A rejected receipt must leave the terminal eligible for replay.
        self.verify(self.response, stored=False)
        if self.cursor is not None:
            self.cursor._record(self.response_id, self.terminal_sequence, commit=True, progress='terminal')
            self.cursor._progress_identity = dict(self.identity)
            self.cursor._prompt = self.context['prompt']
            self.cursor._text = self.context.get('text')
            self.cursor._tool_pin = self.context['tool_policy']['pin']
            self.cursor._prompt_tools = dict(self.context['tool_policy']['prompt_tools'] or {})
            if self.checkpoint is not None and self.cursor is not self.checkpoint:
                self.checkpoint._bind(self.cursor.response_id)
                self.checkpoint._sequence_number = self.cursor.sequence_number
                self.checkpoint._saw_output = self.cursor.saw_output
                self.checkpoint._progress = self.cursor._progress
                self.checkpoint._prompt = self.cursor._prompt
                self.checkpoint._text = self.cursor._text
                self.checkpoint._tool_pin = self.cursor._tool_pin
                self.checkpoint._prompt_tools = self.cursor._prompt_tools
                self.checkpoint._progress_identity = self.cursor._progress_identity
        return self.response


def read_response_terminal(events, *, response_id=None, cursor=None, retrieve_stored=None,
                           request=None, retrieval_include=None, mcp_approval_requests=None, tool_history=None,
                           legacy_queue=None, prompt_version=None):
    """Pass the original request with stream=True to check message and reasoning events."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request, retrieval_include,
                         mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)
    for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return terminal.verify(retrieve_stored(terminal.response_id), stored=True)
    return resource


async def read_response_terminal_async(events, *, response_id=None, cursor=None, retrieve_stored=None,
                                       request=None, retrieval_include=None, mcp_approval_requests=None, tool_history=None,
                                       legacy_queue=None, prompt_version=None):
    """As read_response_terminal, awaiting the optional lookup once on clean exhaustion."""
    terminal = _Terminal(response_id, cursor, retrieve_stored is not None, request, retrieval_include,
                         mcp_approval_requests, tool_history, legacy_queue=legacy_queue, prompt_version=prompt_version)
    async for event in events:
        terminal.accept(event)
    resource = terminal.finish()
    if resource is None:
        return terminal.verify(await retrieve_stored(terminal.response_id), stored=True)
    return resource


_POLL_DIGESTS = (*_RESPONSE_IDENTITY, 'turns')


def _poll_key(key):
    # Node sorts names by UTF-16, then JSON.stringify enumerates array
    # indices first. "01" and 2**32 - 1 are ordinary property names.
    if not isinstance(key, str):
        raise ValueError
    if re.fullmatch(r'0|[1-9][0-9]{0,9}', key) and int(key) < 2**32 - 1:
        return 0, int(key)
    return 1, key.encode('utf-16-be')


def _poll_json(value, encoder, *, history=False, root=True):
    """Match Node's sorted JSON for rp1 without changing existing SSE pins."""
    if isinstance(value, Mapping):
        yield '{'
        for i, key in enumerate(sorted(value, key=_poll_key)):
            if i:
                yield ','
            yield encoder.encode(key)
            yield ':'
            local = history or (root and key == 'history')
            yield from _poll_json(value[key], encoder, history=local, root=False)
        yield '}'
    elif isinstance(value, (list, tuple)):
        yield '['
        for i, item in enumerate(value):
            if i:
                yield ','
            yield from _poll_json(item, encoder, history=history, root=False)
        yield ']'
    elif type(value) is float or (history and type(value) is Decimal):
        number = float(value)
        if type(value) is Decimal and Decimal(str(number)) != value:
            # The local page reader retained more than a double can carry.
            yield from _history_json(value, encoder)
            return
        if not math.isfinite(number):
            raise ValueError
        # Use the shortest round-tripping digits. JS uses fixed notation
        # for [1e-6, 1e21) and never pads the exponent or writes -0.
        if number == 0:
            yield '0'
        elif 1e-6 <= abs(number) < 1e21:
            yield format(Decimal(str(number)), 'f').removesuffix('.0')
        else:
            yield str(number).replace('e-0', 'e-')
    elif value is None or isinstance(value, (str, int)):
        yield encoder.encode(value)
    else:
        yield from _poll_json(encoder.default(value), encoder, history=history, root=False)


def _poll_pin(original, rid, history, approvals, legacy_queue, prompt_version):
    # Bind local evidence separately from the original stored JSON body.
    values = {'request': original} if original else {}
    values['prompt_scores'] = [legacy_queue, prompt_version]
    if history is not None:
        values['history'] = history
    if approvals is not None:
        values['proposals'] = approvals
    return _tool_digest(values, rid, chunks=_poll_json)


class ResponsePending(RuntimeError):
    """A pending JSON lookup. Pass this verified notice to the next SDK operation."""

    __slots__ = ('_receipt',)

    def __init__(self, response_id, status):
        self.response_id = response_id
        self.status = status
        self._receipt = None
        super().__init__('Stored response is ' + status)

    def _verified(self):
        if self._receipt is None or self._receipt[:2] != (self.response_id, self.status):
            raise ValueError('Expected a verified pending Response')
        return self._receipt

    def checkpoint(self, *, key, scope):
        """Save the last verified JSON observation, never a stream position."""
        rid, status, selectors, pin, entries = self._verified()
        identity = dict(entries)
        image = {None: '-', 'enabled': 'e', 'disabled': 'd'}[identity.get('image')]
        flags = ('q' if status == 'queued' else 'i') + selectors + image
        body = '.'.join(['q4t_rp1', flags, pin.hex(), str(identity.get('max_output_tokens', '-')),
                         *(identity[k].hex() if k in identity else '-' for k in _POLL_DIGESTS)])
        return body + '.' + _checkpoint_mac(key, scope, rid, body)

    @classmethod
    def from_checkpoint(cls, token, *, response_id, key, scope):
        """Restore with the original tenant, operation scope, key and response ID."""
        _require_stored_id(response_id)
        invalid = ValueError('Invalid pending Response checkpoint')
        if not isinstance(token, str) or len(token) > 512 or not token.isascii():
            raise invalid
        body, _, tag = token.rpartition('.')
        if not hmac.compare_digest(tag, _checkpoint_mac(key, scope, response_id, body)):
            raise invalid
        fields = body.split('.')
        if len(fields) != 9 or fields[0] != 'q4t_rp1':
            raise invalid
        _, flags, pin, limit, *digests = fields
        if (not re.fullmatch('[qi][01]{2}[ed-]', flags) or not re.fullmatch('[0-9a-f]{64}', pin)
                or any(v != '-' and not re.fullmatch('[0-9a-f]{64}', v) for v in digests)
                or limit != '-' and (not re.fullmatch('[1-9][0-9]{0,9}', limit) or int(limit) >= 2**31)):
            raise invalid
        identity = {k: bytes.fromhex(v) for k, v in zip(_POLL_DIGESTS, digests) if v != '-'}
        if limit != '-':
            identity['max_output_tokens'] = int(limit)
        if flags[3] != '-':
            identity['image'] = 'enabled' if flags[3] == 'e' else 'disabled'
        notice = cls(response_id, 'queued' if flags[0] == 'q' else 'in_progress')
        notice._receipt = (response_id, notice.status, flags[1:3], bytes.fromhex(pin), tuple(identity.items()))
        return notice


def _poll_binding(checks, beta, multi_agent, pending, cursor=None):
    # Validate before the SDK can send a lookup or a cancellation. Never
    # attach a JSON status or sequence to an SSE cursor.
    rid = checks['response_id']
    if type(beta) is not bool or type(multi_agent) is not bool:
        raise ResponseStreamProtocolError('Invalid stored response selectors', rid)
    selectors = str(int(beta)) + str(int(multi_agent))
    if pending is None:
        return selectors, {}, None
    invalid = ResponseStreamProtocolError('Pending receipt differs from original operation', rid)
    if type(pending) is not ResponsePending:
        raise invalid
    try:
        target, status, flags, pin, entries = pending._verified()
    except ValueError:
        raise invalid from None
    if (rid != target or selectors != flags
            or pin != _poll_pin(checks['request'], rid, checks['tool_history'],
                                checks['mcp_approval_requests'], checks['legacy_queue'], checks['prompt_version'])):
        raise invalid
    identity = dict(entries)
    if cursor is not None and any(k in identity and identity[k] != v
                                  for k, v in cursor._progress_identity.items()):
        raise invalid
    return selectors, identity, status


def _stored_request(request, response_id):
    if (not isinstance(request, Mapping) or request.get('store') is not None
            and request['store'] is not True
            or request.get('stream') is not None and type(request['stream']) is not bool
            or _LOCAL_HISTORY_KEYS & request.keys()
            or {'beta', 'betas', 'q4t_replay_only', 'extra_body', 'extra_headers', 'extra_query'} & request.keys()):
        raise ResponseStreamProtocolError('Expected the original stored JSON body', response_id)
    _create_controls(request, response_id, True)
    _operation_text(request, response_id, True)
    _image_selection(request, response_id, True, None)
    _inference_settings(request, response_id)
    _tool_settings(request, response_id, stored=True)
    return deepcopy(dict(request))


def _require_stored_id(response_id):
    if not isinstance(response_id, str) or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', response_id):
        raise ResponseStreamProtocolError('Expected a stored response ID', None)


def _recovery_options(request, key, capabilities, multi_agent, response_id):
    if response_id is not None:
        _require_stored_id(response_id)
    receipt = _field(_field(capabilities, 'responses'), 'creation_receipt')
    if (_field(receipt, 'header') != 'Idempotency-Key'
            or _field(receipt, 'requires_store') is not True
            or _field(receipt, 'lookup_field') != 'q4t_replay_only'
            or _field(receipt, 'lookup_value') is not True
            or _field(receipt, 'recovery') != 'retrieve_original_resource_or_stream'
            or _field(receipt, 'missing_receipt') != 'stored_write_outcome_unknown'):
        raise ResponseStreamProtocolError('Stored Response lookup is unavailable', response_id)
    if (not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key)
            or type(multi_agent) is not bool):
        raise ResponseStreamProtocolError('Invalid lookup key or selector', response_id)
    headers = {'Idempotency-Key': key}
    if multi_agent:
        headers['OpenAI-Beta'] = 'responses_multi_agent=v1'
    # Never unpack wire fields as SDK options. Even an older SDK must send
    # the native marker. Omitted fields must stay omitted for the digest.
    original = _stored_request(request, response_id)
    options = dict(extra_headers=headers, extra_body=dict(original, q4t_replay_only=True))
    if 'stream' in original:
        options['stream'] = original['stream']
    return original, options


def _check_recovery_binding(resource, original, response_id, context=None, *, legacy_queue=None):
    # A lookup may be the first time the application sees the ID. Bind the
    # native snapshots to the original operation before returning a polling ID.
    settings = (context['operation'] if context is not None
                else _operation_settings(original, response_id, stored=True))
    _check_operation(resource, settings, response_id, stored=True)
    if context is None:
        tools = _tool_settings(original, response_id, stored=True)
        _check_native_defaults(resource, _native_defaults(original, response_id, legacy_queue), response_id)
    else:
        tools = context['tool_policy']
    _check_tool_settings(resource, response_id, tools)
    _check_generation_settings(resource, original, response_id)


def _recovery_event(event, original, response_id, records=None, legacy_queue=None):
    kind = _field(event, 'type')
    # Python SDK 2.x leaves the added annotation as an untyped dict.
    # Restore only positions checked on this record, never rounded fields
    # from a custom iterator or a different event.
    if (kind == 'response.output_text.annotation.added' and records is not None and
            records.annotation_positions and records.last == _field(event, 'sequence_number')):
        ref = _field(event, 'annotation')
        if isinstance(ref, dict):
            changes = {k: n for k, n in records.annotation_positions
                       if type(ref.get(k)) is float and ref[k] == n}
            if changes:
                fixed = {**ref, **changes}
                if isinstance(event, Mapping):
                    event = {**event, 'annotation': fixed}
                else:
                    event = copy(event)
                    event.annotation = fixed
    terminal = isinstance(kind, str) and kind in _TERMINALS
    if terminal or kind in ('response.created', 'response.queued', 'response.in_progress'):
        # Validate the stored snapshot before the reader commits a terminal cursor.
        resource = _field(event, 'response')
        rid = _field(resource, 'id')
        if (not isinstance(rid, str) or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', rid)
                or terminal and _field(resource, 'object') != 'response'):
            raise ResponseStreamProtocolError('Invalid stored Response identity', response_id)
        _check_queue(kind[9:], original.get('background') is True, response_id)
        _check_recovery_binding(resource, original, response_id, legacy_queue=legacy_queue)
    return event


def _local_response_calls(original, response_id, tool_history, approvals, prompt_version,
                          retrieval_include=None):
    """Validate the terminal reader's local inputs even without a terminal."""
    # _request_context checks the effective options for registered prompts.
    if prompt_version is None:
        _score_options(original, response_id)
    _answer_format(original, response_id, prompt_version)
    _review_policy(original, response_id)
    calls = _calls_for(original, response_id=response_id, tool_history=tool_history,
                       mcp_approval_requests=approvals,
                       projection=frozenset(retrieval_include) if retrieval_include is not None else None,
                       prompt_version=prompt_version)
    calls.catalog.approvals.check_local(response_id)
    return calls


def _checked_recovery(resource, checks, poll=None):
    return _recovered(resource, checks['request'], checks['response_id'], checks['legacy_queue'],
                      tool_history=checks['tool_history'], approvals=checks['mcp_approval_requests'],
                      retrieval_include=checks.get('retrieval_include'),
                      prompt_version=checks['prompt_version'], poll=poll)


def _recovered(resource, original, response_id, legacy_queue=None, *, prompt_version=None,
               tool_history=None, approvals=None, retrieval_include=None, poll=None):
    """Shared by the SDK helpers and the project receipt bridge."""
    rid = _field(resource, 'id')
    if (not isinstance(rid, str) or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,123}', rid)
            or response_id is not None and rid != response_id
            or _field(resource, 'object') != 'response'):
        raise ResponseStreamProtocolError('Invalid stored Response identity', response_id)
    if rid == original.get('previous_response_id'):
        raise ResponseStreamProtocolError('Stored response reuses its previous response ID', response_id)
    _check_recovery_binding(resource, original, response_id, legacy_queue=legacy_queue)
    pending = _field(resource, 'status') in ('queued', 'in_progress')
    if poll is not None:
        selectors, identity, previous = poll
        if previous == 'in_progress' and _field(resource, 'status') == 'queued':
            raise ResponseStreamProtocolError('Pending response returned to queue', response_id)
        if pending or previous:
            _bind_response_identity(identity, resource, response_id, partial=pending)
    if pending or prompt_version is not None:
        # A lookup without a known ID must not expose the returned ID until
        # the prompt, its effective budget and the original operation match.
        context = _request_context(original, response_id, history=tool_history, proposals=approvals,
                                   legacy_queue=legacy_queue, prompt_version=prompt_version)
        if not pending:
            _match_prompt(context['prompt'], _prompt_signature(_field(resource, 'prompt'), response_id,
                                                               resolved=True), response_id)
            _check_prompt_top(resource, context['prompt_scores'], response_id)
    if pending:
        _check_progress('response.created', resource, response_id, None, False, None)
        # A replay-only lookup can be our first sight of the ID. Keep all
        # errors bound to the caller's known ID until the ledger agrees.
        calls = _local_response_calls(original, response_id, tool_history, approvals, prompt_version,
                                      retrieval_include)
        if rid in calls.catalog.origins:
            raise ResponseStreamProtocolError('Pending response reuses an earlier response ID', response_id)
        _check_context(resource, response_id, context, history=calls.catalog.prior_owners)
        _check_usage(resource, response_id)
        calls.catalog.check_result_sources(resource, response_id, calls.projection)
        calls.restrict_prompt(resource, context['tool_policy'], response_id)
        calls.verify(resource, response_id, stored=True)
        notice = ResponsePending(rid, _field(resource, 'status'))
        if poll is not None:
            pin = _poll_pin(original, response_id, tool_history, approvals, legacy_queue, prompt_version)
            notice._receipt = (rid, notice.status, selectors, pin, tuple(identity.items()))
        raise notice
    return resource


def _recovery_headers(wire, rid, expected):
    invalid = ResponseStreamProtocolError('Invalid recovery HTTP response', rid)
    if wire is None or wire.status_code != 200:
        raise invalid
    h = wire.headers
    media = h.get('content-type', '')
    if ('content-range' in h or ',' in media
            or media.partition(';')[0].strip().lower() != expected):
        raise invalid
    length = h.get('content-length')
    transfer = h.get('transfer-encoding')
    if transfer is not None and (length is not None or transfer.strip().lower() != 'chunked'):
        raise invalid
    coding = [part.strip().lower() for part in h.get('content-encoding', 'identity').split(',')]
    if any(k not in ('gzip', 'x-gzip', 'br', 'deflate', 'zstd', 'identity') for k in coding):
        raise invalid
    if length is not None:
        value = length.strip(' \t')
        if (not re.fullmatch('[0-9]+', value)
                or not value.lstrip('0')
                or (expected == 'application/json' and all(k == 'identity' for k in coding)
                    and value.lstrip('0') != str(len(wire.content)))):
            raise invalid


# Match the application envelope size, not the smaller embedded tool/schema
# budget. Limit each event independently, including an unterminated event.
_RECOVERY_EVENT_BYTES = 96 << 20
_SSE_NEWLINE = re.compile(rb'\r\n?|\n')
_RECOVERY_DONE = object()


def _stream_diagnostic(value):
    return (isinstance(value, dict) and isinstance(value.get('message'), str)
            and all(value.get(k) is None or isinstance(value[k], str) for k in ('code', 'param')))


def _check_event_record(record, rid, searches=None, position=None):
    invalid = ResponseStreamProtocolError('Invalid recovery event', rid)
    try:
        text = record.decode('utf-8')
    except UnicodeError:
        raise invalid from None
    name, data = None, []
    for match in re.finditer(r'[^\n]+', text):
        line = match.group()
        if line.startswith('\ufeff'):
            raise invalid
        field, _, value = line.partition(':')
        if field == 'data':
            data.append(value.removeprefix(' '))
        elif field == 'event':
            if name is not None:
                raise invalid
            name = value.removeprefix(' ')
    if not data:
        if name is not None:
            raise invalid
        return None  # A heartbeat or a control-only block.
    payload = '\n'.join(data)
    if payload == '[DONE]':
        if name not in (None, '', 'message'):
            raise invalid
        return _RECOVERY_DONE
    else:
        obj = _receipt_json(payload, rid, 'recovery event', dict, string_bytes=_RECOVERY_EVENT_BYTES, wire=True)
        annotation_positions = _wire_event_positions(obj, rid)
        _check_wire_declarations(obj.get('response'), rid, obj.get('item'))
        _check_wire_searches(obj.get('response'), rid, searches)
        _check_search_numbers(obj.get('item'), rid)
        # SDKs also raise for a nested error on unnamed or message frames.
        # Keep the legacy envelope distinct from typed Responses events.
        nested = obj.get('error') is not None
        if nested:
            if (name not in (None, '', 'message', 'error') or not _stream_diagnostic(obj['error'])
                    or any(k in obj for k in ('type', 'message', 'code', 'param'))):
                raise invalid
        elif name not in (None, '', 'message') and name != obj.get('type'):
            raise invalid
        n = obj.get('sequence_number')
        if 'sequence_number' in obj:
            if (type(n) not in (int, Decimal) or n < 0 or n > (1 << 53) - 1
                    or isinstance(n, Decimal) and n != n.to_integral_value()):
                raise invalid
        # A subscriber fault can report the last delivered position. A
        # producer fault uses the next one. Neither commits a cursor.
        if obj.get('type') == 'error':
            if (not _stream_diagnostic(obj) or n is None
                    or position is not None and n not in (position.last, position.last + 1)):
                raise invalid
        elif position is not None and n is not None:
            position.last = int(n)
        if position is not None:
            position.annotation_positions = annotation_positions if n is not None else ()
    # The SDK must see exactly these fields. Do not give an ignored line
    # another chance to become a data field in a different line decoder.
    header = '' if name is None else 'event: ' + name + '\n'
    return (header + 'data: ' + '\ndata: '.join(data) + '\n\n').encode()


class _RecoveryRecords:
    """Offer one verified event at a time to the SDK, even within a chunk."""

    def __init__(self, rid, searches=None, after=None):
        self.rid = rid
        self.searches = searches
        self.last = -1 if after is None else after
        self.annotation_positions = ()
        self.buffer = bytearray()
        self.after_cr = False
        self.first = True
        self.ended = False

    def feed(self, chunk):
        if not chunk:
            return
        pos = int(self.after_cr and chunk.startswith(b'\n'))
        self.after_cr = chunk.endswith(b'\r')
        for line in _SSE_NEWLINE.finditer(chunk, pos):
            if len(self.buffer) + line.start() - pos + 1 > _RECOVERY_EVENT_BYTES:
                raise ResponseStreamProtocolError('Oversized recovery event', self.rid)
            self.buffer.extend(chunk[pos:line.start()])
            pos = line.end()
            if self.first:
                self.first = False
                if self.buffer.startswith(b'\xef\xbb\xbf'):
                    del self.buffer[:3]
            if not self.buffer:
                continue
            complete = self.buffer[-1] == 10
            self.buffer.append(10)
            if complete:
                record, self.buffer = self.buffer, bytearray()
                checked = _check_event_record(record, self.rid, self.searches, self)
                if checked is None:
                    continue
                if self.ended:
                    raise ResponseStreamProtocolError('Event after SSE end marker', self.rid)
                if checked is _RECOVERY_DONE:
                    # SDKs may stop reading at [DONE]. Keep pulling through EOF
                    # so an error cannot be mistaken for a clean terminal.
                    self.ended = True
                else:
                    yield checked
        if len(self.buffer) + len(chunk) - pos > _RECOVERY_EVENT_BYTES:
            raise ResponseStreamProtocolError('Oversized recovery event', self.rid)
        self.buffer.extend(chunk[pos:])

    def finish(self):
        # A complete comment/retry line can end the transport without an
        # extra blank line. Data still requires the full frame terminator.
        if self.buffer and (not self.buffer.endswith(b'\n')
                            or _check_event_record(self.buffer, self.rid) is not None):
            raise ResponseStreamProtocolError('Incomplete recovery event', self.rid)


class _RecoveryDecoder:
    """Keep SDK typing, error handling and transport ownership unchanged."""

    def __init__(self, decoder, rid, searches, after):
        self.decoder = decoder
        self.records = _RecoveryRecords(rid, searches, after)

    def iter_bytes(self, chunks):
        def checked():
            for chunk in chunks:
                yield from self.records.feed(chunk)
            self.records.finish()
        return self.decoder.iter_bytes(checked())

    def aiter_bytes(self, chunks):
        async def checked():
            async for chunk in chunks:
                for record in self.records.feed(chunk):
                    yield record
            self.records.finish()
        return self.decoder.aiter_bytes(checked())


def _check_recovery_stream(events, rid, original=None, after=None):
    # Custom event iterators may have no transport. Official SDK streams
    # expose the response as soon as the context manager has been entered.
    wire = getattr(events, 'response', None)
    if wire is not None:
        _recovery_headers(wire, rid, 'text/event-stream')
        decoder = getattr(events, '_decoder', None)
        if decoder is not None and not isinstance(decoder, _RecoveryDecoder):
            events._decoder = _RecoveryDecoder(decoder, rid, _requested_searches(original, rid), after)
        elif decoder is None and hasattr(wire, 'iter_bytes'):
            raise ResponseStreamProtocolError('Cannot check SDK event bytes', rid)
        if isinstance(getattr(events, '_decoder', None), _RecoveryDecoder):
            return events._decoder.records


_WEB_DIMENSIONS = ('image_width', 'image_height', 'thumbnail_width', 'thumbnail_height')


def _check_web_dimensions(page, invalid):
    # A JSON integer reaches Python intact. Decimal/exponent tokens must
    # remain integers through the SDK's binary float conversion as well.
    if not isinstance(page.get('data'), list):
        return
    for item in page['data']:
        if (not isinstance(item, dict) or item.get('type') != 'web_search_call'
                or not isinstance(item.get('results'), list)):
            continue
        for image in item['results']:
            if not isinstance(image, dict):
                continue
            for key in _WEB_DIMENSIONS:
                token = image.get(key)
                if isinstance(token, Decimal):
                    number = float(token)
                    if not number.is_integer() or number != token or Decimal(str(number)) != token:
                        raise invalid


def _chat_zero_scores(source, unique, reject):
    """Retry a Decimal range error only for literal zeros in Chat scores."""
    marker = object()
    pending = 0

    def decimal(token):
        nonlocal pending
        try:
            return Decimal(token)
        except InvalidOperation:
            if len(token) > 16384 or not re.fullmatch(r'-?0(?:\.0+)?[eE][+-]?\d+', token):
                raise
            pending += 1
            return marker

    def rows(value):
        return value if isinstance(value, list) else ()

    def resolve(row):
        nonlocal pending
        if isinstance(row, dict) and row.get('logprob') is marker:
            row['logprob'] = Decimal(0)
            pending -= 1

    checked = json.loads(source, object_pairs_hook=unique, parse_constant=reject, parse_float=decimal)
    if not isinstance(checked, dict) or checked.get('object') != 'chat.completion':
        raise InvalidOperation
    for choice in rows(checked.get('choices')):
        for key in ('content', 'refusal'):
            for row in rows(_field(_field(choice, 'logprobs'), key)):
                resolve(row)
                for alt in rows(_field(row, 'top_logprobs')):
                    resolve(alt)
    if pending:
        raise InvalidOperation
    return checked


def _checked_recovery_json(response, rid, searches=None, *, write_receipt=False):
    # Inspect the bytes before the SDK collapses repeated members. Parse
    # through the SDK afterwards to retain resource types and request IDs.
    invalid = ResponseStreamProtocolError('Invalid recovery JSON response', rid)
    wire = getattr(response, 'http_response', None)
    _recovery_headers(wire, rid, 'application/json')
    data = wire.content

    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise invalid
        return result

    def reject(_):
        raise invalid

    try:
        source = data.decode('utf-8')
        try:
            checked = json.loads(source, object_pairs_hook=unique, parse_constant=reject, parse_float=Decimal)
        except InvalidOperation:
            if not write_receipt:
                raise
            checked = _chat_zero_scores(source, unique, reject)
        if not isinstance(checked, dict):
            raise invalid
        if rid is None:
            _check_web_dimensions(checked, invalid)
    except (ValueError, RecursionError, InvalidOperation, OverflowError):
        raise invalid from None
    _check_wire_declarations(checked, rid, write_receipt=write_receipt, raw=data)
    _check_wire_searches(checked, rid, searches)
    # The SDK compares the media token literally when cast_to is object.
    # Normalize only for parsing, leaving the original response intact.
    media = wire.headers['content-type']
    if media.partition(';')[0] == 'application/json':
        return response.parse()
    try:
        wire.headers['content-type'] = 'application/json' + media[len(media.partition(';')[0]):]
        return response.parse()
    finally:
        wire.headers['content-type'] = media


async def _await_recovery_json(request, rid, searches, write_receipt):
    return _checked_recovery_json(await request, rid, searches, write_receipt=write_receipt)


def _guard_operation_headers(client, response_id=None):
    """Guard a private SDK copy, including changes during async credential resolution."""
    def reject_defaults():
        for headers in (getattr(client, '_custom_headers', None),
                        getattr(client, '_q4t_adapter_headers', None),
                        getattr(getattr(client, '_client', None), 'headers', None)):
            if hasattr(type(headers), 'keys') and any(
                    k.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                  b'idempotency-key', b'x-stainless-retry-count') for k in headers.keys()):
                raise ResponseStreamProtocolError('Remove default operation headers before writing', response_id)

    reject_defaults()
    build = getattr(client, '_build_request', None)
    if callable(build):
        def checked(options, *args, **kwargs):
            request = build(options, *args, **kwargs)
            reject_defaults()
            # Compare the assembled wire with this operation, never a global key.
            headers = getattr(options, 'headers', None) or {}
            keys = [v.decode('ascii') if isinstance(v, bytes) else v for k, v in headers.items()
                    if k.lower() in ('idempotency-key', b'idempotency-key')]
            if (len(keys) > 1 or request.headers.get_list('idempotency-key') != keys
                    or request.headers.get_list('x-stainless-retry-count') != ['0']):
                raise ResponseStreamProtocolError('Unexpected SDK operation headers', response_id)
            return request

        client._build_request = checked
    return client


# The SDK can share an HTTP client across requests. Its default parameters
# may change and revert inside build_request. Compare the assembled query
# against the operation itself, keeping repeated values in their original order.
def _operation_query(client, options):
    query = urlsplit(str(getattr(options, 'url', ''))).query
    params = getattr(options, 'params', None)
    if not params:
        # A receipt can bind the exact spelling of the embedded query.
        return query
    from openai import Omit
    fields = {k: v for k, v in params.items() if not isinstance(v, Omit)}
    expected = parse_qs(query, keep_blank_values=True)
    expected.update(parse_qs(client.qs.stringify(fields), keep_blank_values=True))
    return expected


def _transport_headers(client):
    headers = getattr(getattr(client, '_client', None), 'headers', None)
    raw = getattr(headers, 'raw', None)
    return tuple(raw) if isinstance(raw, (list, tuple)) else None


def _pin_operation_defaults(client, scoped, response_id):
    # Independently packaged readers cannot import the write helper. Preserve
    # absent defaults too: SDK constructors can read the environment again.
    for name in ('project', 'organization'):
        if hasattr(client, name):
            setattr(scoped, name, getattr(client, name))
    headers = getattr(client, '_custom_headers', None)
    copied = getattr(scoped, '_custom_headers', None)
    if hasattr(type(headers), 'keys'):
        # Reject selectors introduced while copying before restoring the
        # original headers. Existing defaults still use the operation guards.
        if hasattr(type(copied), 'keys'):
            for key in copied.keys():
                if key in headers:
                    continue
                if key.lower() in ('idempotency-key', 'x-stainless-retry-count',
                                    b'idempotency-key', b'x-stainless-retry-count'):
                    raise ResponseStreamProtocolError(
                        'Remove default operation headers before writing', response_id)
                if key.lower() in ('openai-beta', b'openai-beta'):
                    raise ResponseStreamProtocolError(
                        'Unexpected OpenAI-Beta on SDK copy', response_id)
        scoped._custom_headers = dict(headers)
    elif hasattr(type(copied), 'keys'):
        # A wrapper may expose SDK defaults only on its request copy. Take
        # the first visible snapshot, but keep checking the original mapping
        # for operation controls added during credential resolution.
        scoped._custom_headers = dict(copied)
        scoped._q4t_adapter_headers = copied
    prior = getattr(client, '_q4t_operation_headers', None)
    scoped._q4t_operation_headers = prior if isinstance(prior, tuple) else _transport_headers(scoped)


def _recovery_client(client, response_id=None, *, check_json=False, searches=None, write_receipt=False):
    # The SDK and its HTTP client can each inject query parameters. Even
    # an empty caller query is significant for a receipt or a GET projection.
    lookup = client.with_options(max_retries=0)
    request = getattr(lookup, 'request', None)
    if lookup is client or not callable(request):
        raise ResponseStreamProtocolError('Expected a private SDK request client', response_id)
    _pin_operation_defaults(client, lookup, response_id)

    def check_defaults():
        if _transport_headers(lookup) != lookup._q4t_operation_headers:
            raise ResponseStreamProtocolError('Shared HTTP headers changed during recovery', response_id)
        base = str(getattr(lookup, 'base_url', ''))
        sdk = getattr(lookup, 'default_query', None)
        transport = getattr(getattr(lookup, '_client', None), 'params', None)
        if ('?' in base or '#' in base or
                any(isinstance(params, Mapping) and params for params in (sdk, transport))):
            raise ResponseStreamProtocolError('Unexpected SDK query on recovery request', response_id)

    check_defaults()
    # SDK retries and HTTP redirects are independent. The generated
    # Responses methods do not expose follow_redirects. Set it at the
    # common request boundary on the disposable SDK copy, never on the
    # shared HTTP client. Both sync and async clients use these options.
    # The SDK copy still shares the HTTP transport. A key provider can
    # change its defaults between preflight and URL construction.
    build = getattr(lookup, '_build_request', None)
    if callable(build):
        def checked(*args, **kwargs):
            check_defaults()
            expected = _operation_query(lookup, args[0] if args else kwargs.get('options'))
            result = build(*args, **kwargs)
            check_defaults()
            query = urlsplit(str(result.url)).query
            actual = query if isinstance(expected, str) else parse_qs(query, keep_blank_values=True)
            if actual != expected:
                raise ResponseStreamProtocolError('Unexpected SDK query on recovery request', response_id)
            return result

        lookup._build_request = checked
    # Workload identity has a separate one-time 401 replay in supported
    # SDKs. Keep authentication but consume that retry on this copy only.
    if getattr(lookup, '_workload_identity_auth', None) is not None:
        send = getattr(lookup, '_send_with_auth_retry', None)
        if not callable(send):
            raise ResponseStreamProtocolError('Cannot disable SDK authentication replay', response_id)
        lookup._send_with_auth_retry = partial(send, retried=True)

    def send_once(cast_to, options, *args, **kwargs):
        if not hasattr(options, 'follow_redirects'):
            raise ResponseStreamProtocolError('Cannot disable SDK redirects', response_id)
        options.follow_redirects = False
        if not check_json:
            return request(cast_to, options, *args, **kwargs)
        # LegacyAPIResponse is the public raw-response form for both the
        # sync and async SDK. Apply this only to JSON requests, never SSE.
        headers = getattr(options, 'headers', None)
        values = dict(headers) if isinstance(headers, Mapping) else {}
        values['X-Stainless-Raw-Response'] = 'true'
        options.headers = values
        result = request(cast_to, options, *args, **kwargs)
        if isawaitable(result):
            return _await_recovery_json(result, response_id, searches, write_receipt)
        return _checked_recovery_json(result, response_id, searches, write_receipt=write_receipt)

    lookup.request = send_once
    if write_receipt:
        _guard_operation_headers(lookup, response_id)
    return lookup


def _requested_searches(original, rid):
    # The project lookup transport also uses these guards for endpoint
    # preflight and function-only queries without a search request.
    tools = _field(original, 'tools')
    return _indexed_declarations(tools, rid, request=True) if isinstance(tools, (list, tuple)) else None


def _explicit_response_headers(client):
    # Shipped independently in the reader and the write helper. Check both
    # sources, without changing any client defaults or request headers.
    for defaults in (getattr(client, '_custom_headers', None),
                     getattr(client, '_q4t_adapter_headers', None),
                     getattr(getattr(client, '_client', None), 'headers', None)):
        # SDK defaults also accept mapping-protocol objects such as Message.
        if hasattr(type(defaults), 'keys') and any(
                key.lower() in ('openai-beta', b'openai-beta') for key in defaults.keys()):
            return False
    return True


def _response_api(client, response_id, beta, options, original=None, *, writing=False):
    if type(beta) is not bool:
        raise ResponseStreamProtocolError('Invalid stored response selectors', response_id)
    json_reply = not options.get('stream')
    searches = _requested_searches(original, response_id) if json_reply else None
    lookup = _recovery_client(client, response_id, check_json=json_reply, searches=searches)
    if writing:
        _guard_operation_headers(lookup, response_id)
    if not _explicit_response_headers(lookup):
        raise ResponseStreamProtocolError('Remove the default OpenAI-Beta header before recovery', response_id)
    # Credentials may be resolved asynchronously. Check the merged HTTP
    # request on the private copy after the SDK has awaited its provider.
    build = getattr(lookup, '_build_request', None)
    if callable(build):
        expected = ['responses_multi_agent=v1'] if 'OpenAI-Beta' in options.get('extra_headers', {}) else []

        def checked(*args, **kwargs):
            request = build(*args, **kwargs)
            if request.headers.get_list('openai-beta') != expected:
                raise ResponseStreamProtocolError('Unexpected OpenAI-Beta on recovery request', response_id)
            return request

        lookup._build_request = checked
    if beta:
        named = getattr(getattr(lookup, 'beta', None), 'responses', None)
        if named is not None:
            return named
        # Older SDKs have no beta resource. Merge the selector with any
        # projection via the SDK instead of embedding it in the URL.
        options['extra_query'] = {'beta': 'true'}
    return lookup.responses


def _check_original_tools(request, rid, history, approvals, version):
    if (_field(request.get('multi_agent'), 'enabled') is not True
            and (version is not None or 'tool_choice' not in request)):
        return False
    _calls_for(request, response_id=rid, tool_history=history,
               mcp_approval_requests=approvals, prompt_version=version)
    return True


def _stored_checks(original, response_id, tool_history, approvals, legacy_queue=None, prompt_version=None,
                   multi_agent=False, *, cursor=None):
    """Freeze local evidence before either an SDK request or event iteration."""
    if cursor is not None or legacy_queue is not None or prompt_version is not None:
        # A changed request must fail its existing binding first. Recheck
        # the frozen evidence on entry to the stream as usual.
        _request_context(original, response_id, cursor, tool_history, approvals, stored=True,
                         legacy_queue=legacy_queue, prompt_version=prompt_version)
    else:
        _submitted_parts(original, response_id, tool_history)
    # The named selector is independent of beta=true and of prompt use.
    catalog = _prompt_catalog(prompt_version, response_id)
    agents = _history_has(_agent_history_row, catalog[1] if catalog else (), original, tool_history)
    if not multi_agent and ('multi_agent' in original or agents):
        raise ResponseStreamProtocolError('Named multi-agent history or configuration requires its original selector',
                                          response_id)
    if catalog is None and tool_history is not None:
        # Validate the container even when a malformed list hides every row.
        # Registered prefixes resolve their references with the tail below.
        if _history_has(_agent_history_row, (), None, tool_history):
            _registered_calls([], original, tool_history, response_id)
        else:
            _tool_inputs(original, tool_history, response_id)
    checked = _check_original_tools(original, response_id, tool_history, approvals, prompt_version)
    if prompt_version is not None:
        # Retain the exact definition used for registration. Expanding defaults
        # in the snapshot can push a valid definition over the byte limit.
        if catalog is not None and not checked:
            defaults, prefix = catalog
            if (agents or _history_has(_search_history_row, prefix, original, tool_history)
                    or any(_item_reference(t) or _projected_result(t) or _field(t, 'type') in _REGISTERED_HISTORY
                           for t in prefix)):
                # A missing original must also stop a lookup or cancellation
                # before the SDK can send it, including an ID-less replay.
                _calls_for(original, response_id=response_id, tool_history=tool_history,
                           mcp_approval_requests=approvals, prompt_version=prompt_version)
            else:
                # A message-only template can still replace tools or narrow
                # the effective selection. Check before issuing GET or replay.
                _registered_tail(prefix, original, tool_history, response_id, multi_agent,
                                 False, False, defaults)
        prompt_version = dict(id=prompt_version['id'], version=prompt_version['version'],
                              object='prompt.version', definition=deepcopy(prompt_version['definition']))
    return dict(request=original, response_id=response_id, tool_history=deepcopy(tool_history),
                legacy_queue=deepcopy(legacy_queue), prompt_version=prompt_version,
                mcp_approval_requests=deepcopy(approvals))


@contextmanager
def _lookup_progress(checks, poll):
    # The first ID may arrive in this lookup. A snapshot that failed
    # validation or a terminal still awaiting EOF cannot establish it.
    cursor = ResponseStreamCursor()
    cursor._progress_identity = dict(poll[1])
    checks['cursor'] = cursor
    try:
        yield
    except (ResponseStreamProtocolError, ResponseStreamError) as exc:
        exc.response_id = checks['response_id']
        if exc.response_id is None and cursor.sequence_number is not None:
            exc.response_id = cursor.response_id
        raise


def _check_lookup_target(checks, cursor=None, context=None):
    rid = checks['response_id']
    if rid is not None:
        _check_response_origin(rid, context if context is not None else checks['request'], rid,
                               identity=cursor._progress_identity if cursor is not None else None)
    # Even a first lookup by key can validate the supplied originals.
    # Only comparison with an unknown ID must wait for the reply.
    if checks['tool_history'] is not None or checks['mcp_approval_requests'] is not None:
        _local_response_calls(checks['request'], rid, checks['tool_history'],
                              checks['mcp_approval_requests'], checks['prompt_version'],
                              checks.get('retrieval_include'))


def _lookup_json(reply, checks, poll):
    # A JSON lookup has no committed stream position. A rejected reply
    # cannot supply a new recovery ID via a protocol exception.
    try:
        return read_response_resource(_checked_recovery(reply, checks, poll), **checks)
    except ResponseStreamProtocolError as exc:
        exc.response_id = checks['response_id']
        raise


def recover_stored_response(client, request, *, key, capabilities, multi_agent=False, beta=False,
                            response_id=None, tool_history=None, mcp_approval_requests=None,
                            legacy_queue=None, prompt_version=None, pending=None):
    """Use one SDK lookup with the original JSON body. Never retry a creation."""
    original, options = _recovery_options(request, key, capabilities, multi_agent, response_id)
    checks = _stored_checks(original, response_id, tool_history, mcp_approval_requests, legacy_queue, prompt_version, multi_agent)
    # PlanResponseCreationReceipt replays with the unexpanded POST's selectors.
    checks['retrieval_include'] = original.get('include') or ()
    _check_lookup_target(checks)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    reply = _response_api(client, response_id, beta, options, checks['request'], writing=True).create(**options)
    if original.get('stream'):
        with reply as events, _lookup_progress(checks, poll):
            records = _check_recovery_stream(events, response_id, checks['request'])
            checked = (_recovery_event(event, original, response_id, records, checks['legacy_queue']) for event in events)
            return _checked_recovery(read_response_terminal(checked, **checks), checks)
    return _lookup_json(reply, checks, poll)


async def recover_stored_response_async(client, request, *, key, capabilities, multi_agent=False, beta=False,
                                        response_id=None, tool_history=None, mcp_approval_requests=None,
                                        legacy_queue=None, prompt_version=None, pending=None):
    """Async variant of recover_stored_response. No implicit polling or tool execution."""
    original, options = _recovery_options(request, key, capabilities, multi_agent, response_id)
    checks = _stored_checks(original, response_id, tool_history, mcp_approval_requests, legacy_queue, prompt_version, multi_agent)
    # PlanResponseCreationReceipt replays with the unexpanded POST's selectors.
    checks['retrieval_include'] = original.get('include') or ()
    _check_lookup_target(checks)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    reply = await _response_api(client, response_id, beta, options, checks['request'], writing=True).create(**options)
    if original.get('stream'):
        async with reply as events:
            records = _check_recovery_stream(events, response_id, checks['request'])
            checked = (_recovery_event(event, original, response_id, records, checks['legacy_queue']) async for event in events)
            with _lookup_progress(checks, poll):
                return _checked_recovery(await read_response_terminal_async(checked, **checks), checks)
    return _lookup_json(reply, checks, poll)


# Cancel returns the stored snapshot. Web images are synthesized separately
# for selected views. Scores and encrypted reasoning still require generation.
CANCELLATION_INCLUDE = (
    'file_search_call.results', 'web_search_call.action.sources',
    'message.input_image.image_url', 'computer_call_output.output.image_url',
    'code_interpreter_call.outputs', 'reasoning.encrypted_content', _SCORE_INCLUDE)
_RETRIEVAL_FIELDS = frozenset((*CANCELLATION_INCLUDE, 'web_search_call.results'))


_WRITE_ROOT = '/v1/conversations'
_WRITE_ITEM = _WRITE_ROOT + '/{conversation_id}'
_WRITE_CHAT = '/v1/chat/completions/{completion_id}'


def _write_lookup(target, request, key, capabilities, stored_tool_items=None, stored_message_items=None):
    """Keep the wire target intact. The server binds the exact query to the key."""
    invalid = ResponseStreamProtocolError('Invalid stored write lookup', None)
    if not isinstance(target, str) or not isinstance(key, str) or not re.fullmatch(r'[!-+\--~]{1,255}', key):
        raise invalid
    path, sep, query = target.partition('?')
    match = re.fullmatch(r'/v1/conversations/([a-zA-Z0-9_-]{1,128})(/items)?', path)
    chat = re.fullmatch(r'/v1/chat/completions/([a-zA-Z0-9_-]{1,128})', path)
    if path == _WRITE_ROOT:
        route, identifier = _WRITE_ROOT, None
    elif match:
        route, identifier = _WRITE_ITEM + (match[2] or ''), match[1]
    elif chat:
        route, identifier = _WRITE_CHAT, chat[1]
    else:
        raise invalid
    append = route == _WRITE_ITEM + '/items'
    includes = set()
    if sep and chat:
        # Decode for validation only. The original escape spelling is part
        # of the server's receipt key and must survive the actual SDK POST.
        name, _, value = query.partition('=')
        if (len(query) > 8192 or urllib.parse.unquote(name) != 'q4t_history_id'
                or not re.fullmatch(r'[0-9a-f]{32}', urllib.parse.unquote(value))):
            raise invalid
        history = _field(_field(capabilities, 'stored_chat'), 'history')
        operations = _field(history, 'operations')
        if (_field(history, 'query') != 'q4t_history_id'
                or _field(history, 'mismatch') != 'stored_chat_history_changed'
                or not isinstance(operations, list) or 'metadata_update' not in operations):
            raise ResponseStreamProtocolError('Stored Chat history condition is unavailable', None)
    elif sep:
        if not append or len(query) > 8192 or not re.fullmatch(r'[a-zA-Z0-9_%=&.\[\]]+', query):
            raise invalid
        style = set()
        for part in query.split('&'):
            name, _, value = part.partition('=')
            style.add(urllib.parse.unquote(name))
            selector = urllib.parse.unquote(value)
            if selector not in _RETRIEVAL_FIELDS:
                raise invalid
            includes.add(selector)
        if style not in ({'include'}, {'include[]'}):
            raise invalid
    receipt = _field(_field(capabilities, 'application_state'), 'stored_write_receipts')
    routes = _field(receipt, 'post_paths')
    if (_field(receipt, 'header') != 'Idempotency-Key'
            or _field(receipt, 'match') != 'same_client_key_target_and_body'
            or _field(receipt, 'lookup_field') != 'q4t_replay_only'
            or _field(receipt, 'lookup_value') is not True
            or _field(receipt, 'missing_receipt') != 'stored_write_outcome_unknown'
            or not isinstance(routes, list) or route not in routes):
        raise ResponseStreamProtocolError('Stored write lookup is unavailable', None)
    if not isinstance(request, Mapping):
        raise invalid
    original = deepcopy(dict(request))
    fields = set(original)
    if route == _WRITE_ROOT:
        if fields - {'metadata', 'items'}:
            raise invalid
    elif fields != ({'items'} if append else {'metadata'}):
        raise invalid
    items, metadata = original.get('items'), original.get('metadata')
    if append or items is not None:
        if (not isinstance(items, list) or len(items) > 20 or
                any(not isinstance(i, dict) for i in items)):
            raise invalid
    if metadata is not None and (not isinstance(metadata, dict) or len(metadata) > 16 or
            any(not isinstance(k, str) or len(k) > 64 or not isinstance(v, str) or len(v) > 512
                for k, v in metadata.items())):
        raise invalid
    # The low-level SDK API sends even older clients' unknown JSON fields
    # without unpacking them as request options or synthesizing defaults.
    options = dict(cast_to=object, body=dict(original, q4t_replay_only=True),
                   options={'headers': {'Idempotency-Key': key}})
    saved = _write_original_tools(append, items, stored_tool_items, includes)
    _write_original_messages(append, items, stored_message_items, includes, saved)
    return options, (route, identifier, original, includes, saved)


def _write_value_matches(actual, expected):
    # JSON numbers may round-trip as either int or float. True is not 1.
    if isinstance(expected, Mapping):
        return (isinstance(actual, Mapping) and actual.keys() == expected.keys() and
                all(_write_value_matches(actual[k], v) for k, v in expected.items()))
    if isinstance(expected, (list, tuple)):
        return (isinstance(actual, list) and len(actual) == len(expected) and
                all(_write_value_matches(a, b) for a, b in zip(actual, expected)))
    if type(expected) in (int, float):
        if type(actual) not in (int, float):
            return False
        if type(actual) is type(expected):
            return actual == expected
        # Compare the serialized decimal, e.g. 1e23 denotes 10**23.
        number, integer = (actual, expected) if type(actual) is float else (expected, actual)
        return math.isfinite(number) and Decimal(str(number)) == integer
    return type(actual) is type(expected) and actual == expected


def _write_message_content(content, includes):
    if isinstance(content, str):
        return [dict(type='input_text', text=content)]
    if not isinstance(content, (list, tuple)):
        return None
    parts = []
    for part in content:
        if not isinstance(part, Mapping) or not part.get('type'):
            return None
        projected = dict(part)
        if (part['type'] == 'input_image' and 'image_url' in part and
                'message.input_image.image_url' not in includes):
            projected['image_url'] = None
        if part['type'] == 'output_text' and (_SCORE_INCLUDE not in includes or 'logprobs' not in part):
            projected['logprobs'] = []
        parts.append(projected)
    return parts


def _write_public_tools(tools, top=True):
    # Only declarations have private fields. Identically named properties
    # inside a user schema are public and must still compare exactly.
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        family = tool.get('type')
        if top and family == 'function':
            tool.setdefault('parameters', None)
            tool.setdefault('strict', None)
        elif family == 'mcp':
            tool.pop('headers', None)
            tool.pop('authorization', None)
        elif family == 'namespace' and isinstance(tool.get('tools'), list):
            _write_public_tools(tool['tools'], False)
        elif family in ('code_interpreter', 'shell'):
            box = tool.get('container' if family == 'code_interpreter' else 'environment')
            policy = _field(box, 'network_policy')
            if isinstance(policy, dict) and policy.get('domain_secrets') not in (None, []):
                del policy['domain_secrets']


def _write_projection(expected, includes):
    """Apply the public conversation view to a private copy, also for references."""
    kind = expected['type']
    if kind == 'message' and 'content' in expected:
        expected['content'] = _write_message_content(expected['content'], includes)
        if expected['content'] is None:
            return False
    if kind in ('custom_tool_call', 'custom_tool_call_output'):
        expected.pop('status', None)
        expected.pop('created_by', None)
    if kind in ('additional_tools', 'tool_search_output') and isinstance(expected.get('tools'), list):
        expected['tools'] = deepcopy(expected['tools'])
        _write_public_tools(expected['tools'])
    field = {'file_search_call': 'results', 'web_search_call': 'results',
             'code_interpreter_call': 'outputs', 'reasoning': 'encrypted_content'}.get(kind)
    if field and field in expected and kind + '.' + field not in includes:
        expected[field] = None
    if (kind == 'web_search_call' and 'web_search_call.action.sources' not in includes
            and isinstance(expected.get('action'), Mapping)):
        expected['action'] = dict(expected['action'])
        expected['action'].pop('sources', None)
    if (kind == 'computer_call_output' and 'computer_call_output.output.image_url' not in includes
            and isinstance(expected.get('output'), Mapping)):
        expected['output'] = dict(expected['output'])
        expected['output'].pop('image_url', None)
    return True


# BEGIN generated conversation shapes (tools/serve_responses/receipt_shapes.py)
_CONVERSATION_SHAPES = {
  'additional_tools': 431,
  'apply_patch_call': 356,
  'apply_patch_call_output': 359,
  'code_interpreter_call': 92,
  'compaction': 331,
  'computer_call': 54,
  'computer_call_output': 129,
  'configuration_update': 441,
  'custom_tool_call': 122,
  'custom_tool_call_output': 119,
  'file_search_call': 19,
  'function_call': 415,
  'function_call_output': 124,
  'image_generation_call': 429,
  'local_shell_call': 449,
  'local_shell_call_output': 453,
  'mcp_approval_request': 459,
  'mcp_approval_response': 461,
  'mcp_call': 472,
  'mcp_list_tools': 457,
  'message': 413,
  'program': 442,
  'program_output': 445,
  'reasoning': 81,
  'shell_call': 337,
  'shell_call_output': 346,
  'tool_search_call': 135,
  'tool_search_output': 329,
  'web_search_call': 73,
}
_OUTPUT_SHAPES = {
  'additional_tools': 431,
  'apply_patch_call': 356,
  'apply_patch_call_output': 359,
  'code_interpreter_call': 92,
  'compaction': 331,
  'computer_call': 54,
  'computer_call_output': 129,
  'custom_tool_call': 122,
  'custom_tool_call_output': 479,
  'file_search_call': 19,
  'function_call': 476,
  'function_call_output': 124,
  'image_generation_call': 429,
  'local_shell_call': 449,
  'local_shell_call_output': 453,
  'mcp_approval_request': 459,
  'mcp_approval_response': 461,
  'mcp_call': 478,
  'mcp_list_tools': 457,
  'message': 475,
  'program': 442,
  'program_output': 445,
  'reasoning': 81,
  'shell_call': 337,
  'shell_call_output': 346,
  'tool_search_call': 135,
  'tool_search_output': 329,
  'web_search_call': 73,
}
_COMPACT_AGENT_SHAPES = {'multi_agent_call': 529, 'multi_agent_call_output': 536, 'message': 538}
_APPEND_MESSAGE_SHAPE = 494
_LEGACY_RECEIPT_MESSAGE = 508
_FUNCTION_RESULT_SHAPE = 516
_ACTION_INPUT_SHAPES = {'shell_call': 541, 'shell_call_output': 544, 'local_shell_call': 449, 'local_shell_call_output': 545, 'apply_patch_call': 546, 'apply_patch_call_output': 547, 'computer_call': 54, 'computer_call_output': 549}
_STORED_SHELL_SHAPE = 550
_CONVERSATION_NODES = (
  {'type': 'string'},  # 0
  {'type': 'array', 'items': 0},  # 1
  {'type': 'null'},  # 2
  {'type': 'number'},  # 3
  {'const': False},  # 4
  {'const': True},  # 5
  {'anyOf': [0, 3, 4, 5]},  # 6
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 6},  # 7
  {'anyOf': [2, 7]},  # 8
  {'type': 'object', 'properties': {'attributes': 8, 'file_id': 0, 'filename': 0, 'score': 3, 'text': 0}, 'required': [], 'additionalProperties': False},  # 9
  {'type': 'array', 'items': 9},  # 10
  {'anyOf': [2, 10]},  # 11
  {'const': 'in_progress'},  # 12
  {'const': 'completed'},  # 13
  {'const': 'incomplete'},  # 14
  {'const': 'searching'},  # 15
  {'const': 'failed'},  # 16
  {'enum': ['in_progress', 'completed', 'incomplete', 'searching', 'failed']},  # 17
  {'const': 'file_search_call'},  # 18
  {'type': 'object', 'properties': {'id': 0, 'queries': 1, 'results': 11, 'status': 17, 'type': 18}, 'required': ['id', 'queries', 'status', 'type'], 'additionalProperties': False},  # 19
  {'const': 'left'},  # 20
  {'const': 'right'},  # 21
  {'const': 'wheel'},  # 22
  {'const': 'back'},  # 23
  {'const': 'forward'},  # 24
  {'enum': ['left', 'right', 'wheel', 'back', 'forward']},  # 25
  {'anyOf': [2, 1]},  # 26
  {'const': 'click'},  # 27
  {'type': 'object', 'properties': {'button': 25, 'keys': 26, 'type': 27, 'x': 3, 'y': 3}, 'required': ['button', 'type', 'x', 'y'], 'additionalProperties': False},  # 28
  {'const': 'double_click'},  # 29
  {'type': 'object', 'properties': {'keys': 26, 'type': 29, 'x': 3, 'y': 3}, 'required': ['keys', 'type', 'x', 'y'], 'additionalProperties': False},  # 30
  {'type': 'object', 'properties': {'x': 3, 'y': 3}, 'required': ['x', 'y'], 'additionalProperties': False},  # 31
  {'type': 'array', 'items': 31},  # 32
  {'const': 'drag'},  # 33
  {'type': 'object', 'properties': {'keys': 26, 'path': 32, 'type': 33}, 'required': ['path', 'type'], 'additionalProperties': False},  # 34
  {'const': 'keypress'},  # 35
  {'type': 'object', 'properties': {'keys': 1, 'type': 35}, 'required': ['keys', 'type'], 'additionalProperties': False},  # 36
  {'const': 'move'},  # 37
  {'type': 'object', 'properties': {'keys': 26, 'type': 37, 'x': 3, 'y': 3}, 'required': ['type', 'x', 'y'], 'additionalProperties': False},  # 38
  {'const': 'screenshot'},  # 39
  {'type': 'object', 'properties': {'type': 39}, 'required': ['type'], 'additionalProperties': False},  # 40
  {'const': 'scroll'},  # 41
  {'type': 'object', 'properties': {'keys': 26, 'scroll_x': 3, 'scroll_y': 3, 'type': 41, 'x': 3, 'y': 3}, 'required': ['scroll_x', 'scroll_y', 'type', 'x', 'y'], 'additionalProperties': False},  # 42
  {'const': 'type'},  # 43
  {'type': 'object', 'properties': {'text': 0, 'type': 43}, 'required': ['text', 'type'], 'additionalProperties': False},  # 44
  {'const': 'wait'},  # 45
  {'type': 'object', 'properties': {'type': 45}, 'required': ['type'], 'additionalProperties': False},  # 46
  {'anyOf': [28, 30, 34, 36, 38, 40, 42, 44, 46]},  # 47
  {'type': 'array', 'items': 47},  # 48
  {'anyOf': [2, 0]},  # 49
  {'type': 'object', 'properties': {'code': 49, 'id': 0, 'message': 49}, 'required': ['id'], 'additionalProperties': False},  # 50
  {'type': 'array', 'items': 50},  # 51
  {'enum': ['in_progress', 'completed', 'incomplete']},  # 52
  {'const': 'computer_call'},  # 53
  {'type': 'object', 'properties': {'action': 47, 'actions': 48, 'call_id': 0, 'id': 0, 'pending_safety_checks': 51, 'status': 52, 'type': 53}, 'required': ['call_id', 'id', 'pending_safety_checks', 'status', 'type'], 'additionalProperties': False},  # 54
  {'const': 'url'},  # 55
  {'type': 'object', 'properties': {'type': 55, 'url': 0}, 'required': ['type', 'url'], 'additionalProperties': False},  # 56
  {'type': 'array', 'items': 56},  # 57
  {'const': 'search'},  # 58
  {'type': 'object', 'properties': {'queries': 1, 'query': 0, 'sources': 57, 'type': 58}, 'required': ['type'], 'additionalProperties': False},  # 59
  {'const': 'open_page'},  # 60
  {'type': 'object', 'properties': {'type': 60, 'url': 49}, 'required': ['type'], 'additionalProperties': False},  # 61
  {'const': 'find_in_page'},  # 62
  {'type': 'object', 'properties': {'pattern': 0, 'type': 62, 'url': 0}, 'required': ['pattern', 'type', 'url'], 'additionalProperties': False},  # 63
  {'anyOf': [59, 61, 63]},  # 64
  {'const': 'web_search_call'},  # 65
  {'const': 'image_result'},  # 66
  {'anyOf': [0, 2]},  # 67
  {'type': 'integer'},  # 68
  {'anyOf': [68, 2]},  # 69
  {'type': 'object', 'properties': {'type': 66, 'image_url': 0, 'source_website_url': 0, 'thumbnail_url': 67, 'caption': 67, 'image_width': 69, 'image_height': 69, 'thumbnail_width': 69, 'thumbnail_height': 69}, 'required': ['type', 'image_url', 'source_website_url'], 'additionalProperties': False},  # 70
  {'type': 'array', 'items': 70},  # 71
  {'anyOf': [71, 2]},  # 72
  {'type': 'object', 'properties': {'action': 64, 'id': 0, 'status': 17, 'type': 65, 'results': 72}, 'required': ['id', 'status', 'type'], 'additionalProperties': False},  # 73
  {'const': 'reasoning_text'},  # 74
  {'type': 'object', 'properties': {'text': 0, 'type': 74}, 'required': ['text', 'type'], 'additionalProperties': False},  # 75
  {'type': 'array', 'items': 75},  # 76
  {'const': 'summary_text'},  # 77
  {'type': 'object', 'properties': {'text': 0, 'type': 77}, 'required': ['text', 'type'], 'additionalProperties': False},  # 78
  {'type': 'array', 'items': 78},  # 79
  {'const': 'reasoning'},  # 80
  {'type': 'object', 'properties': {'content': 76, 'encrypted_content': 49, 'id': 0, 'status': 52, 'summary': 79, 'type': 80}, 'required': ['id', 'summary', 'type'], 'additionalProperties': False},  # 81
  {'const': 'logs'},  # 82
  {'type': 'object', 'properties': {'logs': 0, 'type': 82}, 'required': ['logs', 'type'], 'additionalProperties': False},  # 83
  {'const': 'image'},  # 84
  {'type': 'object', 'properties': {'type': 84, 'url': 0}, 'required': ['type', 'url'], 'additionalProperties': False},  # 85
  {'anyOf': [83, 85]},  # 86
  {'type': 'array', 'items': 86},  # 87
  {'anyOf': [2, 87]},  # 88
  {'const': 'interpreting'},  # 89
  {'enum': ['in_progress', 'completed', 'incomplete', 'failed', 'interpreting']},  # 90
  {'const': 'code_interpreter_call'},  # 91
  {'type': 'object', 'properties': {'code': 49, 'container_id': 0, 'id': 0, 'outputs': 88, 'status': 90, 'type': 91}, 'required': ['code', 'container_id', 'id', 'outputs', 'status', 'type'], 'additionalProperties': False},  # 92
  {'const': 'direct'},  # 93
  {'type': 'object', 'properties': {'type': 93}, 'required': ['type'], 'additionalProperties': False},  # 94
  {'const': 'program'},  # 95
  {'type': 'object', 'properties': {'caller_id': 0, 'type': 95}, 'required': ['caller_id', 'type'], 'additionalProperties': False},  # 96
  {'anyOf': [2, 94, 96]},  # 97
  {'const': 'explicit'},  # 98
  {'const': '30m'},  # 99
  {'const': '12h'},  # 100
  {'enum': ['30m', '12h']},  # 101
  {'type': 'object', 'properties': {'mode': 98, 'ttl': 101}, 'required': ['mode'], 'additionalProperties': False},  # 102
  {'const': 'input_text'},  # 103
  {'type': 'object', 'properties': {'prompt_cache_breakpoint': 102, 'text': 0, 'type': 103}, 'required': ['text', 'type'], 'additionalProperties': False},  # 104
  {'const': 'low'},  # 105
  {'const': 'high'},  # 106
  {'const': 'auto'},  # 107
  {'const': 'original'},  # 108
  {'enum': ['low', 'high', 'auto', 'original']},  # 109
  {'const': 'input_image'},  # 110
  {'type': 'object', 'properties': {'detail': 109, 'file_id': 49, 'image_url': 49, 'prompt_cache_breakpoint': 102, 'type': 110}, 'required': ['detail', 'type'], 'additionalProperties': False},  # 111
  {'enum': ['low', 'high', 'auto']},  # 112
  {'const': 'input_file'},  # 113
  {'type': 'object', 'properties': {'detail': 112, 'file_data': 0, 'file_id': 49, 'file_url': 0, 'filename': 0, 'prompt_cache_breakpoint': 102, 'type': 113}, 'required': ['type'], 'additionalProperties': False},  # 114
  {'anyOf': [104, 111, 114]},  # 115
  {'type': 'array', 'items': 115},  # 116
  {'anyOf': [0, 116]},  # 117
  {'const': 'custom_tool_call_output'},  # 118
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'id': 0, 'output': 117, 'type': 118}, 'required': ['call_id', 'output', 'type'], 'additionalProperties': False},  # 119
  {'enum': [False, True]},  # 120
  {'const': 'custom_tool_call'},  # 121
  {'type': 'object', 'properties': {'async': 120, 'call_id': 0, 'caller': 97, 'id': 0, 'input': 0, 'name': 0, 'namespace': 0, 'type': 121}, 'required': ['call_id', 'input', 'name', 'type'], 'additionalProperties': False},  # 122
  {'const': 'function_call_output'},  # 123
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'name': 0, 'namespace': 0, 'output': 117, 'status': 52, 'type': 123}, 'required': ['id', 'output', 'status', 'type'], 'additionalProperties': False},  # 124
  {'const': 'computer_screenshot'},  # 125
  {'type': 'object', 'properties': {'file_id': 0, 'image_url': 0, 'type': 125}, 'required': ['type'], 'additionalProperties': False},  # 126
  {'enum': ['in_progress', 'completed', 'incomplete', 'failed']},  # 127
  {'const': 'computer_call_output'},  # 128
  {'type': 'object', 'properties': {'acknowledged_safety_checks': 51, 'call_id': 0, 'created_by': 0, 'id': 0, 'output': 126, 'status': 127, 'type': 128}, 'required': ['call_id', 'id', 'output', 'status', 'type'], 'additionalProperties': False},  # 129
  {},  # 130
  {'const': 'server'},  # 131
  {'const': 'client'},  # 132
  {'enum': ['server', 'client']},  # 133
  {'const': 'tool_search_call'},  # 134
  {'type': 'object', 'properties': {'arguments': 130, 'call_id': 49, 'created_by': 0, 'execution': 133, 'id': 0, 'status': 52, 'type': 134}, 'required': ['arguments', 'call_id', 'execution', 'id', 'status', 'type'], 'additionalProperties': False},  # 135
  {'const': 'programmatic'},  # 136
  {'enum': ['direct', 'programmatic']},  # 137
  {'type': 'array', 'items': 137},  # 138
  {'anyOf': [2, 138]},  # 139
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 130},  # 140
  {'anyOf': [2, 140]},  # 141
  {'anyOf': [2, 4, 5]},  # 142
  {'const': 'function'},  # 143
  {'type': 'object', 'properties': {'allowed_callers': 139, 'async': 120, 'defer_loading': 120, 'description': 49, 'name': 0, 'output_schema': 141, 'parameters': 141, 'strict': 142, 'type': 143}, 'required': ['name', 'parameters', 'strict', 'type'], 'additionalProperties': False},  # 144
  {'const': 'eq'},  # 145
  {'const': 'ne'},  # 146
  {'const': 'gt'},  # 147
  {'const': 'gte'},  # 148
  {'const': 'lt'},  # 149
  {'const': 'lte'},  # 150
  {'const': 'in'},  # 151
  {'const': 'nin'},  # 152
  {'enum': ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'nin']},  # 153
  {'anyOf': [0, 3]},  # 154
  {'type': 'array', 'items': 154},  # 155
  {'anyOf': [0, 3, 4, 5, 155]},  # 156
  {'type': 'object', 'properties': {'key': 0, 'type': 153, 'value': 156}, 'required': ['key', 'type', 'value'], 'additionalProperties': False},  # 157
  {'type': 'array', 'items': 130},  # 158
  {'const': 'and'},  # 159
  {'const': 'or'},  # 160
  {'enum': ['and', 'or']},  # 161
  {'type': 'object', 'properties': {'filters': 158, 'type': 161}, 'required': ['filters', 'type'], 'additionalProperties': False},  # 162
  {'anyOf': [2, 157, 162]},  # 163
  {'type': 'object', 'properties': {'embedding_weight': 3, 'text_weight': 3}, 'required': ['embedding_weight', 'text_weight'], 'additionalProperties': False},  # 164
  {'const': 'default-2024-11-15'},  # 165
  {'enum': ['auto', 'default-2024-11-15']},  # 166
  {'type': 'object', 'properties': {'hybrid_search': 164, 'ranker': 166, 'score_threshold': 3}, 'required': [], 'additionalProperties': False},  # 167
  {'const': 'file_search'},  # 168
  {'type': 'object', 'properties': {'filters': 163, 'max_num_results': 3, 'ranking_options': 167, 'type': 168, 'vector_store_ids': 1}, 'required': ['type', 'vector_store_ids'], 'additionalProperties': False},  # 169
  {'const': 'computer'},  # 170
  {'type': 'object', 'properties': {'type': 170}, 'required': ['type'], 'additionalProperties': False},  # 171
  {'const': 'windows'},  # 172
  {'const': 'mac'},  # 173
  {'const': 'linux'},  # 174
  {'const': 'ubuntu'},  # 175
  {'const': 'browser'},  # 176
  {'enum': ['windows', 'mac', 'linux', 'ubuntu', 'browser']},  # 177
  {'const': 'computer_use_preview'},  # 178
  {'type': 'object', 'properties': {'display_height': 3, 'display_width': 3, 'environment': 177, 'type': 178}, 'required': ['display_height', 'display_width', 'environment', 'type'], 'additionalProperties': False},  # 179
  {'type': 'boolean'},  # 180
  {'type': 'string', 'minLength': 1, 'pattern': '^(?=[A-Za-z0-9.-]{1,253}(?![\\s\\S]))[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\\.?(?![\\s\\S])'},  # 181
  {'type': 'array', 'maxItems': 100, 'items': 181},  # 182
  {'anyOf': [182, 2]},  # 183
  {'type': 'object', 'properties': {'allowed_domains': 183, 'blocked_domains': 183}, 'required': [], 'additionalProperties': False},  # 184
  {'anyOf': [184, 2]},  # 185
  {'const': 'medium'},  # 186
  {'enum': ['low', 'high', 'medium']},  # 187
  {'const': 'web_search'},  # 188
  {'const': 'web_search_2025_08_26'},  # 189
  {'enum': ['web_search', 'web_search_2025_08_26']},  # 190
  {'const': 'approximate'},  # 191
  {'type': 'string', 'pattern': '^[^\\r\\n\\u0000]*(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 256},  # 192
  {'anyOf': [192, 2]},  # 193
  {'type': 'string', 'pattern': '^[A-Z]{2}(?![\\s\\S])'},  # 194
  {'anyOf': [194, 2]},  # 195
  {'type': 'object', 'properties': {'type': 191, 'city': 193, 'country': 195, 'region': 193, 'timezone': 193}, 'required': [], 'additionalProperties': False},  # 196
  {'anyOf': [196, 2]},  # 197
  {'enum': ['default', 'unlimited']},  # 198
  {'enum': ['text', 'image']},  # 199
  {'type': 'array', 'minItems': 1, 'maxItems': 2, 'uniqueItems': True, 'items': 199},  # 200
  {'type': 'integer', 'minimum': 1, 'maximum': 128},  # 201
  {'type': 'object', 'properties': {'max_results': 201, 'caption': 180}, 'required': [], 'additionalProperties': False},  # 202
  {'required': ['image_settings']},  # 203
  {'contains': 84},  # 204
  {'required': ['search_content_types'], 'properties': {'search_content_types': 204}},  # 205
  {'if': 203, 'then': 205},  # 206
  {'type': 'object', 'properties': {'external_web_access': 180, 'filters': 185, 'search_context_size': 187, 'type': 190, 'user_location': 197, 'return_token_budget': 198, 'search_content_types': 200, 'image_settings': 202}, 'required': ['type'], 'additionalProperties': False, 'allOf': [206]},  # 207
  {'const': '1g'},  # 208
  {'const': '4g'},  # 209
  {'const': '16g'},  # 210
  {'const': '64g'},  # 211
  {'anyOf': [2, 208, 209, 210, 211]},  # 212
  {'const': 'disabled'},  # 213
  {'type': 'object', 'properties': {'type': 213}, 'required': ['type'], 'additionalProperties': False},  # 214
  {'type': 'object', 'properties': {'domain': 0, 'name': 0, 'value': 0}, 'required': ['domain', 'name', 'value'], 'additionalProperties': False},  # 215
  {'type': 'array', 'items': 215},  # 216
  {'const': 'allowlist'},  # 217
  {'type': 'object', 'properties': {'allowed_domains': 1, 'domain_secrets': 216, 'type': 217}, 'required': ['allowed_domains', 'type'], 'additionalProperties': False},  # 218
  {'anyOf': [214, 218]},  # 219
  {'const': 'skill_reference'},  # 220
  {'type': 'object', 'properties': {'skill_id': 0, 'type': 220, 'version': 0}, 'required': ['skill_id', 'type'], 'additionalProperties': False},  # 221
  {'const': 'application/zip'},  # 222
  {'const': 'base64'},  # 223
  {'type': 'object', 'properties': {'data': 0, 'media_type': 222, 'type': 223}, 'required': ['data', 'media_type', 'type'], 'additionalProperties': False},  # 224
  {'const': 'inline'},  # 225
  {'type': 'object', 'properties': {'description': 0, 'name': 0, 'source': 224, 'type': 225}, 'required': ['description', 'name', 'source', 'type'], 'additionalProperties': False},  # 226
  {'anyOf': [221, 226]},  # 227
  {'type': 'array', 'items': 227},  # 228
  {'const': 'container_auto'},  # 229
  {'type': 'object', 'properties': {'file_ids': 1, 'memory_limit': 212, 'network_policy': 219, 'skills': 228, 'type': 229}, 'required': ['type'], 'additionalProperties': False},  # 230
  {'type': 'object', 'properties': {'description': 0, 'name': 0, 'path': 0}, 'required': ['description', 'name', 'path'], 'additionalProperties': False},  # 231
  {'type': 'array', 'items': 231},  # 232
  {'const': 'local'},  # 233
  {'type': 'object', 'properties': {'skills': 232, 'type': 233}, 'required': ['type'], 'additionalProperties': False},  # 234
  {'const': 'container_reference'},  # 235
  {'type': 'object', 'properties': {'container_id': 0, 'type': 235}, 'required': ['container_id', 'type'], 'additionalProperties': False},  # 236
  {'anyOf': [2, 230, 234, 236]},  # 237
  {'const': 'shell'},  # 238
  {'type': 'object', 'properties': {'allowed_callers': 139, 'environment': 237, 'type': 238}, 'required': ['type'], 'additionalProperties': False},  # 239
  {'const': 'text'},  # 240
  {'type': 'object', 'properties': {'type': 240}, 'required': ['type'], 'additionalProperties': False},  # 241
  {'const': 'lark'},  # 242
  {'const': 'regex'},  # 243
  {'enum': ['lark', 'regex']},  # 244
  {'const': 'grammar'},  # 245
  {'type': 'object', 'properties': {'definition': 0, 'syntax': 244, 'type': 245}, 'required': ['definition', 'syntax', 'type'], 'additionalProperties': False},  # 246
  {'anyOf': [241, 246]},  # 247
  {'const': 'custom'},  # 248
  {'type': 'object', 'properties': {'allowed_callers': 139, 'async': 120, 'defer_loading': 120, 'description': 0, 'format': 247, 'name': 0, 'type': 248}, 'required': ['name', 'type'], 'additionalProperties': False},  # 249
  {'const': 'tool_search'},  # 250
  {'type': 'object', 'properties': {'description': 49, 'execution': 133, 'parameters': 130, 'type': 250}, 'required': ['type'], 'additionalProperties': False},  # 251
  {'type': 'array', 'items': 199},  # 252
  {'const': 'web_search_preview'},  # 253
  {'const': 'web_search_preview_2025_03_11'},  # 254
  {'enum': ['web_search_preview', 'web_search_preview_2025_03_11']},  # 255
  {'type': 'object', 'properties': {'type': 191, 'city': 193, 'country': 195, 'region': 193, 'timezone': 193}, 'required': ['type'], 'additionalProperties': False},  # 256
  {'anyOf': [256, 2]},  # 257
  {'type': 'object', 'properties': {'search_content_types': 252, 'search_context_size': 187, 'type': 255, 'user_location': 257}, 'required': ['type'], 'additionalProperties': False},  # 258
  {'const': 'apply_patch'},  # 259
  {'type': 'object', 'properties': {'allowed_callers': 139, 'type': 259}, 'required': ['type'], 'additionalProperties': False},  # 260
  {'type': 'object', 'properties': {'read_only': 120, 'tool_names': 1}, 'required': [], 'additionalProperties': False},  # 261
  {'anyOf': [2, 1, 261]},  # 262
  {'const': 'connector_dropbox'},  # 263
  {'const': 'connector_gmail'},  # 264
  {'const': 'connector_googlecalendar'},  # 265
  {'const': 'connector_googledrive'},  # 266
  {'const': 'connector_microsoftteams'},  # 267
  {'const': 'connector_outlookcalendar'},  # 268
  {'const': 'connector_outlookemail'},  # 269
  {'const': 'connector_sharepoint'},  # 270
  {'enum': ['connector_dropbox', 'connector_gmail', 'connector_googlecalendar', 'connector_googledrive', 'connector_microsoftteams', 'connector_outlookcalendar', 'connector_outlookemail', 'connector_sharepoint']},  # 271
  {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': 0},  # 272
  {'anyOf': [2, 272]},  # 273
  {'const': 'always'},  # 274
  {'const': 'never'},  # 275
  {'type': 'object', 'properties': {'always': 261, 'never': 261}, 'required': [], 'additionalProperties': False},  # 276
  {'anyOf': [2, 274, 275, 276]},  # 277
  {'const': 'mcp'},  # 278
  {'type': 'object', 'properties': {'allowed_callers': 139, 'allowed_tools': 262, 'authorization': 0, 'connector_id': 271, 'defer_loading': 120, 'headers': 273, 'require_approval': 277, 'server_description': 0, 'server_label': 0, 'server_url': 0, 'tunnel_id': 0, 'type': 278}, 'required': ['server_label', 'type'], 'additionalProperties': False},  # 279
  {'type': 'object', 'properties': {'file_ids': 1, 'memory_limit': 212, 'network_policy': 219, 'type': 107}, 'required': ['type'], 'additionalProperties': False},  # 280
  {'anyOf': [0, 280]},  # 281
  {'const': 'code_interpreter'},  # 282
  {'type': 'object', 'properties': {'allowed_callers': 139, 'container': 281, 'type': 282}, 'required': ['container', 'type'], 'additionalProperties': False},  # 283
  {'const': 'programmatic_tool_calling'},  # 284
  {'type': 'object', 'properties': {'type': 284}, 'required': ['type'], 'additionalProperties': False},  # 285
  {'const': 'generate'},  # 286
  {'const': 'edit'},  # 287
  {'enum': ['auto', 'generate', 'edit']},  # 288
  {'const': 'transparent'},  # 289
  {'const': 'opaque'},  # 290
  {'enum': ['auto', 'transparent', 'opaque']},  # 291
  {'anyOf': [2, 105, 106]},  # 292
  {'type': 'object', 'properties': {'file_id': 0, 'image_url': 0}, 'required': [], 'additionalProperties': False},  # 293
  {'const': 'gpt-image-1'},  # 294
  {'const': 'gpt-image-1-mini'},  # 295
  {'const': 'gpt-image-2'},  # 296
  {'const': 'gpt-image-2-2026-04-21'},  # 297
  {'const': 'gpt-image-2.5-sunburst'},  # 298
  {'const': 'gpt-image-2.5-sunburst-2026-09-08'},  # 299
  {'const': 'gpt-image-2.5-flare'},  # 300
  {'const': 'gpt-image-2.5-flare-2026-09-08'},  # 301
  {'const': 'gpt-image-1.5'},  # 302
  {'const': 'chatgpt-image-latest'},  # 303
  {'anyOf': [0, 294, 295, 296, 297, 298, 299, 300, 301, 302, 303]},  # 304
  {'enum': ['low', 'auto']},  # 305
  {'const': 'png'},  # 306
  {'const': 'webp'},  # 307
  {'const': 'jpeg'},  # 308
  {'enum': ['png', 'webp', 'jpeg']},  # 309
  {'const': 'xhigh'},  # 310
  {'const': 'max'},  # 311
  {'enum': ['low', 'high', 'auto', 'medium', 'xhigh', 'max']},  # 312
  {'const': '1024x1024'},  # 313
  {'const': '1024x1536'},  # 314
  {'const': '1536x1024'},  # 315
  {'anyOf': [107, 0, 313, 314, 315]},  # 316
  {'const': 'image_generation'},  # 317
  {'type': 'object', 'properties': {'action': 288, 'background': 291, 'input_fidelity': 292, 'input_image_mask': 293, 'model': 304, 'moderation': 305, 'output_compression': 3, 'output_format': 309, 'partial_images': 3, 'quality': 312, 'size': 316, 'type': 317}, 'required': ['type'], 'additionalProperties': False},  # 318
  {'const': 'local_shell'},  # 319
  {'type': 'object', 'properties': {'type': 319}, 'required': ['type'], 'additionalProperties': False},  # 320
  {'type': 'object', 'properties': {'allowed_callers': 139, 'async': 120, 'defer_loading': 120, 'description': 49, 'name': 0, 'output_schema': 141, 'parameters': 130, 'strict': 142, 'type': 143}, 'required': ['name', 'type'], 'additionalProperties': False},  # 321
  {'anyOf': [249, 321]},  # 322
  {'type': 'array', 'items': 322},  # 323
  {'const': 'namespace'},  # 324
  {'type': 'object', 'properties': {'description': 0, 'name': 0, 'tools': 323, 'type': 324}, 'required': ['description', 'name', 'tools', 'type'], 'additionalProperties': False},  # 325
  {'anyOf': [144, 169, 171, 179, 207, 239, 249, 251, 258, 260, 279, 283, 285, 318, 320, 325]},  # 326
  {'type': 'array', 'items': 326},  # 327
  {'const': 'tool_search_output'},  # 328
  {'type': 'object', 'properties': {'call_id': 49, 'created_by': 0, 'execution': 133, 'id': 0, 'status': 52, 'tools': 327, 'type': 328}, 'required': ['call_id', 'execution', 'id', 'status', 'tools', 'type'], 'additionalProperties': False},  # 329
  {'const': 'compaction'},  # 330
  {'type': 'object', 'properties': {'created_by': 0, 'encrypted_content': 0, 'id': 0, 'type': 330}, 'required': ['encrypted_content', 'id', 'type'], 'additionalProperties': False},  # 331
  {'anyOf': [2, 3]},  # 332
  {'type': 'object', 'properties': {'commands': 1, 'max_output_length': 332, 'timeout_ms': 332}, 'required': ['commands', 'max_output_length', 'timeout_ms'], 'additionalProperties': False},  # 333
  {'type': 'object', 'properties': {'type': 233}, 'required': ['type'], 'additionalProperties': False},  # 334
  {'anyOf': [2, 334, 236]},  # 335
  {'const': 'shell_call'},  # 336
  {'type': 'object', 'properties': {'action': 333, 'call_id': 0, 'caller': 97, 'created_by': 0, 'environment': 335, 'id': 0, 'status': 52, 'type': 336}, 'required': ['action', 'call_id', 'environment', 'id', 'status', 'type'], 'additionalProperties': False},  # 337
  {'const': 'timeout'},  # 338
  {'type': 'object', 'properties': {'type': 338}, 'required': ['type'], 'additionalProperties': False},  # 339
  {'const': 'exit'},  # 340
  {'type': 'object', 'properties': {'exit_code': 3, 'type': 340}, 'required': ['exit_code', 'type'], 'additionalProperties': False},  # 341
  {'anyOf': [339, 341]},  # 342
  {'type': 'object', 'properties': {'created_by': 0, 'outcome': 342, 'stderr': 0, 'stdout': 0}, 'required': ['outcome', 'stderr', 'stdout'], 'additionalProperties': False},  # 343
  {'type': 'array', 'items': 343},  # 344
  {'const': 'shell_call_output'},  # 345
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'max_output_length': 332, 'output': 344, 'status': 52, 'type': 345}, 'required': ['call_id', 'id', 'max_output_length', 'output', 'status', 'type'], 'additionalProperties': False},  # 346
  {'const': 'create_file'},  # 347
  {'type': 'object', 'properties': {'diff': 0, 'path': 0, 'type': 347}, 'required': ['diff', 'path', 'type'], 'additionalProperties': False},  # 348
  {'const': 'delete_file'},  # 349
  {'type': 'object', 'properties': {'path': 0, 'type': 349}, 'required': ['path', 'type'], 'additionalProperties': False},  # 350
  {'const': 'update_file'},  # 351
  {'type': 'object', 'properties': {'diff': 0, 'path': 0, 'type': 351}, 'required': ['diff', 'path', 'type'], 'additionalProperties': False},  # 352
  {'anyOf': [348, 350, 352]},  # 353
  {'enum': ['in_progress', 'completed']},  # 354
  {'const': 'apply_patch_call'},  # 355
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'operation': 353, 'status': 354, 'type': 355}, 'required': ['call_id', 'id', 'operation', 'status', 'type'], 'additionalProperties': False},  # 356
  {'enum': ['completed', 'failed']},  # 357
  {'const': 'apply_patch_call_output'},  # 358
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'output': 49, 'status': 357, 'type': 358}, 'required': ['call_id', 'id', 'status', 'type'], 'additionalProperties': False},  # 359
  {'minLength': 1},  # 360
  {'allOf': [0, 360]},  # 361
  {'type': 'integer', 'minimum': 0},  # 362
  {'allOf': [3, 362]},  # 363
  {'const': 'file_citation'},  # 364
  {'type': 'object', 'properties': {'file_id': 361, 'filename': 361, 'index': 363, 'type': 364}, 'required': ['file_id', 'filename', 'index', 'type'], 'additionalProperties': False},  # 365
  {'type': 'integer', 'minimum': 1},  # 366
  {'allOf': [3, 366]},  # 367
  {'const': 'url_citation'},  # 368
  {'pattern': '^[A-Za-z][A-Za-z0-9+.-]*:[^\\x00-\\x20\\x7f]*(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 8192},  # 369
  {'allOf': [0, 369]},  # 370
  {'type': 'object', 'properties': {'end_index': 367, 'start_index': 363, 'title': 0, 'type': 368, 'url': 370}, 'required': ['end_index', 'start_index', 'title', 'type', 'url'], 'additionalProperties': False},  # 371
  {'minLength': 1, 'pattern': '^[A-Za-z0-9_-]{1,128}(?![\\s\\S])'},  # 372
  {'allOf': [0, 372]},  # 373
  {'minLength': 1, 'pattern': '^(?!\\.{1,2}$)[^\\\\:/\\x00-\\x1f\\x7f]+(?![\\s\\S])', 'x-q4t-max-utf8-bytes': 1024},  # 374
  {'allOf': [0, 374]},  # 375
  {'const': 'container_file_citation'},  # 376
  {'type': 'object', 'properties': {'container_id': 373, 'end_index': 367, 'file_id': 373, 'filename': 375, 'start_index': 363, 'type': 376}, 'required': ['container_id', 'end_index', 'file_id', 'filename', 'start_index', 'type'], 'additionalProperties': False},  # 377
  {'const': 'file_path'},  # 378
  {'type': 'object', 'properties': {'file_id': 361, 'index': 363, 'type': 378}, 'required': ['file_id', 'index', 'type'], 'additionalProperties': False},  # 379
  {'anyOf': [365, 371, 377, 379]},  # 380
  {'type': 'array', 'items': 380},  # 381
  {'type': 'array', 'items': 3},  # 382
  {'type': 'integer', 'minimum': 0, 'maximum': 255},  # 383
  {'items': 383},  # 384
  {'allOf': [382, 384]},  # 385
  {'maximum': 0},  # 386
  {'allOf': [3, 386]},  # 387
  {'type': 'object', 'properties': {'bytes': 385, 'logprob': 387, 'token': 0}, 'required': ['bytes', 'logprob', 'token'], 'additionalProperties': False},  # 388
  {'type': 'array', 'items': 388},  # 389
  {'type': 'object', 'properties': {'bytes': 385, 'logprob': 387, 'token': 0, 'top_logprobs': 389}, 'required': ['bytes', 'logprob', 'token', 'top_logprobs'], 'additionalProperties': False},  # 390
  {'type': 'array', 'items': 390},  # 391
  {'const': 'output_text'},  # 392
  {'type': 'object', 'properties': {'annotations': 381, 'logprobs': 391, 'text': 0, 'type': 392}, 'required': ['annotations', 'text', 'type'], 'additionalProperties': False},  # 393
  {'const': 'refusal'},  # 394
  {'type': 'object', 'properties': {'refusal': 0, 'type': 394}, 'required': ['refusal', 'type'], 'additionalProperties': False},  # 395
  {'type': 'object', 'properties': {'text': 0, 'type': 240}, 'required': ['text', 'type'], 'additionalProperties': False},  # 396
  {'type': 'object', 'properties': {'detail': 109, 'file_id': 49, 'image_url': 49, 'prompt_cache_breakpoint': 102, 'type': 125}, 'required': ['detail', 'file_id', 'image_url', 'type'], 'additionalProperties': False},  # 397
  {'anyOf': [104, 111, 114, 393, 395, 396, 78, 75, 397]},  # 398
  {'type': 'array', 'items': 398},  # 399
  {'const': 'commentary'},  # 400
  {'const': 'final_answer'},  # 401
  {'anyOf': [2, 400, 401]},  # 402
  {'const': 'user'},  # 403
  {'const': 'assistant'},  # 404
  {'const': 'system'},  # 405
  {'const': 'developer'},  # 406
  {'const': 'unknown'},  # 407
  {'const': 'critic'},  # 408
  {'const': 'discriminator'},  # 409
  {'const': 'tool'},  # 410
  {'enum': ['user', 'assistant', 'system', 'developer', 'unknown', 'critic', 'discriminator', 'tool']},  # 411
  {'const': 'message'},  # 412
  {'type': 'object', 'properties': {'content': 399, 'id': 0, 'phase': 402, 'role': 411, 'status': 52, 'type': 412}, 'required': ['content', 'id', 'role', 'status', 'type'], 'additionalProperties': False},  # 413
  {'const': 'function_call'},  # 414
  {'type': 'object', 'properties': {'arguments': 0, 'async': 120, 'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'name': 0, 'namespace': 0, 'status': 52, 'type': 414}, 'required': ['arguments', 'call_id', 'id', 'name', 'status', 'type'], 'additionalProperties': False},  # 415
  {'anyOf': [2, 107, 286, 287]},  # 416
  {'anyOf': [2, 107, 289, 290]},  # 417
  {'const': 'input'},  # 418
  {'const': 'output'},  # 419
  {'enum': ['input', 'output', 'unknown']},  # 420
  {'type': 'object', 'properties': {'categories': 1, 'moderation_stage': 420}, 'required': ['categories', 'moderation_stage'], 'additionalProperties': False},  # 421
  {'type': 'object', 'properties': {'code': 49, 'message': 0, 'moderation_details': 421, 'param': 49, 'type': 0}, 'required': ['code', 'message', 'param', 'type'], 'additionalProperties': False},  # 422
  {'anyOf': [2, 306, 307, 308]},  # 423
  {'anyOf': [2, 105, 106, 107, 186, 310, 311]},  # 424
  {'anyOf': [2, 0, 313, 314, 315]},  # 425
  {'const': 'generating'},  # 426
  {'enum': ['in_progress', 'completed', 'failed', 'generating']},  # 427
  {'const': 'image_generation_call'},  # 428
  {'type': 'object', 'properties': {'action': 416, 'background': 417, 'error': 422, 'id': 0, 'output_format': 423, 'quality': 424, 'result': 49, 'revised_prompt': 49, 'size': 425, 'status': 427, 'type': 428}, 'required': ['id', 'result', 'status', 'type'], 'additionalProperties': False},  # 429
  {'const': 'additional_tools'},  # 430
  {'type': 'object', 'properties': {'id': 0, 'role': 411, 'tools': 327, 'type': 430}, 'required': ['id', 'role', 'tools', 'type'], 'additionalProperties': False},  # 431
  {'const': 'none'},  # 432
  {'const': 'minimal'},  # 433
  {'anyOf': [2, 105, 106, 186, 310, 311, 432, 433]},  # 434
  {'type': 'object', 'properties': {'effort': 434}, 'required': [], 'additionalProperties': False},  # 435
  {'const': 'json_schema'},  # 436
  {'type': 'object', 'properties': {'description': 0, 'name': 0, 'schema': 140, 'strict': 142, 'type': 436}, 'required': ['name', 'schema', 'type'], 'additionalProperties': False},  # 437
  {'anyOf': [241, 437]},  # 438
  {'type': 'object', 'properties': {'format': 438}, 'required': ['format'], 'additionalProperties': False},  # 439
  {'const': 'configuration_update'},  # 440
  {'type': 'object', 'properties': {'id': 0, 'reasoning': 435, 'text': 439, 'type': 440}, 'required': ['id', 'type'], 'additionalProperties': False},  # 441
  {'type': 'object', 'properties': {'call_id': 0, 'code': 0, 'fingerprint': 0, 'id': 0, 'type': 95}, 'required': ['call_id', 'code', 'fingerprint', 'id', 'type'], 'additionalProperties': False},  # 442
  {'enum': ['completed', 'incomplete']},  # 443
  {'const': 'program_output'},  # 444
  {'type': 'object', 'properties': {'call_id': 0, 'id': 0, 'result': 0, 'status': 443, 'type': 444}, 'required': ['call_id', 'id', 'result', 'status', 'type'], 'additionalProperties': False},  # 445
  {'const': 'exec'},  # 446
  {'type': 'object', 'properties': {'command': 1, 'env': 272, 'timeout_ms': 332, 'type': 446, 'user': 49, 'working_directory': 49}, 'required': ['command', 'env', 'type'], 'additionalProperties': False},  # 447
  {'const': 'local_shell_call'},  # 448
  {'type': 'object', 'properties': {'action': 447, 'call_id': 0, 'id': 0, 'status': 52, 'type': 448}, 'required': ['action', 'call_id', 'id', 'status', 'type'], 'additionalProperties': False},  # 449
  {'anyOf': [2, 12, 13, 14]},  # 450
  {'const': 'local_shell_call_output'},  # 451
  {'type': 'string', 'minLength': 1},  # 452
  {'type': 'object', 'properties': {'id': 0, 'output': 0, 'status': 450, 'type': 451, 'call_id': 452}, 'required': ['id', 'output', 'type', 'call_id'], 'additionalProperties': False},  # 453
  {'type': 'object', 'properties': {'annotations': 130, 'description': 49, 'input_schema': 130, 'name': 0}, 'required': ['input_schema', 'name'], 'additionalProperties': False},  # 454
  {'type': 'array', 'items': 454},  # 455
  {'const': 'mcp_list_tools'},  # 456
  {'type': 'object', 'properties': {'error': 49, 'id': 0, 'server_label': 0, 'tools': 455, 'type': 456}, 'required': ['id', 'server_label', 'tools', 'type'], 'additionalProperties': False},  # 457
  {'const': 'mcp_approval_request'},  # 458
  {'type': 'object', 'properties': {'arguments': 0, 'id': 0, 'name': 0, 'server_label': 0, 'type': 458}, 'required': ['arguments', 'id', 'name', 'server_label', 'type'], 'additionalProperties': False},  # 459
  {'const': 'mcp_approval_response'},  # 460
  {'type': 'object', 'properties': {'approval_request_id': 0, 'approve': 180, 'id': 0, 'reason': 49, 'type': 460, 'request_id': 0}, 'required': ['approval_request_id', 'approve', 'id', 'type', 'request_id'], 'additionalProperties': False},  # 461
  {'const': 'mcp_protocol_error'},  # 462
  {'type': 'object', 'properties': {'code': 3, 'message': 0, 'type': 462}, 'required': ['code', 'message', 'type'], 'additionalProperties': False},  # 463
  {'const': 'mcp_tool_execution_error'},  # 464
  {'type': 'object', 'properties': {'content': 130, 'type': 464}, 'required': ['content', 'type'], 'additionalProperties': False},  # 465
  {'const': 'http_error'},  # 466
  {'type': 'object', 'properties': {'code': 3, 'message': 0, 'type': 466}, 'required': ['code', 'message', 'type'], 'additionalProperties': False},  # 467
  {'anyOf': [2, 463, 465, 467]},  # 468
  {'const': 'calling'},  # 469
  {'enum': ['in_progress', 'completed', 'incomplete', 'failed', 'calling']},  # 470
  {'const': 'mcp_call'},  # 471
  {'type': 'object', 'properties': {'approval_request_id': 49, 'arguments': 0, 'error': 468, 'id': 0, 'name': 0, 'output': 49, 'server_label': 0, 'status': 470, 'type': 471}, 'required': ['arguments', 'id', 'name', 'server_label', 'type'], 'additionalProperties': False},  # 472
  {'anyOf': [393, 395]},  # 473
  {'type': 'array', 'items': 473},  # 474
  {'type': 'object', 'properties': {'content': 474, 'id': 0, 'phase': 402, 'role': 404, 'status': 52, 'type': 412}, 'required': ['content', 'id', 'role', 'status', 'type'], 'additionalProperties': False},  # 475
  {'type': 'object', 'properties': {'arguments': 0, 'async': 120, 'call_id': 0, 'caller': 97, 'id': 0, 'name': 0, 'namespace': 0, 'status': 52, 'type': 414}, 'required': ['arguments', 'call_id', 'name', 'type'], 'additionalProperties': False},  # 476
  {'anyOf': [468, 0]},  # 477
  {'type': 'object', 'properties': {'approval_request_id': 49, 'arguments': 0, 'error': 477, 'id': 0, 'name': 0, 'output': 49, 'server_label': 0, 'status': 470, 'type': 471}, 'required': ['arguments', 'id', 'name', 'server_label', 'type'], 'additionalProperties': False},  # 478
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'created_by': 0, 'id': 0, 'output': 117, 'status': 52, 'type': 118}, 'required': ['call_id', 'id', 'output', 'status', 'type'], 'additionalProperties': False},  # 479
  {'enum': ['user', 'assistant', 'system', 'developer']},  # 480
  {'type': 'object', 'properties': {'content': 117, 'phase': 402, 'role': 480, 'type': 412}, 'required': ['content', 'role'], 'additionalProperties': False},  # 481
  {'enum': ['user', 'system', 'developer']},  # 482
  {'type': 'object', 'properties': {'content': 116, 'role': 482, 'status': 52, 'type': 412}, 'required': ['content', 'role'], 'additionalProperties': False},  # 483
  {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,128}(?![\\s\\S])'},  # 484
  {'type': 'object', 'properties': {'content': 116, 'role': 482, 'status': 52, 'type': 412, 'id': 484, 'phase': 2}, 'required': ['type', 'id', 'role', 'content', 'status'], 'additionalProperties': False},  # 485
  {'anyOf': [19, 54, 73, 81, 92, 119, 122, 124, 129, 135, 329, 331, 337, 346, 356, 359, 413, 415, 429, 431, 441, 442, 445, 449, 453, 457, 459, 461, 472]},  # 486
  {'allOf': [485, 486]},  # 487
  {'enum': ['input_text', 'input_image', 'input_file']},  # 488
  {'properties': {'type': 488}},  # 489
  {'type': 'array', 'minItems': 1, 'items': 489},  # 490
  {'allOf': [116, 490]},  # 491
  {'type': 'object', 'properties': {'content': 491, 'role': 404, 'status': 52, 'type': 412, 'id': 484, 'phase': 402}, 'required': ['type', 'id', 'role', 'content', 'status'], 'additionalProperties': False},  # 492
  {'allOf': [492, 486]},  # 493
  {'anyOf': [481, 483, 475, 487, 493]},  # 494
  {'type': 'object', 'properties': {'file_id': 0, 'filename': 0, 'index': 3, 'type': 364}, 'required': ['file_id', 'filename', 'index', 'type'], 'additionalProperties': False},  # 495
  {'type': 'object', 'properties': {'end_index': 3, 'start_index': 3, 'title': 0, 'type': 368, 'url': 0}, 'required': ['end_index', 'start_index', 'title', 'type', 'url'], 'additionalProperties': False},  # 496
  {'type': 'object', 'properties': {'container_id': 0, 'end_index': 3, 'file_id': 0, 'filename': 0, 'start_index': 3, 'type': 376}, 'required': ['container_id', 'end_index', 'file_id', 'filename', 'start_index', 'type'], 'additionalProperties': False},  # 497
  {'type': 'object', 'properties': {'file_id': 0, 'index': 3, 'type': 378}, 'required': ['file_id', 'index', 'type'], 'additionalProperties': False},  # 498
  {'anyOf': [495, 496, 497, 498]},  # 499
  {'type': 'array', 'items': 499},  # 500
  {'type': 'object', 'properties': {'bytes': 382, 'logprob': 3, 'token': 0}, 'required': ['bytes', 'logprob', 'token'], 'additionalProperties': False},  # 501
  {'type': 'array', 'items': 501},  # 502
  {'type': 'object', 'properties': {'bytes': 382, 'logprob': 3, 'token': 0, 'top_logprobs': 502}, 'required': ['bytes', 'logprob', 'token', 'top_logprobs'], 'additionalProperties': False},  # 503
  {'type': 'array', 'items': 503},  # 504
  {'type': 'object', 'properties': {'annotations': 500, 'logprobs': 504, 'text': 0, 'type': 392}, 'required': ['annotations', 'text', 'type'], 'additionalProperties': False},  # 505
  {'anyOf': [505, 395]},  # 506
  {'type': 'array', 'items': 506},  # 507
  {'type': 'object', 'properties': {'content': 507, 'id': 0, 'phase': 402, 'role': 404, 'status': 52, 'type': 412}, 'required': ['content', 'id', 'role', 'status', 'type'], 'additionalProperties': False},  # 508
  {'anyOf': [2, 102]},  # 509
  {'type': 'object', 'properties': {'prompt_cache_breakpoint': 509, 'text': 0, 'type': 103}, 'required': ['text', 'type'], 'additionalProperties': False},  # 510
  {'anyOf': [2, 105, 106, 107, 108]},  # 511
  {'type': 'object', 'properties': {'detail': 511, 'file_id': 49, 'image_url': 49, 'prompt_cache_breakpoint': 509, 'type': 110}, 'required': ['type'], 'additionalProperties': False},  # 512
  {'type': 'object', 'properties': {'detail': 112, 'file_data': 49, 'file_id': 49, 'file_url': 49, 'filename': 49, 'prompt_cache_breakpoint': 509, 'type': 113}, 'required': ['type'], 'additionalProperties': False},  # 513
  {'anyOf': [510, 512, 513]},  # 514
  {'type': 'array', 'items': 514},  # 515
  {'anyOf': [0, 515]},  # 516
  {'const': 'spawn_agent'},  # 517
  {'const': 'interrupt_agent'},  # 518
  {'const': 'list_agents'},  # 519
  {'const': 'send_message'},  # 520
  {'const': 'followup_task'},  # 521
  {'const': 'wait_agent'},  # 522
  {'enum': ['spawn_agent', 'interrupt_agent', 'list_agents', 'send_message', 'followup_task', 'wait_agent']},  # 523
  {'type': 'object', 'properties': {'agent_name': 0}, 'required': ['agent_name'], 'additionalProperties': False},  # 524
  {'anyOf': [2, 524]},  # 525
  {'const': 'multi_agent_call'},  # 526
  {'type': 'object', 'properties': {'action': 523, 'agent': 525, 'arguments': 0, 'call_id': 0, 'id': 49, 'type': 526}, 'required': ['action', 'arguments', 'call_id', 'type'], 'additionalProperties': False},  # 527
  {'required': ['id'], 'properties': {'id': 484}},  # 528
  {'allOf': [527, 528]},  # 529
  {'anyOf': [365, 371, 377]},  # 530
  {'type': 'array', 'items': 530},  # 531
  {'type': 'object', 'properties': {'annotations': 531, 'text': 0, 'type': 392}, 'required': ['text', 'type'], 'additionalProperties': False},  # 532
  {'type': 'array', 'items': 532},  # 533
  {'const': 'multi_agent_call_output'},  # 534
  {'type': 'object', 'properties': {'action': 523, 'agent': 525, 'call_id': 0, 'id': 49, 'output': 533, 'type': 534}, 'required': ['action', 'call_id', 'output', 'type'], 'additionalProperties': False},  # 535
  {'allOf': [535, 528]},  # 536
  {'type': 'object', 'properties': {'agent': 525, 'content': 474, 'id': 0, 'phase': 402, 'role': 404, 'status': 52, 'type': 412}, 'required': ['content', 'id', 'role', 'status', 'type'], 'additionalProperties': False},  # 537
  {'allOf': [537, 528]},  # 538
  {'type': 'object', 'properties': {'commands': 1, 'max_output_length': 332, 'timeout_ms': 332}, 'required': ['commands'], 'additionalProperties': False},  # 539
  {'anyOf': [2, 234, 236]},  # 540
  {'type': 'object', 'properties': {'action': 539, 'call_id': 0, 'caller': 97, 'environment': 540, 'id': 49, 'status': 450, 'type': 336}, 'required': ['action', 'call_id', 'type'], 'additionalProperties': False},  # 541
  {'type': 'object', 'properties': {'outcome': 342, 'stderr': 0, 'stdout': 0}, 'required': ['outcome', 'stderr', 'stdout'], 'additionalProperties': False},  # 542
  {'type': 'array', 'items': 542},  # 543
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'id': 49, 'max_output_length': 332, 'output': 543, 'status': 450, 'type': 345}, 'required': ['call_id', 'output', 'type'], 'additionalProperties': False},  # 544
  {'type': 'object', 'properties': {'id': 0, 'output': 0, 'status': 450, 'type': 451, 'call_id': 452}, 'required': ['id', 'output', 'type'], 'additionalProperties': False},  # 545
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'id': 49, 'operation': 353, 'status': 354, 'type': 355}, 'required': ['call_id', 'operation', 'status', 'type'], 'additionalProperties': False},  # 546
  {'type': 'object', 'properties': {'call_id': 0, 'caller': 97, 'id': 49, 'output': 49, 'status': 357, 'type': 358}, 'required': ['call_id', 'status', 'type'], 'additionalProperties': False},  # 547
  {'anyOf': [2, 51]},  # 548
  {'type': 'object', 'properties': {'acknowledged_safety_checks': 548, 'call_id': 0, 'id': 49, 'output': 126, 'status': 450, 'type': 128}, 'required': ['call_id', 'output', 'type'], 'additionalProperties': False},  # 549
  {'type': 'object', 'properties': {'action': 333, 'call_id': 0, 'caller': 97, 'created_by': 0, 'environment': 540, 'id': 0, 'status': 52, 'type': 336}, 'required': ['action', 'call_id', 'environment', 'id', 'status', 'type'], 'additionalProperties': False},  # 550
)
# END generated conversation shapes


def _conversation_shape(value, index, arrays=list):
    """Follow the static, acyclic wire union. Never interpret a supplied schema."""
    node = _CONVERSATION_NODES[index]
    if not node:
        return True  # Arbitrary JSON, including tool-defined payloads.
    if 'const' in node:
        return _write_value_matches(value, node['const'])
    if 'enum' in node and not any(_write_value_matches(value, v) for v in node['enum']):
        return False
    if 'anyOf' in node and not any(_conversation_shape(value, i, arrays) for i in node['anyOf']):
        return False
    if 'allOf' in node and not all(_conversation_shape(value, i, arrays) for i in node['allOf']):
        return False
    if 'if' in node and _conversation_shape(value, node['if'], arrays):
        return _conversation_shape(value, node['then'], arrays)
    kind = node.get('type')
    if isinstance(value, Mapping):
        if kind not in (None, 'object') or any(k not in value for k in node.get('required', ())):
            return False
        props = node.get('properties', {})
        if 'type' in props and 'type' in value and not _conversation_shape(value['type'], props['type'], arrays):
            return False
        for key, child in value.items():
            if key == 'type' and key in props:
                continue
            rule = props.get(key, node.get('additionalProperties'))
            if rule is False or (rule is not None and not _conversation_shape(child, rule, arrays)):
                return False
        return True
    if isinstance(value, arrays):
        if kind not in (None, 'array') or not node.get('minItems', 0) <= len(value) <= node.get('maxItems', len(value)):
            return False
        if 'items' in node and not all(_conversation_shape(v, node['items'], arrays) for v in value):
            return False
        if node.get('uniqueItems') and len(value) != len(set(value)):
            return False  # The generator restricts this to scalar enums.
        return 'contains' not in node or any(_conversation_shape(v, node['contains'], arrays) for v in value)
    if isinstance(value, str):
        if kind not in (None, 'string') or len(value) < node.get('minLength', 0):
            return False
        limit = node.get('x-q4t-max-utf8-bytes')
        if limit is not None and (len(value) > limit or re.search(r'[\ud800-\udfff]', value)
                                  or len(value.encode()) > limit):
            return False
        return 'pattern' not in node or re.fullmatch(node['pattern'], value) is not None
    if type(value) in (float, int):
        if kind not in (None, 'number', 'integer') or (type(value) is float and not math.isfinite(value)):
            return False
        return ((kind != 'integer' or type(value) is int or value.is_integer())
                and node.get('minimum', value) <= value <= node.get('maximum', value))
    return (value is None and kind in (None, 'null')) or (type(value) is bool and kind in (None, 'boolean'))


_REFERENCE_BASE64 = re.compile(r'[A-Za-z0-9+/]*={0,2}')


def _reference_data(value, image):
    """Check inline metadata and padding without decoding another media copy."""
    offset = 0
    if value.startswith('data:'):
        end = value.find(',', 5, 321)
        if end < 0:
            return False
        header = value[5:end]
        if image:
            if not re.fullmatch(r'image/(png|jpeg|gif|webp);base64', header):
                return False
        else:
            mime = re.fullmatch(r'([a-z0-9+.-]+/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64',
                                header, re.ASCII | re.IGNORECASE)
            if not mime or len(mime[1]) > 255:
                return False
        offset = end + 1
    length = len(value) - offset
    if not length:
        return not image
    if length % 4 or not _REFERENCE_BASE64.fullmatch(value, offset):
        return False
    if value.endswith('=='):
        return value[-3] in 'AQgw'
    return not value.endswith('=') or value[-2] in 'AEIMQUYcgkosw048'


def _reference_media(part, mask, function_input=False):
    def supplied(key):
        return key in part and not (function_input and part[key] is None)

    image = part['type'] == 'input_image'
    fields = ('image_url', 'file_id') if image else ('file_data', 'file_id', 'file_url')
    if set(part) - set(fields) - {'type', 'detail', 'prompt_cache_breakpoint'} - (
            set() if image else {'filename'}):
        return False
    if image:
        if (not function_input or 'detail' in part) and part.get('detail') not in (
                'auto', 'low', 'high', 'original'):
            return False
    else:
        if 'detail' in part and part['detail'] not in ('auto', 'high', 'low'):
            return False
        if supplied('filename') and (not _short_text(part['filename'], 1024) or
                                     re.search(r'[\x00-\x1f\x7f]', part['filename'])):
            return False
        if any(supplied(k) and not isinstance(part[k], str) for k in ('file_data', 'file_url')):
            return False
    if image and mask and part.get('file_id') is None:
        return 'image_url' in part and part['image_url'] is None
    return _reference_source(part, fields, image)


def _reference_source(part, fields, image):
    selected = [key for key in fields if part.get(key) is not None]
    if len(selected) != 1 or not isinstance(value := part[selected[0]], str):
        return False
    if selected[0] == 'file_id':
        return re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value) is not None
    if selected[0] == 'file_url' or (image and value.startswith(('http://', 'https://'))):
        authority = re.match(r'https?://([^/?#]+)', value)
        return bool(authority and '@' not in authority[1] and len(value) <= 8192 and
                    _short_text(value, 8192) and not re.search(r'[\x00-\x20\x7f\\]', value))
    return _reference_data(value, image)


_SCREENSHOT_URL = 'computer_call_output.output.image_url'


def _check_returned_screenshot(shot, projection, rid):
    selected = projection is not None and _SCREENSHOT_URL in projection
    if (not _screenshot_source(shot, allow_hidden=not selected)
            or (projection is not None and not selected and 'image_url' in shot)):
        raise ResponseStreamProtocolError('Invalid historical tool result screenshot', rid)


def _screenshot_source(output, allow_hidden=False):
    # Projection removes the URL key. Explicit submissions still require
    # one valid source before projection, even when the lookup hides it.
    if not isinstance(output, Mapping) or output.get('type') != 'computer_screenshot':
        return False
    if allow_hidden and len(output) == 1:
        return True
    return len(output) == 2 and _reference_source(output, ('image_url', 'file_id'), True)


_WRITE_TOOLS = (*_CALL_TYPES, 'function_call_output', 'custom_tool_call_output',
                'computer_call', 'computer_call_output',
                'shell_call', 'shell_call_output', 'apply_patch_call', 'apply_patch_call_output',
                'local_shell_call', 'local_shell_call_output',
                'mcp_approval_request', 'mcp_approval_response')


def _write_inferred_targets(rows, inferred, history, *, resolve=False):
    # A later implicit result can prove that a second candidate was already
    # pending at an earlier match. Keep unobserved names and namespaces
    # unknown: they match wildcards but need not match an explicit selector.
    pending = {key: (_field(row.get('caller'), 'caller_id'), row.get('name'), row.get('namespace'))
               for key, row in history.items()}
    seen = set(history)
    # PendingFunctions checks consistency only up to the last inference.
    for i, row in enumerate(rows[:max(inferred) + 1]):
        key = row.get('call_id')
        if not key and not (resolve and i in inferred):
            continue
        owner = _field(row.get('caller'), 'caller_id')
        if row['type'] in _CALL_TYPES:
            if key in seen:
                return False
            seen.add(key)
            if (row['type'] == 'function_call' and row.get('status', 'completed') == 'completed'
                    and owner != '' and row.get('name')):
                pending[key] = (owner, row['name'], row.get('namespace', ''))
        elif row['type'] == 'function_call_output':
            if i in inferred:
                name, space = row.get('name'), row.get('namespace')
                matches = [k for k, (parent, n, ns) in pending.items()
                           if parent == owner and (name is None or name == n) and (space is None or space == ns)]
                if resolve and len(matches) == 1:
                    key = row['call_id'] = matches[0]
                if owner == '' or name == '' or matches != [key]:
                    return False
            if key in pending and pending.pop(key)[0] != owner:
                return False
    return True


def _write_tool_pairs(rows, sources=None):
    # Explicit outputs can precede calls. Existing items can restore an
    # original target. Only a fresh, implicit output proves a pending call.
    calls, history = {}, {}
    seen, inferred = set(), set()
    for i, row in enumerate(rows):
        if row['type'] in _CALL_TYPES:
            key = row['call_id']
            seen.add(key)
            if _field(row.get('caller'), 'type') != 'program':
                calls[key] = None if key in calls else row
        elif (sources is not None and row['type'] == 'function_call_output'
              and sources[i].get('id') is None and sources[i].get('call_id') is None):
            inferred.add(i)
            if row['call_id'] not in seen:
                history[row['call_id']] = row
    if inferred and not _write_inferred_targets(rows, inferred, history):
        return False
    for row in rows:
        if row['type'] not in ('function_call_output', 'custom_tool_call_output'):
            continue
        key = row['call_id']
        # A proven off-page direct call cannot bind twice. Public program
        # fragments do not establish private invocation-time bindings.
        if (key in history and _field(history[key].get('caller'), 'type') != 'program'
                and (key in calls or row['id'] != history[key]['id'])):
            return False
        if key not in calls:
            continue  # Archival fragments need not include the original call.
        call = calls[key]
        if (call is None or row['type'] != call['type'] + '_output'
                or _field(row.get('caller'), 'type') == 'program'
                or any(k in row and row[k] != call.get(k, '') for k in ('name', 'namespace'))):
            return False
        calls[key] = None  # Ambiguous and already answered IDs cannot bind.
    return True


def _response_reference(item):
    if item['type'] == 'shell_call':
        return _conversation_shape(item, _STORED_SHELL_SHAPE)
    if item['type'] != 'function_call_output':
        return _write_reference(item, ())
    # Keep the envelope checks, but use the Responses input union for parts.
    # Conversation appends have different image and nullable field rules.
    output = item.get('output')
    return (_write_reference(dict(item, output=''), ())
            and _conversation_shape(output, _FUNCTION_RESULT_SHAPE)
            and _valid_result_media(output, function_input=True))


def _write_reference(item, includes):
    kind = item['type']
    shape = _CONVERSATION_SHAPES.get(kind)
    if shape is None or not _conversation_shape(item, shape):
        return False
    # Receipt-specific invariants beyond the generic SDK shapes.
    if kind in ('web_search_call', 'computer_call'):
        return _stored_tool_json(item)
    if kind == 'computer_call_output':
        return _stored_tool_json(item) and _screenshot_source(item['output'], _SCREENSHOT_URL not in includes)
    if kind == 'mcp_approval_response':
        return item['request_id'] == item['approval_request_id']
    if kind == 'function_call_output' and 'call_id' not in item:
        return False  # Storage resolves the target before publication.
    if kind not in ('message', 'function_call_output', 'custom_tool_call_output'):
        return True
    parts = item['content'] if kind == 'message' else item['output']
    if isinstance(parts, str):
        return True
    mask = kind == 'message' and 'message.input_image.image_url' not in includes
    return all(_reference_media(part, mask) for part in parts
               if part['type'] in ('input_image', 'input_file'))


def _write_item_matches(item, source, includes, prior=(), sealed=False):
    # Existing request validators pass an empty prefix positionally. Target
    # inference needs the full page and runs in _write_tool_pairs instead.
    kind = source.get('type') or ('message' if 'role' in source else 'item_reference')
    if ((kind == 'item_reference' or item['type'] == 'web_search_call' or item['type'] in _WRITE_TOOLS)
            and not _write_reference(item, includes)):
        return False
    if kind == 'item_reference':
        # A reference only binds the ID. The public view must still be redacted.
        visible = dict(item)
        return (source.get('type') in (None, 'item_reference') and source.keys() <= {'id', 'type'}
                and item['id'] == source.get('id')
                and _write_projection(visible, includes)
                and _write_value_matches(item, visible))
    if kind == 'compaction_trigger':
        opaque = item.get('encrypted_content')
        return (item['type'] == 'compaction' and isinstance(opaque, str)
                and opaque.startswith('q4tc1:' + item['id'] + ':q4t1:'))
    if item['type'] != kind:
        return False
    # Match CanonicalItem followed by ProjectStoredItem. The original body
    # also belongs to the SDK and must never be modified during validation.
    expected = dict(source, type=kind)
    if expected.get('id') is None:
        expected['id'] = item['id']
    if kind in ('message', 'function_call', 'function_call_output', 'computer_call_output',
                'tool_search_call', 'tool_search_output', 'shell_call', 'shell_call_output'):
        if expected.get('status') is None:
            expected['status'] = 'completed'
    if kind == 'message':
        # Check the original wire form before adding status or converting
        # text. Old short messages can have phases that new writes reject.
        # The SDK sends nested tuples as arrays. Only allow them on input.
        if not (_conversation_shape(source, _APPEND_MESSAGE_SHAPE, (list, tuple))
                and _write_reference(item, includes)):
            # Exact historical outputs predate the metadata bounds. Require
            # the old SDK shape on both sides and compare the projection below.
            if not (_conversation_shape(source, _LEGACY_RECEIPT_MESSAGE, (list, tuple))
                    and _conversation_shape(item, _LEGACY_RECEIPT_MESSAGE)):
                return False
        parts = expected['content']
        # Hiding image URLs could erase evidence of a second source.
        if ('message.input_image.image_url' not in includes and isinstance(parts, (list, tuple))
                and any(p['type'] == 'input_image' and not _reference_media(p, False) for p in parts)):
            return False
    if kind == 'function_call_output':
        for field in ('name', 'namespace'):
            if expected.get(field) is None:
                expected.pop(field, None)
        if expected.get('call_id') is None:
            if not item.get('call_id'):  # The public shape already requires a string.
                return False
            expected['call_id'] = item['call_id']
    elif kind in ('tool_search_call', 'tool_search_output'):
        if expected.get('execution') is None:
            expected['execution'] = 'client'
        expected.setdefault('call_id', None)
    elif kind == 'shell_call':
        if not isinstance(source.get('action'), Mapping):
            return False
        expected.setdefault('environment', None)
        expected['action'] = dict(source['action'])
        expected['action'].setdefault('max_output_length', None)
        expected['action'].setdefault('timeout_ms', None)
    elif kind == 'shell_call_output':
        expected.setdefault('max_output_length', None)
    elif kind == 'mcp_approval_response':
        expected.setdefault('request_id', source.get('approval_request_id'))
    elif (kind == 'mcp_call' and sealed and source.get('status') == 'failed'
          and isinstance(source.get('error'), str) and isinstance(item.get('error'), Mapping)):
        _json_object(source['error'], None, 'MCP receipt', exact=False)
        expected['error'] = json.loads(source['error'])
    elif kind == 'computer_call':
        if source.get('id') is None:
            return False
    elif kind == 'computer_call_output':
        # Only the public historical view includes failed and created_by.
        if ('created_by' in source or source.get('status') == 'failed'
                or not _screenshot_source(source.get('output'))):
            return False
        if expected.get('acknowledged_safety_checks') is None:
            expected.pop('acknowledged_safety_checks', None)
    elif kind == 'local_shell_call_output' and 'call_id' not in source:
        # An explicit stored ID can restore a different historical target.
        target = item.get('call_id')
        if not isinstance(target, str) or not target:
            return False
        expected['call_id'] = target if source.get('id') is not None else item['id']
    elif source.get('id') is not None and kind in ('code_interpreter_call', 'web_search_call'):
        # A saved item can restore logs or web images absent from the input.
        field = 'outputs' if kind == 'code_interpreter_call' else 'results'
        if source.get(field) is None and field in item:
            if item[field] is not None and not isinstance(item[field], list):
                return False
            expected[field] = item[field]
    return _write_projection(expected, includes) and _write_value_matches(item, expected)


def _chat_reader():
    if __package__ and '.' in __package__:
        from ..examples import chat_client
        return chat_client
    # A standalone import may expose only tools/serve_responses on sys.path.
    # Resolve both Chat and its relative imports from this same delivery.
    from importlib import import_module
    from pathlib import Path
    from types import ModuleType

    home = Path(__file__).resolve().parents[1] / 'examples'
    name = '_q4t_examples_' + hashlib.sha256(bytes(home)).hexdigest()
    package = ModuleType(name)
    package.__path__ = [str(home)]
    sys.modules.setdefault(name, package)
    return import_module('.chat_client', name)


def _stored_tool_json(value, *, local=False):
    # Search arguments, schemas and environment maps can contain arbitrary keys.
    if isinstance(value, str):
        return not re.search(r'[\ud800-\udfff]', value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _stored_tool_json(k) and _stored_tool_json(v, local=local)
                   for k, v in value.items())
    if isinstance(value, list) or local and isinstance(value, tuple):
        return all(_stored_tool_json(v, local=local) for v in value)
    if local and type(value) is Decimal:
        return value.is_finite()
    return value is None or type(value) in (bool, int) or (type(value) is float and math.isfinite(value))


def _stored_tool_item(item, includes=()):
    """Require a public conversation entry, including any resolved target."""
    discovery = (*_SEARCH_TYPES, 'additional_tools')
    if (not isinstance(item, dict) or item.get('type') not in (*_WRITE_TOOLS, *discovery)
            or not isinstance(item.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', item['id'])
            or not _stored_tool_json(item) or not _write_reference(item, includes)):
        return False
    if item['type'] in discovery:
        # Storage allows fragments and nullable search IDs. Require the
        # already public declaration, never a copy containing private fields.
        visible = dict(item)
        return _write_projection(visible, ()) and _write_value_matches(item, visible)
    if item['type'] in ('mcp_approval_request', 'computer_call', 'computer_call_output'):
        return True
    if item['type'] == 'mcp_approval_response':
        return bool(item['approval_request_id'])
    # Historical targets are not subject to the generation input byte limit.
    return bool(item['call_id'])


def _write_original_tools(append, items, originals, includes):
    if originals is None:
        return {}
    invalid = ResponseStreamProtocolError('Invalid original tool items for append lookup', None)
    if not append or not isinstance(originals, (list, tuple)) or not 1 <= len(originals) <= len(items):
        raise invalid
    # Only caller-retained rows for this append. A lookup cannot authenticate
    # the caller's local history or supply an original record to itself.
    saved = {}
    for row in originals:
        try:
            if not _stored_tool_item(row, includes) or row['id'] in saved:
                raise invalid
            saved[row['id']] = deepcopy(row)
        except RecursionError:
            raise invalid from None
        matches = [source for source in items if source.get('id') == row['id']]
        if len(matches) != 1:
            raise invalid
        source = matches[0]
        # Compare an explicit source with all the caller's evidence first.
        # Only the projection for the original URL should match the receipt.
        compare = includes
        if row['type'] == 'computer_call_output' and 'image_url' in row['output']:
            compare = includes | {_SCREENSHOT_URL}
        if source.get('type') in (None, 'item_reference'):
            if set(source) - {'type', 'id'}:
                raise invalid
        elif source.get('type') != row['type'] or not _write_item_matches(row, source, compare):
            raise invalid
        if row['type'] == 'computer_call_output' and not _write_projection(saved[row['id']], includes):
            raise invalid
    if not _write_tool_pairs(list(saved.values())):
        raise invalid
    return saved


def _saved_message(row, includes):
    if (not isinstance(row, dict) or row.get('type') != 'message'
            or not isinstance(row.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', row['id'])
            or not _stored_tool_json(row)):
        return False
    if _conversation_shape(row, _LEGACY_RECEIPT_MESSAGE):
        # Only a caller-retained public output can attest older metadata.
        # The public view always includes the logprobs array, even if empty.
        return all(p['type'] != 'output_text' or isinstance(p.get('logprobs'), list)
                   for p in row['content'])
    if (not _conversation_shape(row, _CONVERSATION_SHAPES['message'])
            or row['role'] not in ('assistant', 'user', 'developer', 'system')):
        return False
    for part in row['content']:
        if part['type'] == 'input_text':
            continue
        masked = 'message.input_image.image_url' not in includes and part.get('image_url') is None
        if part['type'] not in ('input_image', 'input_file') or not _reference_media(part, masked):
            return False
    return True


def _write_original_messages(append, items, originals, includes, saved):
    if originals is None:
        return
    invalid = ResponseStreamProtocolError('Invalid original message items for append lookup', None)
    if (not append or not isinstance(originals, (list, tuple))
            or not 1 <= len(originals) <= len(items) - len(saved)):
        raise invalid
    for row in originals:
        try:
            if not _saved_message(row, includes) or row['id'] in saved:
                raise invalid
            matches = [source for source in items if source.get('id') == row['id']]
            if (len(matches) != 1 or matches[0].get('type') not in (None, 'item_reference')
                    or matches[0].keys() - {'id', 'type'}):
                raise invalid
            # Snapshot the expected projection before calling the SDK. The
            # saved text, image addresses and scores never enter the request.
            projected = deepcopy(row)
            if not _write_projection(projected, includes):
                raise invalid
            saved[row['id']] = projected
        except RecursionError:
            raise invalid from None


def _write_receipt(reply, route, identifier, original, includes, saved=None):
    invalid = ResponseStreamProtocolError('Stored write receipt differs from operation', None)
    if not isinstance(reply, Mapping):
        raise invalid
    if route == _WRITE_ITEM + '/items':
        rows = reply.get('data')
        if (reply.get('object') != 'list' or reply.get('has_more') is not False
                or not isinstance(rows, list) or len(rows) != len(original['items'])):
            raise invalid
        ids = []
        last_seal = max((i for i, src in enumerate(original['items'])
                         if src.get('type') == 'compaction' and src.get('encrypted_content')), default=-1)
        for i, (row, source) in enumerate(zip(rows, original['items'])):
            if (not isinstance(row, Mapping) or not isinstance(row.get('id'), str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', row['id']) or row['id'] in ids
                    or not _short_text(row.get('type'), 128)):
                raise invalid
            retained = saved.get(row['id']) if saved else None
            if retained is not None and not _write_value_matches(row, retained):
                raise invalid
            if retained is not None and retained['type'] == 'message':
                # The original is bound to a unique reference. Also bind
                # its position, including in a mixed message/tool page.
                if source.get('id') != row['id']:
                    raise invalid
            elif not _write_item_matches(row, source, includes, sealed=i < last_seal):
                raise invalid
            ids.append(row['id'])
        if (not _write_tool_pairs(rows, original['items']) or reply.get('first_id') != (ids[0] if ids else '') or
                reply.get('last_id') != (ids[-1] if ids else '')):
            raise invalid
    else:
        chat = route == _WRITE_CHAT
        metadata = original.get('metadata')
        if metadata is None and not chat:
            metadata = {}
        view = reply
        if chat:
            reader = _chat_reader()
            try:
                # Validate a projection. The caller gets its original receipt,
                # including argument text, choice order and SDK number types.
                view = reader._chat_numbers(reply)
                reader._parsed_completion(view, preserve_tool_arguments=True)
            except (reader.ProtocolError, reader.RemoteError) as error:
                raise invalid from error
        if (reply.get('object') != ('chat.completion' if chat else 'conversation')
                or not _valid_sequence(view.get('created' if chat else 'created_at'))
                or 'metadata' not in reply or reply['metadata'] != metadata
                or (identifier is not None and reply.get('id') != identifier)
                or (identifier is None and (not isinstance(reply.get('id'), str)
                    or not re.fullmatch(r'conv_[A-Za-z0-9_-]{1,123}', reply['id'])))):
            raise invalid
    return reply


def recover_stored_write(client, target, request, *, key, capabilities,
                         stored_tool_items=None, stored_message_items=None):
    """Keep the exact /v1 target. Bind saved tool and message entries locally."""
    options, checks = _write_lookup(target, request, key, capabilities, stored_tool_items, stored_message_items)
    reply = _recovery_client(client, check_json=True, write_receipt=True).post(target[3:], **options)
    return _write_receipt(reply, *checks)


async def recover_stored_write_async(client, target, request, *, key, capabilities,
                                     stored_tool_items=None, stored_message_items=None):
    """Async recovery with the same original /v1 target and no unmarked fallback."""
    options, checks = _write_lookup(target, request, key, capabilities, stored_tool_items, stored_message_items)
    reply = await _recovery_client(client, check_json=True, write_receipt=True).post(target[3:], **options)
    return _write_receipt(reply, *checks)


def _known_response(request, response_id, multi_agent, tool_history, approvals, legacy_queue=None, prompt_version=None,
                    *, cursor=None):
    _require_stored_id(response_id)
    if type(multi_agent) is not bool:
        raise ResponseStreamProtocolError('Invalid stored response selectors', response_id)
    original = _stored_request(request, response_id)
    options = {}
    if multi_agent:
        options['extra_headers'] = {'OpenAI-Beta': 'responses_multi_agent=v1'}
    checks = _stored_checks(original, response_id, tool_history, approvals, legacy_queue, prompt_version, multi_agent,
                            cursor=cursor)
    return options, checks


def _retrieval(request, response_id, multi_agent, include, tool_history, approvals, legacy_queue=None, prompt_version=None,
               *, cursor=None):
    options, checks = _known_response(request, response_id, multi_agent, tool_history, approvals, legacy_queue, prompt_version,
                                      cursor=cursor)
    if (not isinstance(include, (list, tuple))
            or any(not isinstance(k, str) or k not in _RETRIEVAL_FIELDS for k in include)):
        raise ResponseStreamProtocolError('Invalid stored response selectors', response_id)
    # A GET has its own projection. Cancel returns the original snapshot.
    selectors = tuple(dict.fromkeys(include))
    if selectors:
        options['include'] = list(selectors)
    checks['retrieval_include'] = selectors
    if cursor is None:
        _check_lookup_target(checks)
    return options, checks


def _retrieved(reply, checks, poll=None):
    resource = _checked_recovery(reply, checks, poll)
    return read_response_resource(resource, **checks)


def retrieve_stored_response(client, request, *, response_id, multi_agent=False, beta=False,
                             retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                             legacy_queue=None, prompt_version=None, pending=None):
    """Issue one JSON GET for a known ID. ResponsePending leaves polling to the caller."""
    options, checks = _retrieval(request, response_id, multi_agent, retrieval_include,
                                 tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    reply = _response_api(client, response_id, beta, options, checks['request']).retrieve(response_id, **options)
    return _retrieved(reply, checks, poll)


async def retrieve_stored_response_async(client, request, *, response_id, multi_agent=False, beta=False,
                                         retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                                         legacy_queue=None, prompt_version=None, pending=None):
    """Async variant of retrieve_stored_response. No implicit polling or tool execution."""
    options, checks = _retrieval(request, response_id, multi_agent, retrieval_include,
                                 tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    reply = await _response_api(client, response_id, beta, options, checks['request']).retrieve(response_id, **options)
    return _retrieved(reply, checks, poll)


def _resume(request, cursor, multi_agent, include, tool_history, approvals, legacy_queue=None, prompt_version=None):
    if not isinstance(cursor, ResponseStreamCursor):
        raise ResponseStreamProtocolError('Expected a stored Response cursor', None)
    rid = cursor.response_id
    options, checks = _retrieval(request, rid, multi_agent, include, tool_history, approvals, legacy_queue, prompt_version,
                                 cursor=cursor)
    original = checks['request']
    # For JSON creation, start at the beginning or continue a checked GET.
    # A bare sequence number supplies no evidence of that prefix.
    if cursor.terminal or (original.get('stream') is not True and (
            original.get('background') is True or not _creation_source(original)
            or not cursor._can_checkpoint)):
        raise ResponseStreamProtocolError('Expected an unfinished streaming Response', rid)
    # Check local bindings before GET, then recheck on stream entry.
    _check_queue(cursor._progress, checks['request'].get('background') is True, rid)
    context = _request_context(checks['request'], rid, cursor, checks['tool_history'],
                               checks['mcp_approval_requests'], legacy_queue=checks['legacy_queue'],
                               prompt_version=checks['prompt_version'])
    _check_lookup_target(checks, cursor, context)
    options['stream'] = True
    # Streaming GET has its own projection. Carry only the explicit padding
    # choice, independently of the beta and include selectors.
    stream_options = checks['request'].get('stream_options')
    if stream_options is not None and 'include_obfuscation' in stream_options:
        options['include_obfuscation'] = stream_options['include_obfuscation']
    if cursor.sequence_number is not None:
        options['starting_after'] = cursor.sequence_number
    checks['cursor'] = cursor
    return rid, options, checks


def resume_stored_response(client, request, *, cursor, multi_agent=False, beta=False,
                           retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                           legacy_queue=None, prompt_version=None, pending=None):
    """Read one GET stream from the last verified cursor. Never reissue the POST."""
    rid, options, checks = _resume(request, cursor, multi_agent, retrieval_include,
                                   tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending, cursor)
    reply = _response_api(client, rid, beta, options, checks['request']).retrieve(rid, **options)
    with reply as events:
        records = _check_recovery_stream(events, rid, checks['request'], options.get('starting_after'))
        terminal = _Terminal(can_retrieve=False, stored_stream=True, **checks)
        terminal.identity.update(poll[1])
        for event in events:
            terminal.accept(_recovery_event(event, checks['request'], rid, records, checks['legacy_queue']))
        return terminal.finish()


async def resume_stored_response_async(client, request, *, cursor, multi_agent=False, beta=False,
                                       retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                                       legacy_queue=None, prompt_version=None, pending=None):
    """Async variant of resume_stored_response. No implicit polling or tool execution."""
    rid, options, checks = _resume(request, cursor, multi_agent, retrieval_include,
                                   tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending, cursor)
    reply = await _response_api(client, rid, beta, options, checks['request']).retrieve(rid, **options)
    async with reply as events:
        records = _check_recovery_stream(events, rid, checks['request'], options.get('starting_after'))
        terminal = _Terminal(can_retrieve=False, stored_stream=True, **checks)
        terminal.identity.update(poll[1])
        async for event in events:
            terminal.accept(_recovery_event(event, checks['request'], rid, records, checks['legacy_queue']))
        return terminal.finish()


def _bind_output_limit(identity, resource, rid, partial, requested=None, *, observed=False):
    # Use the limit actually accepted under the issuing deployment and quota.
    # An SDK can synthesize None for a field absent from a progress event.
    key = 'max_output_tokens'
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)
    if isinstance(extra, Mapping) and key in extra:
        value = extra[key]
    elif _progress_has(resource, key):
        value = _field(resource, key)
    elif partial or (key not in identity and requested is None):
        return
    else:
        raise ResponseStreamProtocolError('Missing accepted output limit', rid)
    # A retained terminal can be parsed with parse_float=Decimal. Preserve
    # exact equality and bound the conversion before constructing an int.
    if (observed and type(value) is Decimal and value.is_finite()
            and 1 <= value < 2**31 and int(value) == value):
        value = int(value)
    if (type(value) not in (int, float) or not 1 <= value < 2**31 or int(value) != value
            or requested is not None and requested != value or identity.get(key, value) != value):
        raise ResponseStreamProtocolError('Invalid or changed accepted output limit', rid)
    identity[key] = int(value)


def _bind_response_identity(identity, resource, rid, *, partial=False, observed=False):
    _bind_output_limit(identity, resource, rid, partial, observed=observed)
    ids = _turn_ids(resource, rid)
    current = _field(_field(resource, 'reasoning'), 'context') == 'current_turn'
    if ids is not None or ((not partial or _progress_has(resource, 'created_at'))
                           and ('turns' in identity or current)):
        digest = _tool_digest(ids, rid)
        if identity.setdefault('turns', digest) != digest:
            raise ResponseStreamProtocolError('Replay changed response input transformations', rid)
    # Omitted progress fields cannot establish identity. An omitted field
    # on a full terminal must not erase a previously observed value.
    image = _resolved_image(resource, rid)
    if image is not None or not partial and 'image' in identity:
        if identity.setdefault('image', image) != image:
            raise ResponseStreamProtocolError('Replay changed response image policy', rid)
    for key in _RESPONSE_IDENTITY:
        # Compare an explicitly supplied prior terminal as a complete
        # projection. A new checkpoint only carries fields actually seen.
        if (partial or (key not in identity and not observed)) and not _progress_has(resource, key):
            continue
        value = _field(resource, key)
        if key == 'conversation' and value is not None:
            value = _field(value, 'id')
            if value is None:
                raise ResponseStreamProtocolError('Invalid response conversation', rid)
        if key == 'created_at':
            if value is not None:
                if (type(value) not in (int, float)
                        or (abs(value) > 2**53 - 1)
                        or not math.isfinite(value)):
                    raise ResponseStreamProtocolError('Invalid response timestamp', rid)
                # Python SDKs can project integer seconds as floats.
                value = struct.pack('>d', value or 0).hex()
        else:
            if value is not None and (not isinstance(value, str) or not value):
                raise ResponseStreamProtocolError('Invalid response identity', rid)
        digest = _tool_digest(value, rid)
        if identity.setdefault(key, digest) != digest:
            raise ResponseStreamProtocolError('Replay changed response identity', rid)


def _replay_signature(resource, rid):
    if (_field(resource, 'object') != 'response' or _field(resource, 'id') != rid
            or _field(resource, 'status') not in _TERMINALS.values()
            or not isinstance(_field(resource, 'output'), list)):
        raise ResponseStreamProtocolError('Expected the observed terminal for this response', rid)
    _check_tool_usage(resource, rid)

    def wire(value):
        # An application may have saved plain JSON before the full GET.
        # Use declared SDK aliases (e.g. schema_ -> schema) on models only.
        fields = _wire_fields(value, rid, 'observed terminal')
        declarations = getattr(type(value), 'model_fields', {})
        result = {}
        for name, field in fields.items():
            key = getattr(declarations.get(name), 'serialization_alias', None) or name
            if key in result:
                raise ResponseStreamProtocolError('Ambiguous observed terminal field', rid)
            result[key] = field
        return result

    def accounting(value):
        # Integer seconds, counts and sampling settings may surface as 1
        # or 1.0 in SDK objects. Keep booleans and fractional values distinct.
        # A retained JSON report may have used parse_float=Decimal.
        if (type(value) is Decimal and value.is_finite() and -2**53 < value < 2**53
                and int(value) == value):
            return int(value)
        if type(value) is float and value.is_integer() and abs(value) <= 2**53 - 1:
            return int(value)
        if isinstance(value, Mapping):
            return {k: accounting(v) for k, v in value.items()}
        if isinstance(value, list):
            return [accounting(v) for v in value]
        if value is None or type(value) in (str, int, float, bool):
            return value
        return accounting(wire(value))

    # Compare the terminal actually supplied, excluding SDK defaults and
    # computed convenience attributes. Keep tool arguments byte-exact.
    extra = None if isinstance(resource, Mapping) else getattr(resource, 'model_extra', None)

    def supplied(key):
        if isinstance(extra, Mapping) and key in extra:
            return extra[key]
        return _field(resource, key) if _progress_has(resource, key) else None

    projection = [supplied(k) for k in (
        'status', 'error', 'incomplete_details', 'prompt', 'tools', 'tool_choice',
        'parallel_tool_calls', 'max_tool_calls', 'text', 'output', 'instructions',
        'reasoning', 'truncation', 'service_tier', 'personality', 'image',
        'access_programs', 'q4t_access_program', 'user', 'safety_identifier',
        'prompt_cache_key', 'prompt_cache_options', 'q4t_audio')]
    retention = supplied('prompt_cache_retention')
    projection.append('in_memory' if retention == 'in-memory' else retention)
    try:
        projection.extend(accounting(supplied(k)) for k in (
            'completed_at', 'usage', 'tool_usage', 'moderation', 'q4t_moderation_usage',
            'temperature', 'top_p', 'max_output_tokens', 'top_logprobs'))
    except RecursionError:
        raise ResponseStreamProtocolError('Invalid observed terminal', rid) from None
    return _json_digest(projection, rid, 'observed terminal', default=wire)


def _replay_cursor(cursor, observed, request):
    if not isinstance(cursor, ResponseStreamCursor):
        raise ResponseStreamProtocolError('Expected a stored Response cursor', None)
    rid, at = cursor.response_id, cursor.sequence_number
    phase, output, terminal = cursor._progress, cursor.saw_output, cursor.terminal
    _check_queue(phase, _field(request, 'background') is True, rid)
    signature = _replay_signature(observed, rid) if terminal or observed is not None else None
    identity = cursor._progress_identity.copy()

    if signature is not None:
        _bind_response_identity(identity, observed, rid, observed=True)
        # The saved terminal may have been loaded separately from the
        # cursor. Apply the same operation defaults as on the stored GET.
        if not isinstance(request, Mapping):
            raise ResponseStreamProtocolError('Expected the original stored JSON body', rid)
        _check_operation(observed, _operation_settings(request, rid, stored=True), rid, stored=True)
        _check_agent_echo(observed, rid, request.get('multi_agent', ...), True)

    def check(sequence, kind, progress, saw_output, response):
        if sequence == 0 and kind != 'response.created':
            raise ResponseStreamProtocolError('Replay requires response.created at sequence zero', rid)
        if sequence == at:
            # A bare number (or a terminal read from its suffix) cannot prove
            # absence of output. A verified progress-only prefix can.
            exact = phase not in ('resumed', 'terminal')
            marker = 'response.created' if phase == 'starting' else 'response.' + phase
            if ((output and not saw_output) or (exact and (
                    progress != phase or output != saw_output or (not output and kind != marker)))):
                raise ResponseStreamProtocolError('Replay conflicts with saved progress', rid)
        if response is not None:
            if at is not None and (sequence != at if terminal else sequence <= at):
                raise ResponseStreamProtocolError('Replay conflicts with saved position', rid)
            if signature is not None and _replay_signature(response, rid) != signature:
                raise ResponseStreamProtocolError('Replay differs from observed terminal', rid)

    # Reset only event history. Preserve all local request bindings, including
    # the prompt version selected by the server and live inherited settings.
    fresh = ResponseStreamCursor(rid)
    fresh._prompt, fresh._text, fresh._tool_pin = cursor._prompt, cursor._text, cursor._tool_pin
    fresh._prompt_tools = dict(cursor._prompt_tools)
    fresh._progress_identity = identity
    fresh._replay_check = check
    return fresh


def replay_stored_response(client, request, *, cursor, observed=None, multi_agent=False, beta=False,
                           retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                           legacy_queue=None, prompt_version=None, pending=None):
    """Read one full GET without advancing cursor. Pass the prior terminal if already read."""
    return resume_stored_response(client, request, cursor=_replay_cursor(cursor, observed, request),
                                  multi_agent=multi_agent, beta=beta, retrieval_include=retrieval_include,
                                  tool_history=tool_history, mcp_approval_requests=mcp_approval_requests,
                                  pending=pending, legacy_queue=legacy_queue, prompt_version=prompt_version)


async def replay_stored_response_async(client, request, *, cursor, observed=None, multi_agent=False, beta=False,
                                       retrieval_include=(), tool_history=None, mcp_approval_requests=None,
                                       legacy_queue=None, prompt_version=None, pending=None):
    """Async full replay. No suffix fallback, polling, tool dispatch or POST."""
    return await resume_stored_response_async(client, request, cursor=_replay_cursor(cursor, observed, request),
                                              multi_agent=multi_agent, beta=beta, retrieval_include=retrieval_include,
                                              tool_history=tool_history, mcp_approval_requests=mcp_approval_requests,
                                              pending=pending, legacy_queue=legacy_queue, prompt_version=prompt_version)


def _cancellation(request, response_id, multi_agent, tool_history, approvals, legacy_queue=None, prompt_version=None):
    options, checks = _known_response(request, response_id, multi_agent, tool_history, approvals, legacy_queue, prompt_version)
    original = checks['request']
    if original.get('background') is not True:
        raise ResponseStreamProtocolError('Expected a background request', response_id)
    if original.get('previous_response_id') == response_id:
        raise ResponseStreamProtocolError('Cancellation targets the previous response', response_id)
    checks['retrieval_include'] = CANCELLATION_INCLUDE
    _request_context(original, response_id, history=checks['tool_history'],
                     proposals=checks['mcp_approval_requests'], legacy_queue=checks['legacy_queue'],
                     prompt_version=checks['prompt_version'])
    _local_response_calls(original, response_id, checks['tool_history'],
                          checks['mcp_approval_requests'], checks['prompt_version'])
    return options, checks


def cancel_background_response(client, request, *, response_id, multi_agent=False, beta=False,
                               tool_history=None, mcp_approval_requests=None,
                               legacy_queue=None, prompt_version=None, pending=None):
    """Cancel the supplied ID once. Check the actual status, or retrieve by ID after an error."""
    options, checks = _cancellation(request, response_id, multi_agent, tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    api = _response_api(client, response_id, beta, options, checks['request'], writing=True)
    reply = api.cancel(response_id, **options)
    return _retrieved(reply, checks, poll)


async def cancel_background_response_async(client, request, *, response_id, multi_agent=False, beta=False,
                                           tool_history=None, mcp_approval_requests=None, legacy_queue=None, prompt_version=None, pending=None):
    """Async cancellation. Never retry, poll or run a tool on behalf of the caller."""
    options, checks = _cancellation(request, response_id, multi_agent, tool_history, mcp_approval_requests, legacy_queue, prompt_version)
    poll = _poll_binding(checks, beta, multi_agent, pending)
    api = _response_api(client, response_id, beta, options, checks['request'], writing=True)
    reply = await api.cancel(response_id, **options)
    return _retrieved(reply, checks, poll)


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


def _assistant_id(value, expected=None):
    if not isinstance(value, str) or not value or (expected is not None and expected != value):
        raise ValueError('Missing or conflicting Assistant stream identity')
    return value


def _assistant_outputs(outputs):
    if outputs is None:
        return None
    if not isinstance(outputs, list) or not outputs:
        raise ValueError('Expected nonempty Assistant tool outputs')
    expected = {}
    for item in outputs:
        key = _assistant_id(_field(item, 'tool_call_id'))
        output = _field(item, 'output')
        if key in expected or not isinstance(output, str):
            raise ValueError('Invalid or duplicate Assistant tool output')
        expected[key] = output
    return expected


class _AssistantSteps:
    """One native stream leg. Submitted steps may predate this stream."""

    def __init__(self, outputs):
        self.outputs = _assistant_outputs(outputs)
        self.settled = set()
        self.messages = {}
        self.steps = {}
        self.ended = set()
        self.calls = {}

    def accept(self, kind, data):
        step = _assistant_id(_field(data, 'id'))
        if step in self.ended:
            raise ValueError('Event after the final Assistant step')
        delta = kind == 'thread.run.step.delta'
        detail = _field(_field(data, 'delta') if delta else data, 'step_details')
        if delta and step not in self.steps:
            raise ValueError('Missing Assistant step before delta')
        if delta and detail is None:
            return
        category = _field(detail, 'type')
        if (category not in ('message_creation', 'tool_calls')
                or self.steps.setdefault(step, category) != category
                or (not delta and _field(data, 'type') != category)):
            raise ValueError('Conflicting Assistant step type')
        if kind not in ('thread.run.step.created', 'thread.run.step.in_progress',
                        'thread.run.step.delta'):
            if kind != 'thread.run.step.' + str(_field(data, 'status')):
                raise ValueError('Conflicting Assistant step status')
            self.ended.add(step)
        if category == 'message_creation':
            mid = _assistant_id(_field(_field(detail, 'message_creation'), 'message_id'))
            if self.messages.setdefault(step, mid) != mid:
                raise ValueError('Conflicting Assistant step message')
            return
        calls = _field(detail, 'tool_calls')
        if not isinstance(calls, list):
            raise ValueError('Missing Assistant tool calls')
        for call in calls:
            if _field(call, 'type') != 'function':
                continue
            function = _field(call, 'function')
            if delta:
                self.fragment(step, call, function)
            elif kind == 'thread.run.step.completed':
                key = _assistant_id(_field(call, 'id'))
                output = _field(function, 'output')
                if (key in self.settled or not isinstance(output, str)
                        or (self.outputs is not None and self.outputs.get(key) != output)):
                    raise ValueError('Conflicting Assistant tool result')
                self.settled.add(key)

    def fragment(self, step, call, function):
        # Native steps start with a call ID and name, then append argument text.
        index = _field(call, 'index')
        if not _valid_sequence(index):
            raise ValueError('Invalid Assistant function index')
        slot = (step, index)
        key, name = _field(call, 'id'), _field(function, 'name')
        if slot not in self.calls:
            self.calls[slot] = (_assistant_id(key), _assistant_id(name), [])
        original, tool, parts = self.calls[slot]
        text = _field(function, 'arguments')
        if ((key is not None and key != original) or (name is not None and name != tool)
                or not isinstance(text, str)):
            raise ValueError('Conflicting Assistant function delta')
        parts.append(text)

    def terminal(self, data):
        if self.outputs is not None and self.outputs.keys() != self.settled:
            raise ValueError('Missing Assistant tool result')
        if _field(data, 'status') != 'requires_action':
            if _field(data, 'status') == 'completed' and (self.calls or self.steps.keys() != self.ended):
                raise ValueError('Unfinished Assistant step in completed run')
            return
        action = _field(data, 'required_action')
        calls = _field(_field(action, 'submit_tool_outputs'), 'tool_calls')
        if (_field(action, 'type') != 'submit_tool_outputs' or not isinstance(calls, list)
                or not calls or len(calls) != len(self.calls)
                or self.steps.keys() - self.ended != {step for step, _ in self.calls}):
            raise ValueError('Incomplete Assistant tool action')
        seen = set()
        for call, (key, name, parts) in zip(calls, self.calls.values()):
            function = _field(call, 'function')
            if (key in seen or key in self.settled or _field(call, 'type') != 'function'
                    or _field(call, 'id') != key or _field(function, 'name') != name
                    or _field(function, 'arguments') != ''.join(parts)):
                raise ValueError('Assistant action differs from streamed function')
            _json_object(_field(function, 'arguments'), _field(data, 'id'), 'Assistant arguments')
            seen.add(key)


def _assistant_annotation(ref):
    kind = _field(ref, 'type')
    start, end, label = (_field(ref, k) for k in ('start_index', 'end_index', 'text'))
    if (kind not in ('file_citation', 'file_path') or not _valid_sequence(start)
            or not _valid_sequence(end) or not isinstance(label, str) or end - start != len(label)):
        raise ValueError('Invalid Assistant file annotation')
    file_id = _field(_field(ref, kind), 'file_id')
    if not _search_file_id(file_id) or (kind == 'file_path' and not label):
        raise ValueError('Invalid Assistant annotation file reference')
    if kind == 'file_citation' and label and label != '[file:' + file_id + ']':
        raise ValueError('Assistant citation differs from its file marker')
    return kind, file_id, start, end, label


def _assistant_part(part, kind):
    if kind == 'text':
        text = _field(part, 'text')
        return _field(text, 'value'), _field(text, 'annotations'), None
    if kind == 'refusal':
        return _field(part, 'refusal'), [], None
    if kind in ('image_file', 'image_url'):
        image = _field(part, kind)
        detail = _field(image, 'detail')
        if detail not in (None, 'auto', 'low', 'high'):
            raise ValueError('Invalid Assistant image detail')
        return _field(image, 'file_id' if kind == 'image_file' else 'url'), [], detail
    raise ValueError('Invalid Assistant content type')


class _AssistantContent:
    """Freeze native deltas before SDK iterators mutate their accumulated snapshots."""

    def __init__(self):
        self.parts = {}
        self.details = {}

    def append(self, delta):
        parts = _field(delta, 'content')
        if (_field(delta, 'role') not in (None, 'assistant')
                or (parts is not None and not isinstance(parts, list))):
            raise ValueError('Invalid Assistant message delta')
        for part in parts or ():
            pos, kind = _field(part, 'index'), _field(part, 'type')
            if not _valid_sequence(pos):
                raise ValueError('Invalid Assistant content index')
            value, annotations, detail = _assistant_part(part, kind)
            family, chunks, refs = self.parts.setdefault(pos, (kind, [], {}))
            if family != kind:
                raise ValueError('Conflicting Assistant content types')
            if detail is not None and self.details.setdefault(pos, detail) != detail:
                raise ValueError('Conflicting Assistant image detail')
            if (annotations is not None and not isinstance(annotations, list)) or (
                    value is not None and not isinstance(value, str)):
                raise ValueError('Invalid Assistant message fragment')
            if value:
                chunks.append(value)
            for ref in annotations or ():
                index = _field(ref, 'index')
                if not _valid_sequence(index) or index in refs:
                    raise ValueError('Invalid Assistant annotation index')
                refs[index] = _assistant_annotation(ref)

    def verify(self, message):
        parts = _field(message, 'content')
        if not isinstance(parts, list) or any(pos >= len(parts) for pos in self.parts):
            raise ValueError('Missing Assistant message content')
        for pos, part in enumerate(parts):
            kind = _field(part, 'type')
            family, chunks, refs = self.parts.get(pos, (kind, (), {}))
            if kind != family:
                raise ValueError('Assistant message content type changed')
            value, annotations, detail = _assistant_part(part, kind)
            if kind in ('image_file', 'image_url') and (
                    not value or self.details.get(pos, detail) != detail):
                raise ValueError('Assistant image differs from stream')
            if not isinstance(value, str) or value != ''.join(chunks):
                raise ValueError('Assistant message differs from streamed content')
            if not isinstance(annotations, list) or len(annotations) != len(refs):
                raise ValueError('Missing or extra Assistant annotations')
            positions = set()
            for index, ref in enumerate(annotations):
                entry = _assistant_annotation(ref)
                annotation, file_id, start, end, label = entry
                if refs.get(index) != entry or end > len(value) or value[start:end] != label:
                    raise ValueError('Assistant annotation differs from stream or text')
                # Older messages store only the position after the native marker.
                if annotation == 'file_citation' and not label:
                    if not value.endswith('[file:' + file_id + ']', 0, end):
                        raise ValueError('Invalid Assistant citation position')
                position = (annotation, end if annotation == 'file_citation' else start)
                if position in positions:
                    raise ValueError('Duplicate Assistant file annotation')
                positions.add(position)


class _AssistantMessages:
    def __init__(self, thread_id, run_id, assistant_id, outputs):
        self.by_id = {}
        self.content = {}
        self.thread = None if thread_id is None else _assistant_id(thread_id)
        self.run = None if run_id is None else _assistant_id(run_id)
        self.assistant = None if assistant_id is None else _assistant_id(assistant_id)
        self.steps = _AssistantSteps(outputs)
        self.ended = False

    def owner(self, data, *, run=False):
        self.thread = _assistant_id(_field(data, 'thread_id'), self.thread)
        self.run = _assistant_id(_field(data, 'id' if run else 'run_id'), self.run)
        bot = _field(data, 'assistant_id')
        if bot is not None or self.assistant is not None:
            self.assistant = _assistant_id(bot, self.assistant)

    def accept(self, event):
        kind, data = _field(event, 'event'), _field(event, 'data')
        if kind == 'error':
            raise AssistantStreamError(event)
        if self.ended and kind != 'done':
            raise ValueError('Event after the final Assistant run')
        if kind == 'thread.created':
            self.thread = _assistant_id(_field(data, 'id'), self.thread)
        elif kind in _RUN_SNAPSHOTS:
            self.owner(data, run=True)
            if kind in _ASSISTANT_RUN_END:
                if _field(data, 'status') != kind.removeprefix('thread.run.'):
                    raise ValueError('Invalid final Assistant run')
                self.steps.terminal(data)
                self.ended = True
        elif isinstance(kind, str) and kind.startswith('thread.run.step.'):
            if kind != 'thread.run.step.delta':
                self.owner(data)
            self.steps.accept(kind, data)
        elif kind in _MESSAGE_EVENTS:
            native = _field(data, 'object') is not None
            if kind != 'thread.message.delta':
                self.owner(data)
                role = _field(data, 'role')
                if (native or role is not None) and role != 'assistant':
                    raise ValueError('Invalid Assistant message role')
            message_id = _assistant_id(_field(data, 'id'))
            if self.by_id.setdefault(message_id, None) is not None:
                raise ValueError('Event after the final Assistant message')
            if kind == 'thread.message.delta':
                delta = _field(data, 'delta')
                if native and delta is None:
                    raise ValueError('Missing Assistant message delta')
                if delta is not None:
                    if message_id not in self.content:
                        self.content[message_id] = _AssistantContent()
                    self.content[message_id].append(delta)
            elif kind in ('thread.message.created', 'thread.message.in_progress'):
                self.content.setdefault(message_id, _AssistantContent())
            else:
                if _field(data, 'status') != kind.removeprefix('thread.message.'):
                    raise ValueError('Assistant message and event status differ')
                if native:
                    self.content.setdefault(message_id, _AssistantContent())
                self.by_id[message_id] = data

    def finish(self):
        if not self.ended:
            raise ValueError('Stream ended before the final Assistant run')
        for key, message in self.by_id.items():
            if message is None:
                raise ValueError('Stream ended before the final Assistant message')
            self.owner(message)
            _assistant_id(_field(message, 'id'), key)
            if key in self.content:
                self.content[key].verify(message)
        links = self.steps.messages
        if links and (len(links) != len(self.by_id) or set(links.values()) != self.by_id.keys()):
            raise ValueError('Assistant creation steps differ from messages')
        return list(self.by_id.values())


def read_assistant_messages(events, *, thread_id=None, run_id=None, assistant_id=None,
                            tool_outputs=None):
    """Check one Run leg, optionally binding original IDs and submitted results."""
    messages = _AssistantMessages(thread_id, run_id, assistant_id, tool_outputs)
    for event in events:
        messages.accept(event)
    return messages.finish()


async def read_assistant_messages_async(events, *, thread_id=None, run_id=None, assistant_id=None,
                                        tool_outputs=None):
    """Asynchronous equivalent, including tool-only legs with no messages."""
    messages = _AssistantMessages(thread_id, run_id, assistant_id, tool_outputs)
    async for event in events:
        messages.accept(event)
    return messages.finish()
