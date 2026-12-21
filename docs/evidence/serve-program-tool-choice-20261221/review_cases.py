"""Inert MCP catalogs and nullable interpreter options, without any transport."""
import json


def cases():
    alias = dict(type="mcp", server_label="project", name="lookup")
    server = dict(type="mcp", server_label="project", server_url="https://no-request.invalid/mcp")
    local = dict(type="function", name="task")
    entry = dict(name="lookup", input_schema=dict(
        type="object", properties={}, additionalProperties=False))
    history = [dict(type="mcp_list_tools", id="mcp_catalog", server_label="project",
                    tools=[entry]), dict(role="user", content="test")]
    python = dict(type="code_interpreter")
    program = dict(type="programmatic_tool_calling")
    for ref in (python, program):
        tool = dict(ref, container=dict(type="auto")) if ref == python else ref
        for label, ok, selected in (
                ("function", True, local), ("mcp", True, alias),
                ("lookup", False, dict(type="function", name="lookup")),
                ("missing", False, dict(type="function", name="missing")),
                ("custom", False, dict(type="custom", name="missing")),
                ("private", False, dict(type="function", name="q4t_web_search_0"))):
            choice = dict(type="allowed_tools", mode="required", tools=[ref, selected])
            yield (ref["type"]+"/"+label, ok,
                   dict(input=history, tools=[tool, server, local], tool_choice=choice))
    for pos in ("direct", "update"):
        for tag, ok, options in (
                ("default", True, {}), ("null", True, dict(memory_limit=None)),
                ("1g", True, dict(memory_limit="1g")), ("64g", True, dict(memory_limit="64g")),
                ("bad", False, dict(memory_limit="unknown")), ("number", False, dict(memory_limit=1))):
            tool = dict(python, container=dict(type="auto", **options))
            req = dict(input="read", tools=[tool], tool_choice=python)
            if pos == "update":
                req.update(input=[dict(type="additional_tools", role="developer", tools=[tool])],
                           tools=[local], tool_choice=dict(type="allowed_tools", mode="required",
                                                          tools=[python, local]))
            yield "memory/"+pos+"/"+tag, ok, req


if __name__ == "__main__":
    for _, _, request in cases():
        print(json.dumps(request, separators=(",", ":")))
