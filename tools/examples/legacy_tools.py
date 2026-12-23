"""Opt in to modern Chat tool replies while keeping legacy messages intact."""
import re

if __package__:
    from .chat_client import MAX_TOOL_CALLS, dump_json, load_json, require
else:
    from chat_client import MAX_TOOL_CALLS, dump_json, load_json, require


def migrate_legacy_functions(request):
    """Return an independent request for tool_calls, without sending or retrying.

    A missing parallel_tool_calls keeps the single-call limit. To opt into a
    batch, pass True on the input to this converter. Keep the prior messages
    and use append_tool_results for the next assistant turn. The server still
    checks the complete history and the parameter schemas.
    """
    body = load_json(dump_json(request), exact_numbers=True)
    require(isinstance(body, dict), "request")
    require(isinstance(body.get("messages"), list) and body["messages"], "messages")
    require(body.get("parse_response", True) is True, "parse_response")
    for field in ("tools", "tool_choice"):
        require(body.pop(field, None) is None, field)
    functions = body.pop("functions", None)
    choice = body.pop("function_call", None)
    require(functions is not None or choice is not None, "functions")
    require(type(body.setdefault("parallel_tool_calls", False)) is bool, "parallel_tool_calls")
    names = set()
    if functions is not None:
        require(isinstance(functions, list) and 1 <= len(functions) <= MAX_TOOL_CALLS, "functions")
        body["tools"] = []
        for i, fn in enumerate(functions):
            path = f"functions[{i}]"
            require(isinstance(fn, dict) and
                    fn.keys() <= {"name", "description", "parameters", "strict"}, path)
            name = fn.get("name")
            require(isinstance(name, str) and re.fullmatch("[A-Za-z0-9_-]{1,64}", name)
                    and name not in names, path + ".name")
            names.add(name)
            if "description" in fn:
                require(isinstance(fn["description"], str), path + ".description")
            if "parameters" in fn:
                require(isinstance(fn["parameters"], dict), path + ".parameters")
            require(fn.get("strict") is None or type(fn["strict"]) is bool, path + ".strict")
            body["tools"].append(dict(type="function", function=fn))
    if isinstance(choice, dict):
        require(choice.keys() == {"name"} and isinstance(choice["name"], str)
                and choice["name"] in names, "function_call.name")
        body["tool_choice"] = dict(type="function", function=choice)
    elif choice is not None:
        require(choice in ("none", "auto"), "function_call")
        body["tool_choice"] = choice
    return body
