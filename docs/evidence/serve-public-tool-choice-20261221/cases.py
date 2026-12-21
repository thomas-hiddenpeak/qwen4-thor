"""Inert Responses tool declarations, deliberately without commands or actions."""
import json


def cases():
    for kind in ("local_shell", "shell", "apply_patch"):
        ref = dict(type=kind)
        tool = dict(ref, environment=dict(type="local")) if kind == "shell" else ref
        fn = dict(type="function", name=kind)
        for mode, choice in (("direct", ref), ("allowed", dict(type="allowed_tools",
                             mode="required", tools=[ref]))):
            common = dict(input="read", tool_choice=choice)
            def row(name, ok, tools, **values):
                return f"{kind}/{mode}/{name}", ok, dict(common, tools=tools, **values)
            yield row("missing", False, [])
            yield row("enabled", True, [tool])
            yield row("twice", False, [tool, tool])
            yield row("function", False, [fn])
            yield row("both", True, [fn, tool])
            yield row("different", False, [dict(type="computer")])
            update = dict(type="additional_tools", role="developer", tools=[tool])
            yield row("update", True, [], input=[update])
            if kind == "local_shell":
                yield row("invalid-caller", False, [dict(tool, allowed_callers=["direct"])])
            else:
                hidden = dict(tool, allowed_callers=["programmatic"])
                yield row("hidden", False, [hidden])
                yield row("reopened", True, [hidden], input=[update])
                yield row("closed", False, [tool], input=[dict(update, tools=[hidden])])
                yield row("null", True, [dict(tool, allowed_callers=None)])
                yield row("direct-call", True, [dict(tool, allowed_callers=["direct"])])
                yield row("dual", True, [dict(tool, allowed_callers=["direct", "programmatic"])])
                yield row("empty", False, [dict(tool, allowed_callers=[])])
                yield row("repeated", False, [dict(tool, allowed_callers=["direct", "direct"])])


if __name__ == "__main__":
    for name, expected, request in cases():
        print(json.dumps(request, separators=(",", ":")))
