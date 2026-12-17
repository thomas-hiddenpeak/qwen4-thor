"""Request-local checks for Responses function and custom tool identities."""
import re

from jsonschema import ValidationError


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


def _select(choice, active):
    if choice == "required" and not active:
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
        seen.add(target)


def response_tools(validator, enabled, request, schema):
    """Check inline identities without inventing a server-side catalog."""
    if not enabled or not isinstance(request, dict):
        return
    tools = request.get("tools")
    if tools is None:
        tools = []
    if not isinstance(tools, list) or len(tools) > 128:
        return
    # History, prompts and built-ins may supply more tools or remap selectors.
    history = request.get("input")
    complete = not any(request.get(k) is not None for k in (
        "prompt", "previous_response_id", "conversation", "multi_agent"))
    if isinstance(history, list) and any(isinstance(item, dict) and item.get("type") in
            ("additional_tools", "tool_search_call", "tool_search_output") for item in history):
        complete = False
    choice = request.get("tool_choice")
    text = request.get("text")
    fmt = text.get("format") if isinstance(text, dict) else None
    constrained = (isinstance(choice, dict) or choice == "required" or
                   request.get("parallel_tool_calls") is False or
                   (isinstance(fmt, dict) and fmt.get("type") in ("json_object", "json_schema")))
    namespaces, declared, active = set(), set(), {}
    unsafe_names = []
    expanded = 0
    for i, outer in enumerate(tools):
        if not isinstance(outer, dict):
            return  # Wire shape errors are handled by the SDK graph.
        space, entries = "", [outer]
        if outer.get("type") == "namespace":
            space, entries = outer.get("name"), outer.get("tools")
            if not isinstance(space, str) or not isinstance(entries, list):
                return
            if space in namespaces:
                yield ValidationError("duplicate namespace", path=["tools", i, "name"])
                return
            namespaces.add(space)
        expanded += len(entries)
        if expanded > 128:
            yield ValidationError("more than 128 expanded tools", path=["tools", i])
            return
        for j, tool in enumerate(entries):
            if not isinstance(tool, dict):
                return
            kind, name = tool.get("type"), tool.get("name")
            if kind not in ("function", "custom"):
                complete = False
                continue
            if not isinstance(name, str):
                return
            path = ["tools", i] + (["tools", j] if space else []) + ["name"]
            key = (space, name)
            if key in declared:
                yield ValidationError("duplicate public tool", path=path)
                return
            declared.add(key)
            callers = tool.get("allowed_callers")
            if tool.get("defer_loading") or (isinstance(callers, list) and "direct" not in callers):
                continue
            active[key] = kind
            # Omitted or null parameters create the empty strict object.
            # Other inferred schemas can fall back to advisory mode.
            strict = tool.get("strict")
            if kind == "custom" or strict is True or (strict is None and tool.get("parameters") is None):
                constrained = True
            # Namespaces and reserved public prefixes get a safe hash alias.
            if (not space and not name.startswith(("q4t_ns_", "q4t_builtin_")) and
                    not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)):
                unsafe_names.append(path)
    if complete:
        yield from _select(choice, active)
        if constrained and choice != "none" and unsafe_names:
            yield ValidationError("invalid constrained tool name", path=unsafe_names[0])
