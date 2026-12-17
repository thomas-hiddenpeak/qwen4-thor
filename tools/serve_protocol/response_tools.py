"""Request-local checks for Responses function and custom tool identities."""
from collections import deque
import re

from jsonschema import ValidationError

from tools.serve_responses.stream_client import _check_schema_value, _receipt_json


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


def _select(choice, active, indirect):
    if choice == "required" and not active.keys() - indirect:
        yield ValidationError("a callable tool is required", path=["tools"])
    if not isinstance(choice, dict):
        return
    allowed = choice.get("type") == "allowed_tools"
    entries = choice.get("tools") if allowed else [choice]
    if not isinstance(entries, list):
        return
    seen = set()
    for i, ref in enumerate(entries):
        if not isinstance(ref, dict) or ref.get("type") not in ("function", "custom"):
            continue  # The native planner resolves built-in selectors.
        path = ["tool_choice"] + (["tools", i] if allowed else [])
        target = _resolve(ref, active)
        if target is None or target in seen:
            yield ValidationError("unknown, ambiguous or repeated tool", path=path + ["name"])
            return
        if target in indirect:
            yield ValidationError("selected tool requires a program caller", path=path)
            return
        seen.add(target)


def _catalog(tools, prefix, *, initial):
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
            if kind == "tool_search" and not space:
                # One native search slot. It counts toward required selection
                # and capacity but has no public function or custom name.
                key = (None, "tool_search")
                if key in visible:
                    raise ValidationError("duplicate tool search", path=path)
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
            # Discovery loads the returned definition even if its original
            # declaration was deferred. Only the initial catalog hides it.
            if not initial or not tool.get("defer_loading"):
                visible[key] = (tool, field)
    return visible, complete


def _opaque(item):
    # Missing/null type with just an ID is also a stored item reference.
    return (item.get("type") in ("item_reference", "compaction") or
            (item.get("type") is None and "id" in item and "role" not in item))


_DIRECT_CALLS = ("function_call", "custom_tool_call", "shell_call", "apply_patch_call")
_DIRECT_RESULTS = tuple(kind + "_output" for kind in _DIRECT_CALLS)
_LOCAL_ITEMS = _DIRECT_CALLS + _DIRECT_RESULTS + (
    "message", "reasoning", "additional_tools", "tool_search_call", "tool_search_output")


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
        output = item.get("output")
        # Only string results carry JSON. Content arrays use the wire schema.
        if index in self.bindings and isinstance(output, str):
            try:
                value = _receipt_json(output, None, "tool result", object)
                _check_schema_value(value, self.bindings[index], None, "invalid tool result")
            except ValueError:
                raise ValidationError("tool result violates output_schema",
                                      path=["input", i, "output"]) from None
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


def _pair_outputs(validator, items, bindings):
    """Check visible turns without resolving or editing private state."""
    if not all(_can_pair(item) for item in items):
        return
    calls = _Calls(bindings)
    item_ids = set()
    for i, item in enumerate(items):
        item_id = item.get("id")
        if item_id is not None:
            if (not isinstance(item_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", item_id)
                    or item_id in item_ids):
                raise ValidationError("invalid or repeated item ID", path=["input", i, "id"])
            item_ids.add(item_id)
        calls.observe(item, i)
    calls.flush()
    # Historical arguments may be the exact text rejected by the client.
    # Only a function still waiting for execution needs a JSON object.
    for i, item in calls.pending.values():
        if item["type"] == "function_call" and any(validator.descend(
                item.get("arguments"), {"x-q4t-json-object-text": True})):
            raise ValidationError("pending function requires JSON object text",
                                  path=["input", i, "arguments"])


def _history(items, catalog, resolved, bindings):
    """Apply completed searches and developer declarations in input order."""
    seen, pending = set(), set()
    servers = activations = 0
    complete = True
    for i, item in enumerate(items):
        kind = item.get("type")
        if resolved and kind == "function_call":
            # A later declaration can replace this slot while an async call
            # is still pending. Pin its schema before updating the catalog.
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
        loaded, known = _catalog(tools, path, initial=False)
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
            if len(catalog) > 128:
                raise ValidationError("active catalog exceeds 128 tools", path=path)
    if pending or servers:
        raise ValidationError("missing result for completed tool search", path=["input"])
    return complete


def response_tools(validator, enabled, request, schema):
    """Resolve selectors only when the submitted history is self-contained."""
    if not enabled or not isinstance(request, dict):
        return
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
        "prompt", "previous_response_id", "conversation", "multi_agent"))
    resolved = resolved and not any(_opaque(item) for item in history)
    try:
        catalog, complete = _catalog(tools, ["tools"], initial=True)
        bindings = {}
        complete &= _history(history, catalog, resolved, bindings)
        if resolved:
            _pair_outputs(validator, history, bindings)
    except ValidationError as error:
        yield error
        return
    if not complete or not resolved:
        return
    choice = request.get("tool_choice")
    text = request.get("text")
    fmt = text.get("format") if isinstance(text, dict) else None
    constrained = (isinstance(choice, dict) or choice == "required" or
                   request.get("parallel_tool_calls") is False or
                   (isinstance(fmt, dict) and fmt.get("type") in ("json_object", "json_schema")))
    active, indirect, unsafe_names = {}, set(), []
    for key, (tool, path) in catalog.items():
        space, name = key
        active[key] = tool["type"]
        if space is None:
            continue
        callers = tool.get("allowed_callers")
        if isinstance(callers, list) and "direct" not in callers:
            indirect.add(key)
            continue
        strict = tool.get("strict")
        if tool["type"] == "custom" or strict is True or (strict is None and tool.get("parameters") is None):
            constrained = True
        if (not space and not name.startswith(("q4t_ns_", "q4t_builtin_")) and
                not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)):
            unsafe_names.append(path)
    yield from _select(choice, active, indirect)
    if constrained and choice != "none" and unsafe_names:
        yield ValidationError("invalid constrained tool name", path=unsafe_names[0])
