"""Request-local checks for Responses function and custom tool identities."""
from collections import deque
from copy import deepcopy
from decimal import Decimal
import re
import socket

from jsonschema import ValidationError

from tools.examples.chat_client import ProtocolError, _stored_image
from tools.serve_protocol.build_contract import compiled_parameters, schema_node
from tools.serve_protocol.generation_schema import SchemaCapacityError, length_counter_reached
from tools.serve_responses.stream_client import (
    ResponseStreamProtocolError, _COMPUTER_TOOLS, _application_id, _computer_declaration,
    _computer_snapshot, _mcp_filter, _short_text, _tool_name,
    _WEB_SEARCH_TYPES, _check_schema_value, _receipt_json, _search_defaults, _stored_tool_item,
    _write_item_matches, _write_value_matches,
)


_PARAMETERS = dict(compiled_parameters(), **{"$defs": dict(
    schemaNode=schema_node(), response_result_node=schema_node(tool_result=True))})


# Visit one definition at a time in native order, without recursively
# validating its children before their parent.
_LOCAL_NODE = dict(_PARAMETERS["$defs"]["schemaNode"], **{"$defs": dict(schemaNode={})})
_SEARCH_TOOLS = ("file_search", *_WEB_SEARCH_TYPES)
_EXECUTION_TOOLS = ("local_shell", "shell", "apply_patch", "code_interpreter",
                    "programmatic_tool_calling")
_TYPED_SELECTORS = (*_COMPUTER_TOOLS, *_EXECUTION_TOOLS)


def _strict_function(check, tool, path):
    # Responses StrictDefaults runs *before* validating the normalized
    # generation graph. Failure keeps the submitted open schema intact.
    strict = tool.get("strict")
    if strict is not None:
        return strict is True
    params = tool.get("parameters")
    if params is None:
        return True
    if not isinstance(params, dict):
        return False  # Rejected separately by the wire schema.
    normalized = deepcopy(params)
    if not _search_defaults(normalized):
        return False
    error = next(check.iter_errors(dict(strict=True, parameters=normalized)), None)
    if error is None:
        return True
    if isinstance(error, SchemaCapacityError) or (
            error.validator == "maximum" and
            length_counter_reached(type(check)(_LOCAL_NODE), normalized, error)):
        raise ValidationError("function parameter schema exceeds native capacity",
                              path=[*path[:-1], *error.absolute_path])
    return False


def _check_open(check, tool, name_path):
    params = tool.get("parameters")
    if not isinstance(params, dict):
        return
    error = next(check.iter_errors(dict(strict=False, parameters=params)), None)
    if error is not None:
        raise ValidationError("invalid function parameter schema",
                              path=[*name_path[:-1], *error.absolute_path])


def _discovery(tools, history):
    # Match HasResponsesToolDiscovery, including namespace children.
    for item in history:
        if item.get("type") in ("tool_search_call", "tool_search_output", "additional_tools"):
            return True
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "tool_search" or tool.get("defer_loading") is True:
            return True
        children = tool.get("tools")
        if tool.get("type") == "namespace" and isinstance(children, list):
            if any(isinstance(t, dict) and t.get("defer_loading") is True for t in children):
                return True
    return False


def _resolve(ref, active):
    # ToolSelection tries exact global names before qualified names and
    # finally bare names. Two different dotted spellings can be ambiguous.
    name, kind = ref.get("name"), ref.get("type")
    if not isinstance(name, str) or kind not in ("function", "custom"):
        return None
    if active.get(("", name)) == kind:
        return ("", name)
    for qualified in (True, False):
        matches = [(space, key) for (space, key), tag in active.items()
                   if space and tag == kind and
                   (space + "." + key if qualified else key) == name]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def _search_family(kind):
    # MapResponsesWebChoice expands one selector to all declarations of
    # that family. A dated web search never enables the preview family.
    if kind == "file_search":
        return kind
    return "web_search_preview" if kind.startswith("web_search_preview") else "web_search"


def _mcp_url(value):
    # Match file_detail::ParseUrl and ParseAuthority without resolving a
    # name. Leave network and deployment policy to the service.
    if (len(value) > 8192 or "\\" in value or not re.fullmatch(r"[!-~]+", value)):
        return False
    scheme, sep, rest = value.partition("://")
    if not sep or scheme.lower() not in ("http", "https"):
        return False
    authority = re.split(r"[/#?]", rest, 1)[0]
    if authority.startswith("["):
        host, closed, suffix = authority[1:].partition("]")
        if not closed or "%" in host or (suffix and not suffix.startswith(":")):
            return False
        try:
            socket.inet_pton(socket.AF_INET6, host)
        except OSError:
            return False
        port = suffix[1:] if suffix else None
    else:
        host, colon, digits = authority.partition(":")
        if len(host) > 253 or any(
                not re.fullmatch(r"[A-Za-z0-9-]{1,63}", label) or label.startswith("-") or label.endswith("-")
                for label in host.removesuffix(".").split(".")):
            return False
        port = digits if colon else None
    if port is None:
        return True
    # Parse the port by value, including long runs of leading zeros.
    number = port.lstrip("0")
    return 1 <= len(number) <= 5 and number.isdigit() and int(number) <= 65535


def _mcp_declaration(tool, path):
    label = tool.get("server_label")
    if not _short_text(label, 256):
        raise ValidationError("invalid MCP server label", path=path + ["server_label"])
    targets = [k for k in ("server_url", "connector_id", "tunnel_id") if k in tool]
    if len(targets) != 1 or not isinstance(tool[targets[0]], str) or not tool[targets[0]]:
        raise ValidationError("expected one MCP target", path=path)
    target = targets[0]
    if target == "server_url":
        if not _mcp_url(tool[target]):
            raise ValidationError("invalid MCP HTTP(S) URL", path=path + [target])
    elif not _short_text(tool[target], 256):
        raise ValidationError("MCP target exceeds capacity", path=path + [target])
    description = tool.get("server_description", "")
    if description != "" and not _short_text(description, 65536):
        raise ValidationError("invalid MCP server description", path=path + ["server_description"])
    if "defer_loading" in tool and not isinstance(tool["defer_loading"], bool):
        raise ValidationError("expected boolean", path=path + ["defer_loading"])
    _check_callers(tool, path)
    allowed = tool.get("allowed_tools")
    field = path + ["allowed_tools"]
    if isinstance(allowed, dict) and any(v is None for v in allowed.values()):
        raise ValidationError("expected a concrete MCP filter", path=field)
    try:
        _mcp_filter(allowed, None, allow_list=True)
        approval = tool.get("require_approval")
        if isinstance(approval, dict):
            for mode, rule in approval.items():
                field = path + ["require_approval", mode]
                if not isinstance(rule, dict) or any(value is None for value in rule.values()):
                    raise ValidationError("expected a concrete MCP approval rule", path=field)
                _mcp_filter(rule, None)
    except ResponseStreamProtocolError as error:
        raise ValidationError(str(error), path=field) from None
    return label


def _mcp_listing(item, index):
    # Selection only needs names and hints. Do not serialize SDK receipt
    # signatures here. strict_json preserves exact numbers as Decimal.
    tools, error = item.get("tools"), item.get("error")
    path = ["input", index, "tools"]
    if (not isinstance(tools, list) or len(tools) > 256
            or (error is not None and (not isinstance(error, str) or tools))):
        raise ValidationError("invalid MCP listing", path=path)
    names = {}
    for i, tool in enumerate(tools):
        if not isinstance(tool, dict):
            raise ValidationError("expected MCP tool", path=path + [i])
        name, schema = tool.get("name"), tool.get("input_schema")
        description, hints = tool.get("description"), tool.get("annotations")
        if (not _short_text(name, 256) or name in names
                or not isinstance(schema, dict) or schema.get("type") != "object"
                or (description is not None and not isinstance(description, str))
                or (hints is not None and not isinstance(hints, dict))):
            raise ValidationError("invalid MCP tool", path=path + [i])
        hints = hints or {}
        for key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            if key in hints and not isinstance(hints[key], bool):
                raise ValidationError("expected boolean", path=path + [i, "annotations", key])
        names[name] = hints.get("readOnlyHint", False)
    return names


def _mcp_policy(tool):
    # PrepareMcp may refresh a catalog when its target or SamePolicy changes.
    return tuple(tool.get(k) for k in ("server_url", "connector_id", "tunnel_id",
                                       "allowed_tools", "allowed_callers", "require_approval"))


def _mcp_bindings(latest, catalog, check):
    """Use the latest visible listing only while its declaration still applies."""
    bindings = {}
    expanded = sum(tool.get("type") != "mcp" for tool, _ in catalog.values())
    for tool, path in catalog.values():
        if tool.get("type") != "mcp":
            continue
        label = tool["server_label"]
        allowed = tool.get("allowed_tools")
        matches = _mcp_filter(allowed, None, allow_list=True)
        permitted = allowed.get("tool_names") if isinstance(allowed, dict) else allowed
        names = set() if permitted == [] else None
        if label in latest:
            i, item, previous = latest[label]
            entries = _mcp_listing(item, i)
            if (item.get("error") is None and previous is not None
                    and _mcp_policy(previous) == _mcp_policy(tool)):
                names = {name for name, hint in entries.items() if matches(name, hint)}
                # Count indirect tools too. A failed or stale listing has
                # no locally provable minimum expansion on a new request.
                expanded += len(names)
                if expanded > 128:
                    raise ValidationError("more than 128 expanded tools", path=path)
                # Native binding checks every retained entry, including
                # indirect tools, before applying tool_choice.
                for index, entry in enumerate(item["tools"]):
                    if entry["name"] not in names:
                        continue
                    spec = dict(strict=False, parameters=entry["input_schema"])
                    error = next(check.iter_errors(spec), None)
                    if error is not None:
                        field = ["input", i, "tools", index, "input_schema"]
                        raise ValidationError("invalid MCP input schema",
                                              path=field + list(error.absolute_path)[1:])
        bindings[label] = (matches, names)
    return bindings


def _select(choice, active, indirect, complete, *, mcp, resolved=True, agents=False):
    # The server adds agent actions only after resolving public selectors
    # and only for non-disabled string modes. They can satisfy "required".
    if complete and choice == "required" and not agents and not active.keys() - indirect:
        yield ValidationError("a callable tool is required", path=["tools"])
    if not isinstance(choice, dict):
        return
    allowed = choice.get("type") == "allowed_tools"
    entries = choice.get("tools") if allowed else [choice]
    if not isinstance(entries, list):
        return
    seen, spellings = set(), set()
    remote = {}
    for i, ref in enumerate(entries):
        if not isinstance(ref, dict):
            continue
        path = ["tool_choice"] + (["tools", i] if allowed else [])
        kind = ref.get("type")
        if kind == "mcp":
            label, name = ref.get("server_label"), ref.get("name")
            if (ref.keys() - {"type", "server_label", "name"} or not _short_text(label, 256)
                    or (name is not None and not _short_text(name, 256))):
                yield ValidationError("invalid MCP selector", path=path)
                return
            chosen = remote.setdefault(label, set())
            if None in chosen or name in chosen or (chosen and name is None):
                yield ValidationError("overlapping MCP choices", path=path)
                return
            chosen.add(name)
            if not resolved:
                continue
            if label not in mcp or (None, ("mcp", label)) in indirect:
                yield ValidationError("MCP server has no enabled direct tool", path=path)
                return
            matches, names = mcp[label]
            if name is not None and not (matches(name, None) if names is None else name in names):
                yield ValidationError("MCP name is not available", path=path)
                return
            continue
        if kind in _SEARCH_TOOLS:
            family = _search_family(kind)
            target = (None, family)
            if set(ref) != {"type"} or target in seen:
                yield ValidationError("invalid or repeated search selector", path=path)
                return
            if resolved and not any(
                    space is None and tag in _SEARCH_TOOLS and _search_family(tag) == family
                    for (space, _), tag in active.items()):
                yield ValidationError("selected search tool is not declared", path=path)
                return
            seen.add(target)
            continue
        if kind in _TYPED_SELECTORS:
            target = (None, kind)
            if set(ref) != {"type"} or target in seen:
                yield ValidationError("invalid or repeated tool selector", path=path)
                return
            if resolved and (target not in active or target in indirect):
                yield ValidationError("tool is not enabled for direct calls", path=path)
                return
            seen.add(target)
            continue
        name = ref.get("name")
        if kind not in ("function", "custom"):
            continue
        if set(ref) != {"type", "name"} or not _tool_name(name):
            yield ValidationError("invalid function or custom selector", path=path)
            return
        spelling = (kind, name)
        if spelling in spellings:
            yield ValidationError("repeated public selector", path=path)
            return
        spellings.add(spelling)
        if not resolved:
            continue
        # A hosted tool may satisfy "required", but its private bindings
        # cannot supply a public function or custom name. Hidden history
        # was handled above before attempting any lookup.
        target = _resolve(ref, active)
        if target is None or target in seen:
            yield ValidationError("unknown, ambiguous or repeated tool", path=path + ["name"])
            return
        if target in indirect:
            yield ValidationError("selected tool requires a program caller", path=path)
            return
        seen.add(target)


def _computer_numbers(value, depth=0):
    # The wire parser can retain exact decimals. Only convert safe integral
    # values for the SDK reader, never round fractions or modify the request.
    if depth > 16:  # No valid computer action nests this far.
        raise ValidationError("invalid nested computer payload")
    if isinstance(value, Decimal):
        if value.is_finite() and -(2**53) < value < 2**53 and value == value.to_integral_value():
            return int(value)
    elif isinstance(value, dict):
        return {k: _computer_numbers(v, depth+1) for k, v in value.items()}
    elif isinstance(value, list):
        return [_computer_numbers(v, depth+1) for v in value]
    return value


def _execution_tool(tool, path):
    kind = tool["type"]
    fields = {"type"}
    if kind in ("shell", "apply_patch", "code_interpreter"):
        fields.add("allowed_callers")
    if kind == "shell":
        fields.add("environment")
    elif kind == "code_interpreter":
        fields.add("container")
        container = tool.get("container")
        if isinstance(container, str) and not (
                _application_id(container) and container.startswith("cntr_")):
            raise ValidationError("invalid container ID", path=path + ["container"])
    if tool.keys() - fields:
        raise ValidationError("unexpected execution tool field", path=path)
    _check_callers(tool, path)
    env = tool.get("environment")
    if isinstance(env, dict) and env.get("type") == "local" and "skills" in env:
        skills = env["skills"]
        if not isinstance(skills, list) or len(skills) > 200:
            raise ValidationError("expected up to 200 local skills", path=path + ["environment", "skills"])


def _check_callers(tool, path):
    callers = tool.get("allowed_callers")
    if callers is not None and (
            not isinstance(callers, list) or not 1 <= len(callers) <= 2 or
            any(c not in ("direct", "programmatic") for c in callers) or
            len(set(callers)) != len(callers)):
        message = "invalid MCP callers" if tool.get("type") == "mcp" else "invalid execution tool callers"
        raise ValidationError(message, path=path + ["allowed_callers"])


def _catalog(tools, prefix, *, initial, discovery):
    """Normalize a single declaration batch without mutating the request."""
    declared, namespaces, visible = set(), set(), {}
    complete = True
    expanded = 0
    for i, outer in enumerate(tools):
        if not isinstance(outer, dict):
            return {}, False  # Shape errors belong to the wire schema.
        space, entries = "", [outer]
        path = [*prefix, i]
        if outer.get("type") == "namespace":
            space, entries = outer.get("name"), outer.get("tools")
            if not isinstance(space, str) or not isinstance(entries, list):
                return {}, False
            if space in namespaces:
                raise ValidationError("duplicate namespace", path=path + ["name"])
            namespaces.add(space)
        expanded += len(entries)
        if expanded > 128:
            raise ValidationError("more than 128 expanded tools", path=path)
        for j, tool in enumerate(entries):
            if not isinstance(tool, dict):
                return {}, False
            kind, name = tool.get("type"), tool.get("name")
            if kind == "mcp":
                label = _mcp_declaration(tool, path)
                key = (None, ("mcp", label))
                if space or key in declared:
                    raise ValidationError("nested or duplicate MCP server", path=path)
                declared.add(key)
                if not initial or not tool.get("defer_loading"):
                    visible[key] = (tool, path)
                continue
            if kind in _EXECUTION_TOOLS:
                if outer.get("type") == "namespace" or (None, kind) in visible:
                    raise ValidationError("nested or duplicate execution tool", path=path)
                _execution_tool(tool, path)
                visible[None, kind] = (tool, path)
                continue
            if kind in _COMPUTER_TOOLS:
                if outer.get("type") == "namespace" or any((None, k) in visible for k in _COMPUTER_TOOLS):
                    raise ValidationError("nested or duplicate computer declaration", path=path)
                try:
                    _computer_declaration(_computer_numbers(tool), None)
                except ResponseStreamProtocolError as error:
                    raise ValidationError(str(error), path=path) from None
                visible[None, kind] = (tool, path)
                continue
            if kind == "tool_search" and not space:
                # One native search slot. It counts toward required selection
                # and capacity but has no public function or custom name.
                key = (None, "tool_search")
                if key in visible:
                    raise ValidationError("duplicate tool search", path=path)
                visible[key] = (tool, path)
                continue
            if kind in _SEARCH_TOOLS and not space:
                # Preserve multiple initial search definitions for capacity
                # accounting. History merges replace the first exact type,
                # including repeated updates within one declaration batch.
                key = (None, kind)
                if initial and key in visible:
                    key = (None, (kind, i))
                visible[key] = (tool, path)
                continue
            if kind not in ("function", "custom"):
                complete = False  # A built-in may map to other callables.
                continue
            if not isinstance(name, str):
                return {}, False
            field = path + (["tools", j] if space else []) + ["name"]
            key = (space, name)
            if key in declared:
                raise ValidationError("duplicate public tool", path=field)
            declared.add(key)
            # Discovery checks the raw declarations even for deferred,
            # disabled or subsequently replaced functions.
            if discovery is not None and kind == "function":
                _check_open(discovery, tool, field)
            # Discovery loads the returned definition even if its original
            # declaration was deferred. Only the initial catalog hides it.
            if not initial or not tool.get("defer_loading"):
                visible[key] = (tool, field)
    return visible, complete


def _opaque(item):
    # Missing/null type with just an ID is also a stored item reference.
    return (item.get("type") in ("item_reference", "compaction") or
            (item.get("type") is None and "id" in item and "role" not in item))


_DIRECT_CALLS = ("function_call", "custom_tool_call", "shell_call", "apply_patch_call",
                 "computer_call")
_DIRECT_RESULTS = tuple(kind + "_output" for kind in _DIRECT_CALLS)
_LOCAL_ITEMS = _DIRECT_CALLS + _DIRECT_RESULTS + (
    "message", "reasoning", "additional_tools", "tool_search_call", "tool_search_output")


def _computer_result(item, call, path):
    if item.get("status") not in (None, "completed"):
        raise ValidationError("unfinished computer result", path=path + ["status"])
    at = path + ["acknowledged_safety_checks"]
    pending = {c["id"]: c for c in call["pending_safety_checks"]} if call else None
    seen = set()
    checks = item.get("acknowledged_safety_checks")
    if checks is not None and not isinstance(checks, list):
        raise ValidationError("expected an array of acknowledgements", path=at)
    for check in checks or ():
        key = check.get("id") if isinstance(check, dict) else None
        if not _short_text(key, 1024) or key in seen:
            raise ValidationError("invalid or repeated computer check ID", path=at)
        seen.add(key)
        if pending is not None:
            expected = pending.pop(key, None)
            if expected is None or any(check.get(k) is not None and check[k] != expected.get(k)
                                       for k in ("code", "message")):
                raise ValidationError("computer check differs from the call", path=at)
    if pending:
        raise ValidationError("missing computer acknowledgement", path=at)
    output = item.get("output")
    if not isinstance(output, dict) or output.get("type") != "computer_screenshot":
        raise ValidationError("expected a computer screenshot", path=path + ["output"])
    # Only retrieved history may have had its address projected away.
    if path[0] == "history" and set(output) == {"type"}:
        return
    url, file = output.get("image_url"), output.get("file_id")
    if set(output) not in ({"type", "image_url"}, {"type", "file_id"}):
        raise ValidationError("expected one screenshot source", path=path + ["output"])
    if "file_id" in output:
        if not _application_id(file):
            raise ValidationError("invalid screenshot file ID", path=path + ["output", "file_id"])
    else:
        try:
            if not isinstance(url, str):
                raise ProtocolError("expected an image URL")
            _stored_image(url)
        except ProtocolError:
            raise ValidationError("invalid screenshot source", path=path + ["output", "image_url"]) from None


def _computer_history(items, *, prior=(), resolved=False):
    # Do not impose the next turn's display dimensions on a past action.
    # A parent ID alone cannot tell us which checks it requested.
    calls, returned, other = {}, set(), set()
    for i, item in enumerate([*prior, *items], start=-len(prior)):
        kind = item.get("type")
        key = item.get("call_id")
        path = ["input", i] if i >= 0 else ["history", i + len(prior)]
        if kind not in ("computer_call", "computer_call_output"):
            if isinstance(key, str) and kind in _DIRECT_CALLS + _DIRECT_RESULTS + (
                    "tool_search_call", "tool_search_output",
                    "local_shell_call", "local_shell_call_output"):
                if key in calls or key in returned:
                    raise ValidationError("conflicting computer call ID", path=path + ["call_id"])
                other.add(key)
            continue
        if not _application_id(key) or key in other:
            raise ValidationError("invalid computer call ID", path=path + ["call_id"])
        if kind == "computer_call":
            if key in calls or key in returned:
                raise ValidationError("reused computer call ID", path=path + ["call_id"])
            if item.get("status") != "completed":
                raise ValidationError("unfinished computer call", path=path + ["status"])
            try:
                _computer_snapshot(_computer_numbers(item), None, None)
            except ResponseStreamProtocolError as error:
                raise ValidationError(str(error), path=path) from None
            calls[key] = item
        else:
            if key in returned or (resolved and key not in calls):
                raise ValidationError("orphan or duplicate computer result", path=path + ["call_id"])
            _computer_result(item, calls.get(key), path)
            returned.add(key)
    if resolved and calls.keys() - returned:
        raise ValidationError("missing computer result", path=["input"])


def _selectors(call):
    # Same four lookups as PendingFunctions. Keep the empty global namespace
    # distinct from an omitted selector. Only completed functions infer IDs.
    if call["type"] == "function_call" and call.get("status", "completed") == "completed":
        for name in (None, call["name"]):
            for space in (None, call.get("namespace", "")):
                yield name, space


def _can_pair(item):
    caller = item.get("caller")
    return (item.get("type", "message") in _LOCAL_ITEMS and "agent" not in item and
            (caller is None or isinstance(caller, dict) and caller.get("type") == "direct"))


def _call_fields(item, i):
    if item["type"] not in ("function_call", "custom_tool_call"):
        return
    for field in ("name", "namespace"):
        if field == "namespace" and field not in item:
            continue
        value = item.get(field)
        if (not isinstance(value, str) or not value or
                len(value.encode("utf-8", "replace")) > 256 or
                re.search(r"[\x00-\x1f\x7f<>]", value)):
            raise ValidationError("invalid tool " + field, path=["input", i, field])
    text = item.get("arguments")
    if isinstance(text, str) and len(text.encode("utf-8", "replace")) > 16777216:
        raise ValidationError("argument text exceeds limit", path=["input", i, "arguments"])


def _parallel_text(item):
    parts = item.get("content")
    return (item.get("role") == "assistant" and item.get("status", "completed") == "completed"
            and isinstance(parts, list) and parts and all(
                isinstance(part, dict) and part.get("type") == "output_text" for part in parts))


def _result_value(schema, output, path):
    # Only string results carry JSON. Content arrays use the wire schema.
    if not isinstance(schema, dict) or not isinstance(output, str):
        return
    try:
        value = _receipt_json(output, None, "tool result", object)
        _check_schema_value(value, schema, None, "invalid tool result")
    except ValueError:
        raise ValidationError("tool result violates output_schema", path=path + ["output"]) from None


def _archive_declarations(item, *, initial=False):
    # An archive may contain a search result without its search call, and a
    # later declaration in the same batch can replace a public slot.
    if not initial and not ((item.get("type") == "additional_tools" and item.get("role") == "developer") or
            (item.get("type") == "tool_search_output" and
             item.get("status") in (None, "completed"))):
        return
    tools = item.get("tools")
    if not isinstance(tools, list):
        return
    for outer in tools:
        if not isinstance(outer, dict):
            continue
        space, group = "", [outer]
        if outer.get("type") == "namespace":
            space, group = outer.get("name"), outer.get("tools")
        if not isinstance(space, str) or not isinstance(group, list):
            continue
        for tool in group:
            if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
                continue
            if initial and tool.get("defer_loading"):
                continue
            if tool.get("type") in ("function", "custom"):
                yield (space, tool["name"]), tool.get("output_schema") if tool["type"] == "function" else None


def _parent(item):
    caller = item.get("caller")
    return caller.get("caller_id") if isinstance(caller, dict) and caller.get("type") == "program" else ""


def _saved_calls(bindings):
    """Index caller-retained invocation records, never wire-supplied metadata."""
    result = {}
    for call, node in bindings:
        key = call.get("id") if isinstance(call, dict) else None
        if (not isinstance(key, str) or not key or key in result or len(result) >= 4096 or
                call.get("type") not in ("function_call", "custom_tool_call") or
                not isinstance(call.get("call_id"), str) or not call["call_id"] or
                not isinstance(call.get("name"), str) or not call["name"] or
                (node is not None and (not isinstance(node, dict) or call["type"] != "function_call"))):
            raise ValueError("expected unique stored tool calls and their original result schemas")
        result[key] = (call, node)
    return result


def _saved_invocation(item, saved, path):
    key = item.get("id")
    if not isinstance(key, str) or key not in saved:
        return item, None
    original, node = saved[key]
    if item.get("type") == "compaction" or not _opaque(item):
        if original.get("type") == "function_call":
            # CanonicalItem supplies status. Stored identity still distinguishes
            # omitted caller/async fields from explicit direct, null or false.
            actual = dict(item, status=item.get("status", "completed"))
            expected = dict(original, status=original.get("status", "completed"))
            if not _write_value_matches(actual, expected):
                raise ValidationError("stored invocation identity changed", path=path + ["id"])
        elif (any(item.get(k) != original.get(k) for k in
                ("type", "call_id", "name", "namespace", "arguments", "input")) or
                (item.get("status") or "completed") != (original.get("status") or "completed") or
                _parent(item) != _parent(original) or
                (item.get("async") is True) != (original.get("async") is True)):
            raise ValidationError("stored invocation identity changed", path=path + ["id"])
    return original, node


def _valid_item_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value) is not None


def _saved_outputs(outputs):
    saved = {}
    for item in outputs:
        key = item.get("id") if isinstance(item, dict) else None
        if (len(saved) >= 4096 or not _stored_tool_item(item)
                or item["type"] != "function_call_output" or key in saved
                or len(item["call_id"].encode()) > 256):
            raise ValueError("expected unique complete saved function results")
        saved[key] = item
    return saved


def validate_stored_request(validator, request, *, outputs, history=None, bindings=()):
    """Preflight with earlier function results retained by this caller.

    Use results read from this owner's original page, never from the new
    request. Check a local copy only. False still requires server resolution,
    and True never establishes ownership. Send the unmodified request.
    """
    saved = _saved_outputs(outputs)
    if saved and isinstance(request, dict):
        field = "items" if "items" in request else "input"
        rows = request.get(field)
        if isinstance(rows, list) and len(rows) <= (20 if field == "items" else 4096):
            resolved = list(rows)
            for i, row in enumerate(rows):
                key = row.get("id") if isinstance(row, dict) else None
                if not isinstance(key, str) or key not in saved:
                    continue
                # Bare references still belong to the authenticated resolver.
                if _opaque(row) and row.get("type") != "compaction":
                    continue
                # Bound full comparisons to one per saved record. The
                # ordinary batch check still rejects any repeated item ID.
                original = saved.pop(key)
                if (row.get("type") != "function_call_output" or
                        not _write_item_matches(original, row, (), (), False)):
                    raise ValidationError("stored result identity changed", path=[field, i, "id"])
                if row.get("call_id") is None:
                    resolved[i] = dict(row, call_id=original["call_id"])
            request = dict(request, **{field: resolved})
    validator.validate(request)
    return validate_stored_results(request, history=history, bindings=bindings)


def validate_stored_results(request, *, history=None, bindings=()):
    """Supplement the wire check with a complete, oldest-first snapshot if available.

    None means an unknown prefix on append. An empty list means a known empty
    conversation. For stored calls use (original call, output_schema) pairs
    from the same owner. No private contract can be inferred from a public ID.
    Run the ordinary request validator first. Raises ValidationError on a
    conflict. False means the server must resolve missing state. True refers
    only to the supplied history and bindings, never to current ownership.
    """
    if not isinstance(request, dict) or request.get("q4t_replay_only") is True:
        return False
    field = "items" if "items" in request else "input"
    items = request.get(field)
    if not isinstance(items, list) or len(items) > (20 if field == "items" else 4096):
        return False
    if history is not None and (not isinstance(history, list) or len(history) > 4096 or
                                not all(isinstance(row, dict) and not _opaque(row) for row in history)):
        raise ValueError("expected a complete, resolved conversation history")
    if not all(isinstance(row, dict) for row in items):
        return False
    complete = history is not None or (field == "input" and not any(
        request.get(key) is not None for key in
        ("prompt", "previous_response_id", "conversation", "multi_agent")))
    supplied = _saved_calls(bindings)
    # Explicit IDs can refer to any invocation in the batch, even one later
    # in an archived fragment. Implicit IDs only see preceding pending calls.
    catalog, calls, used = {}, {}, set()
    if field == "input":
        catalog.update(_archive_declarations(request, initial=True))
    prior = history or []
    combined = [*prior, *items]
    if field == "input" and history is not None and any(
            row.get("type") in ("computer_call", "computer_call_output") for row in combined):
        resolved = not any(_opaque(row) for row in items)
        _computer_history(items, prior=prior, resolved=resolved)
        if resolved:
            # Check synchronous turn boundaries across the trusted prefix.
            # Keep program-owned and other opaque combinations server-side.
            complete &= _paired_calls(combined, {}, prefix=len(prior)) is not None
    for index, submitted in enumerate(combined, start=-len(prior)):
        path = [field, index] if index >= 0 else ["history", index + len(prior)]
        row, node = _saved_invocation(submitted, supplied, path)
        if _opaque(row):
            return False  # Only the owner can resolve this reference.
        combined[index + len(prior)] = row
        catalog.update(_archive_declarations(row))
        key = row.get("call_id")
        kind = row.get("type")
        if not isinstance(key, str):
            continue
        if kind not in ("function_call", "custom_tool_call"):
            continue
        slot = row.get("namespace", ""), row.get("name")
        if (kind == "function_call" and index >= 0 and row.get("id") is None and
                not _parent(row) and all(isinstance(part, str) for part in slot)):
            node = catalog.get(slot)
        item_id = row.get("id")
        known = (isinstance(item_id, str) and item_id in supplied) or (
            index >= 0 and item_id is None and not _parent(row))
        if _parent(row):
            # Public fragments do not grant the sealed program's authority.
            # They still participate in caller-specific implicit ID lookup.
            complete = False
            if not known:
                continue
        calls.setdefault(key, []).append((row, node, known))

    pending, observed, seen = {}, {}, set()
    consistent = True
    for i, item in enumerate(combined, start=-len(prior)):
        kind = item.get("type")
        key = item.get("call_id")
        if kind in ("function_call", "custom_tool_call") and isinstance(key, str):
            consistent &= key not in seen
            seen.add(key)
        if kind == "function_call" and isinstance(key, str) and item.get("status") in (None, "completed"):
            observed[key] = item
            for selector in _stored_selectors(item):
                pending.setdefault(selector, set()).add(key)
        if kind not in ("function_call_output", "custom_tool_call_output"):
            continue
        path = [field, i]
        if i >= 0 and key is None and kind == "function_call_output":
            if item.get("id") is not None:
                # A stored projection can restore its original private target.
                return False
            selector = _parent(item), item.get("name"), item.get("namespace")
            if not all(v is None or isinstance(v, str) for v in selector):
                return False
            matches = pending.get(selector, ())
            if not matches and history is None and consistent:
                complete = False
                continue
            if not consistent or len(matches) != 1:
                raise ValidationError("expected one pending function", path=path + ["call_id"])
            key = next(iter(matches))
        if not isinstance(key, str):
            continue
        if kind == "function_call_output" and key in observed:
            invoked = observed.pop(key)
            consistent &= _parent(invoked) == _parent(item)
            for selector in _stored_selectors(invoked):
                pending[selector].discard(key)
        if key not in calls:
            continue  # Results without their invocation can be archived.
        group = calls[key]
        call, node, known = group[0]
        if i < 0:
            used.add(key)
            continue
        if key in used or len(group) != 1 or call["type"] + "_output" != kind:
            raise ValidationError("expected one matching invocation", path=path + ["call_id"])
        used.add(key)
        if _parent(call) != _parent(item):
            raise ValidationError("tool result caller mismatch", path=path + ["caller"])
        for selector in ("name", "namespace"):
            if item.get(selector) is not None and item[selector] != call.get(selector, ""):
                raise ValidationError("tool result " + selector + " mismatch", path=path + [selector])
        if kind == "function_call_output" and isinstance(item.get("output"), str):
            complete &= known
        _result_value(node, item.get("output"), path)
    return complete


def _stored_selectors(call):
    parent, name, space = _parent(call), call.get("name"), call.get("namespace", "")
    if all(isinstance(v, str) for v in (parent, name, space)):
        for selector in (None, name):
            for scope in (None, space):
                yield parent, selector, scope


def conversation_tools(validator, mode, request, schema):
    try:
        validate_stored_results(request, history=[] if mode == "create" else None)
    except ValidationError as error:
        yield error


class _Calls:
    """Each synchronous call belongs to one turn. Async calls may outlive it."""

    def __init__(self, bindings):
        self.bindings = bindings
        self.seen = set()
        self.servers = deque()
        self.pending = {}
        self.by_filter = {}
        self.synchronous = {}
        self.flush()

    def flush(self):
        if self.synchronous:
            raise ValidationError("missing output for a synchronous tool call",
                                  path=["input", next(iter(self.synchronous.values()))])
        self.steering = self.has_result = False
        self.batch_size = 0

    def start(self, item, i):
        if self.has_result:
            self.flush()
        call_id = item.get("call_id")
        search = item["type"] == "tool_search_call"
        if search and (item.get("status") or "completed") != "completed":
            return
        if search and item.get("execution") == "server":
            # Server searches use FIFO, outside the public ID namespace.
            call_id = i
            self.servers.append(i)
        elif (not isinstance(call_id, str) or not call_id or call_id in self.seen or
              len(call_id.encode("utf-8", "replace")) > 256):
            raise ValidationError("invalid or repeated call ID", path=["input", i, "call_id"])
        self.seen.add(call_id)
        self.batch_size += 1
        if self.batch_size > 128:
            raise ValidationError("tool batch exceeds 128 calls", path=["input", i])
        _call_fields(item, i)
        self.pending[call_id] = i, item
        if item.get("async") is not True:
            self.synchronous[call_id] = i
        for key in _selectors(item):
            self.by_filter.setdefault(key, set()).add(call_id)

    def finish(self, item, i):
        kind = item["type"]
        if kind == "tool_search_output" and item.get("status") == "in_progress":
            return
        path = ["input", i, "call_id"]
        call_id = item.get("call_id")
        if kind == "tool_search_output" and item.get("execution") == "server":
            call_id = self.servers.popleft() if self.servers else None
        elif kind == "function_call_output" and call_id is None:
            key = item.get("name"), item.get("namespace")
            if not all(v is None or isinstance(v, str) for v in key):
                return  # The wire schema rejects malformed filters.
            matches = self.by_filter.get(key, ())
            if len(matches) != 1:
                raise ValidationError("expected one pending function, supply call_id", path=path)
            call_id = next(iter(matches))
        elif not isinstance(call_id, str):
            return  # Never match a malformed public ID to a private FIFO index.
        if call_id not in self.pending:
            raise ValidationError("orphan or duplicate tool result", path=path)
        index, call = self.pending.pop(call_id)
        search = call["type"] == "tool_search_call"
        if kind != ("tool_search_output" if search else call["type"] + "_output"):
            raise ValidationError("tool result type mismatch", path=path)
        for field in ("name", "namespace"):
            if item.get(field) is not None and item[field] != call.get(field, ""):
                raise ValidationError("tool result " + field + " mismatch", path=["input", i, field])
        _result_value(self.bindings.get(index), item.get("output"), ["input", i])
        for key in _selectors(call):
            self.by_filter[key].remove(call_id)
        self.synchronous.pop(call_id, None)
        self.has_result = True
        if search and not self.synchronous:
            self.flush()

    def observe(self, item, i):
        kind = item.get("type", "message")
        user = kind == "message" and item.get("role") == "user"
        result = kind in _DIRECT_RESULTS or kind == "tool_search_output"
        if self.steering and (not self.synchronous or not (user or result)):
            self.flush()
        if kind == "message":
            if user and self.synchronous:
                self.steering = True
            elif not (self.synchronous and not self.has_result and _parallel_text(item)):
                self.flush()
        elif kind in ("reasoning", "additional_tools"):
            if self.has_result or kind == "additional_tools":
                self.flush()
        else:
            if kind.startswith(("shell_", "apply_patch_")) and item.get("status") == "in_progress":
                raise ValidationError("client tool is unfinished", path=["input", i, "status"])
            if result:
                self.finish(item, i)
            else:
                self.start(item, i)


def history_item_ids(validator, field, request, schema):
    """ResolveItems checks one batch, even when tool ownership needs storage."""
    items = request.get(field) if isinstance(request, dict) else None
    if not isinstance(items, list) or len(items) > (20 if field == "items" else 4096):
        return
    seen = set()
    for i, item in enumerate(items):
        item_id = item.get("id") if isinstance(item, dict) else None
        if item_id is None:
            continue  # Omission and nullability are specific to the item type.
        if not _valid_item_id(item_id) or item_id in seen:
            yield ValidationError("invalid or repeated item ID", path=[field, i, "id"])
            return
        seen.add(item_id)


def _paired_calls(items, bindings, *, prefix=0):
    """Check visible turns without resolving or editing private state."""
    if not all(_can_pair(item) for item in items):
        return None
    calls = _Calls(bindings)
    try:
        for i, item in enumerate(items, start=-prefix):
            calls.observe(item, i)
        calls.flush()
    except ValidationError as error:
        path = list(error.path)
        if prefix and len(path) >= 2 and path[0] == "input" and path[1] < 0:
            raise ValidationError(error.message, path=["history", prefix + path[1], *path[2:]]) from None
        raise
    return calls


def _pair_outputs(validator, items, bindings):
    calls = _paired_calls(items, bindings)
    if calls is None:
        return
    # Historical arguments may be the exact text rejected by the client.
    # Only a function still waiting for execution needs a JSON object.
    for i, item in calls.pending.values():
        if item["type"] == "function_call" and any(validator.descend(
                item.get("arguments"), {"x-q4t-json-object-text": True})):
            raise ValidationError("pending function requires JSON object text",
                                  path=["input", i, "arguments"])


def _history(items, catalog, resolved, bindings, discovery, listings):
    """Apply completed searches and developer declarations in input order."""
    seen, pending = set(), set()
    servers = activations = 0
    complete = True
    for i, item in enumerate(items):
        kind = item.get("type")
        if resolved and kind == "mcp_list_tools":
            label = item.get("server_label")
            if isinstance(label, str):
                # ResponsesMcpState keeps the original policy of an mcpl_
                # record private. The caller may have changed even the
                # initial declaration since the listing was issued.
                identifier = item.get("id")
                private = isinstance(identifier, str) and identifier.startswith("mcpl_")
                slot = None if private else catalog.get((None, ("mcp", label)))
                listings[label] = (i, item, slot[0] if slot else None)
            continue
        if resolved and kind == "function_call" and item.get("id") is None:
            # A later declaration can replace this slot while an async call
            # is still pending. Pin its schema before updating the catalog.
            # An explicit item ID can carry a different stored binding.
            key = item.get("namespace", ""), item.get("name")
            if all(isinstance(part, str) for part in key) and key in catalog:
                tool, _ = catalog[key]
                if tool.get("type") == "function" and isinstance(tool.get("output_schema"), dict):
                    bindings[i] = tool["output_schema"]
            continue
        if kind not in ("tool_search_call", "tool_search_output", "additional_tools"):
            continue
        status = item.get("status") or "completed"
        if resolved and kind != "additional_tools":
            server = item.get("execution") == "server"
            call = item.get("call_id")
            path = ["input", i, "call_id"]
            if server:
                if call is not None:
                    raise ValidationError("server search requires null call_id", path=path)
            elif not isinstance(call, str) or not call or len(call.encode("utf-8", "replace")) > 256:
                raise ValidationError("invalid search call ID", path=path)
            if kind == "tool_search_call":
                if not server:
                    if call in seen:
                        raise ValidationError("repeated search call ID", path=path)
                    seen.add(call)
                if status == "completed":
                    if server:
                        servers += 1
                    else:
                        pending.add(call)
                continue
            if not (servers if server else call in pending):
                raise ValidationError("orphan or duplicate search result", path=path)
            if status != "in_progress":
                if server:
                    servers -= 1
                else:
                    pending.remove(call)
        if kind == "tool_search_call":
            continue
        tools = item.get("tools")
        if not isinstance(tools, list) or len(tools) > 128:
            return False
        path = ["input", i, "tools"]
        loaded, known = _catalog(tools, path, initial=False, discovery=discovery)
        if status != "completed":
            continue
        activations += 1
        if activations > 128:
            raise ValidationError("more than 128 tool activations", path=path)
        complete &= known
        if resolved:
            # Native Merge replaces a public slot and retains siblings of
            # a reopened namespace. Program-only slots still count.
            catalog.update(loaded)
            if all((None, k) in catalog for k in _COMPUTER_TOOLS):
                raise ValidationError("conflicting computer declarations", path=path)
            if len(catalog) > 128:
                raise ValidationError("active catalog exceeds 128 tools", path=path)
    if pending or servers:
        raise ValidationError("missing result for completed tool search", path=["input"])
    return complete


def response_tools(validator, enabled, request, schema):
    """Resolve selectors only when the submitted history is self-contained."""
    if not enabled or not isinstance(request, dict):
        return
    if "x-q4t-history-item-ids" not in schema:
        # Older request documents relied on this keyword for ID checks.
        yield from history_item_ids(validator, "input", request, schema)
    tools = request.get("tools")
    if tools is None:
        tools = []
    if not isinstance(tools, list) or len(tools) > 128:
        return
    history = request.get("input")
    if not isinstance(history, list):
        history = []
    if len(history) > 4096 or not all(isinstance(item, dict) for item in history):
        return
    resolved = not any(request.get(k) is not None for k in (
        "prompt", "previous_response_id", "conversation"))
    resolved = resolved and not any(_opaque(item) for item in history)
    # Start at a private root. The enclosing schema can be either an
    # application definition or a rewritten OpenAPI bundle.
    check = type(validator)(_PARAMETERS)
    discovery = check if _discovery(tools, history) else None
    try:
        catalog, complete = _catalog(tools, ["tools"], initial=True, discovery=discovery)
        bindings, listings = {}, {}
        complete &= _history(history, catalog, resolved, bindings, discovery, listings)
        _computer_history(history, resolved=resolved)
        if resolved:
            _pair_outputs(validator, history, bindings)
            mcp = _mcp_bindings(listings, catalog, check)
    except ValidationError as error:
        yield error
        return
    choice = request.get("tool_choice")
    if not resolved:
        # Hidden history may change the catalog, never the selector syntax.
        yield from _select(choice, {}, set(), False, mcp={}, resolved=False)
        return
    text = request.get("text")
    fmt = text.get("format") if isinstance(text, dict) else None
    constrained = (isinstance(choice, dict) or choice == "required" or
                   request.get("parallel_tool_calls") is False or
                   (isinstance(fmt, dict) and fmt.get("type") in ("json_object", "json_schema")))
    active, indirect, unsafe_names, advisory = {}, set(), [], []
    for key, (tool, path) in catalog.items():
        space, name = key
        active[key] = tool["type"]
        if space is None:
            if tool["type"] == "mcp":
                _, names = mcp[tool["server_label"]]
                callers = tool.get("allowed_callers")
                if (callers is not None and "direct" not in callers) or (names is not None and not names):
                    indirect.add(key)
                continue
            if name not in _TYPED_SELECTORS or name == "programmatic_tool_calling":
                constrained = True  # Search and program adapters are strict.
            elif isinstance(tool.get("allowed_callers"), list) and "direct" not in tool["allowed_callers"]:
                indirect.add(key)
            continue
        try:
            strict = tool["type"] == "custom" or _strict_function(check, tool, path)
        except ValidationError as error:
            yield error
            return
        # Normalize all callable declarations before removing the direct
        # route. Program-only functions cannot activate sibling constraints.
        callers = tool.get("allowed_callers")
        if isinstance(callers, list) and "direct" not in callers:
            indirect.add(key)
            continue
        if strict:
            constrained = True
        elif discovery is None:
            advisory.append((tool, path))
        if (not space and not name.startswith(("q4t_ns_", "q4t_builtin_")) and
                not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)):
            unsafe_names.append(path)
    # A built-in may add private slots. It does not remove a known direct
    # function from the planner's argument checks.
    config = request.get("multi_agent")
    agents = isinstance(config, dict) and config.get("enabled") is True
    yield from _select(choice, active, indirect, complete, agents=agents, mcp=mcp)
    if not constrained or choice == "none":
        return
    if unsafe_names:
        yield ValidationError("invalid constrained tool name", path=unsafe_names[0])
        return
    for tool, path in advisory:
        try:
            _check_open(check, tool, path)
        except ValidationError as error:
            yield error
            return
