"""Companion checks for persisted definitions, without rendering private inputs."""
from jsonschema import ValidationError


def _parts(text, variables, used, path, *, instructions=False):
    """Count the static prefix parts just as prompt_template.cpp does."""
    if not isinstance(text, str):
        return 1  # Non-text parts are checked by the underlying schema.
    start = count = 0
    while start < len(text):
        opening = text.find("{{", start)
        if opening < 0:
            return count + 1
        closing = text.find("}}", opening + 2)
        if closing < 0:
            raise ValidationError("unclosed prompt variable", path=path)
        name = text[opening+2:closing].strip(" ")
        # The declaration schema validates every key, including byte length.
        if not name or len(name) > 64 or name not in variables:
            raise ValidationError("invalid or undeclared prompt variable", path=path)
        if instructions and variables[name] not in ("string", "input_text"):
            raise ValidationError("media variables require message content", path=path)
        used.add(name)
        count += 1 + (opening > start)
        if count > 1024:
            break
        start = closing + 2
    return max(count, 1)  # An empty input_text still occupies one part.


def prompt_variables(validator, enabled, definition, schema):
    if not enabled or not isinstance(definition, dict):
        return
    variables = definition.get("variables")
    request = definition.get("request")
    if not isinstance(variables, dict) or len(variables) > 64 or not isinstance(request, dict):
        return
    used = set()
    path = ["request", "instructions"]
    try:
        if _parts(request.get("instructions"), variables, used, path, instructions=True) > 1024:
            raise ValidationError("prompt instructions exceed 1024 parts", path=path)
        items = request.get("input")
        if isinstance(items, str):
            items = [{"role": "user", "content": items}]
        if isinstance(items, list) and len(items) <= 512:
            for i, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                kind = item.get("type")
                if kind != "message" and (kind or "role" not in item):
                    continue
                path = ["request", "input", i, "content"]
                content = item.get("content")
                if isinstance(content, str):
                    content = [{"type": "input_text", "text": content}]
                if not isinstance(content, list):
                    continue
                count = 0
                for j, part in enumerate(content):
                    if isinstance(part, dict) and part.get("type") == "input_text":
                        count += _parts(part.get("text"), variables, used, path + [j, "text"])
                    else:
                        count += 1
                    if count > 1024:
                        raise ValidationError("prompt message exceeds 1024 parts", path=path)
    except ValidationError as error:
        yield error
        return
    if len(used) != len(variables):
        yield ValidationError("unused prompt variable", path=["variables"])


def prompt_search_history(validator, enabled, items, schema):
    """Pair saved Responses search calls as in ResolveResponsesToolHistory."""
    if not enabled or not isinstance(items, list) or len(items) > 512:
        return  # The parent schema enforces the template item bound.
    seen, pending, servers = set(), set(), 0
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind not in ("tool_search_call", "tool_search_output"):
            continue
        status = item.get("status")
        if not isinstance(status, str):
            status = "completed"
        key = item.get("call_id")
        error = None
        if item.get("execution") == "server":
            if key is not None:
                error = "server search ID must be null"
            elif kind == "tool_search_call":
                if status == "completed":
                    servers += 1
            elif not servers:
                error = "missing server search call"
            elif status != "in_progress":
                servers -= 1
        elif (not isinstance(key, str) or not 1 <= len(key) <= 256
              or len(key.encode("utf-8")) > 256):
            error = "invalid client search ID"
        elif kind == "tool_search_call":
            if key in seen:
                error = "duplicate client search ID"
            seen.add(key)
            if status == "completed":
                pending.add(key)
        elif key not in pending:
            error = "missing client search call"
        elif status != "in_progress":
            pending.remove(key)
        if error:
            yield ValidationError(error, path=[i, "call_id"])
            return
    if pending or servers:
        yield ValidationError("missing search result for completed call")
