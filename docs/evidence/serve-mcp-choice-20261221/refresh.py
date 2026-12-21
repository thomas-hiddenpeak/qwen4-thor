"""Local selection conditions, including directories eligible for refresh."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]


def cases():
    server = dict(type="mcp", server_label="r", server_url="https://no-request.invalid/mcp")
    ref = dict(type="mcp", server_label="r", name="read")
    old = dict(name="old", input_schema={"type": "object"})
    listing = dict(type="mcp_list_tools", id="catalog", server_label="r", tools=[old])
    question = dict(role="user", content="test")

    def request(item, decl=server, choice=ref, update=None):
        inputs = [item]
        if update is not None:
            inputs.append(dict(type="additional_tools", role="developer", tools=[update]))
        return dict(tools=[decl], tool_choice=choice, input=[*inputs, question])

    for field, number in (("minimum", 1), ("minimum", "EXACT"), ("annotations", "EXACT")):
        entry = dict(old, name="read")
        if field == "minimum":
            entry["input_schema"] = dict(type="object", properties={"n": dict(type="number", minimum=number)})
        else:
            entry["annotations"] = dict(weight=number)
        public = dict(listing, tools=[entry])
        key = field + "-" + str(number)
        yield key, True, request(public)
        yield key + "-other", False, request(public, choice=dict(ref, name="other"))
    failed = dict(listing, tools=[], error="offline")
    yield "failed", True, request(failed)
    yield "required", True, request(failed, choice="required")
    yield "not-empty", False, request(dict(failed, tools=[old]))
    yield "excluded", False, request(failed, dict(server, allowed_tools=["old"]))
    yield "filter-empty", False, request(failed, dict(server, allowed_tools=[]), "required")
    yield "indirect", False, request(failed, dict(server, allowed_callers=["programmatic"]))
    alternate = dict(server, server_url="https://replacement.invalid/mcp")
    limited = dict(server, allowed_tools=["old"])
    yield "moved", True, request(listing, update=alternate)
    yield "widened", True, request(listing, limited, update=server)
    yield "unchanged", False, request(listing, update=server)
    yield "narrowed", False, request(listing, update=limited)
    yield "failed-latest", True, dict(request(listing), input=[listing, dict(failed, id="new"), question])
    yield "success-latest", False, dict(request(failed), input=[failed, dict(listing, id="new"), question])
    many = [dict(old, name="t" + str(i)) for i in range(129)]
    yield "old-capacity", True, request(dict(listing, tools=many), update=alternate)
    yield "invalid-hint", False, request(dict(listing, tools=[dict(old, annotations={"readOnlyHint": 1})]),
                                         update=alternate)
    # The original target and declaration for a service-issued directory
    # are in the server's private store, not in the top-level tools.
    saved = dict(listing, id="mcpl_" + "1" * 32)
    yield "private-select", True, request(saved)
    yield "private-wide", True, request(dict(saved, tools=[]), choice="required")
    yield "private-filter", False, request(saved, limited)
    yield "private-no-direct", False, request(saved, dict(server, allowed_callers=["programmatic"]))
    yield "private-read", True, request(saved, dict(server, allowed_tools={"read_only": True}),
                                       dict(ref, name="old"))
    yield "private-size", True, request(dict(saved, tools=many))
    yield "private-invalid", False, request(dict(saved, tools=[old, old]))
    yield "private-wrong-label", False, request(saved, choice=dict(ref, server_label="other"))
    yield "private-latest", True, dict(request(saved), input=[listing, saved, question])
    yield "private-superseded", False, dict(request(saved), input=[saved, listing, question])


def raw(obj):
    return json.dumps(obj, separators=(",", ":")).replace('"EXACT"', "0.10000000000000001")


if __name__ == "__main__":
    if sys.argv[1:] == ["--native-input"]:
        # Preparation probe has no discovery stage. Compare only fixed listings.
        for key, _, obj in cases():
            if key.startswith(("minimum-", "annotations-")):
                print(raw(obj))
        sys.exit()
    from tools.serve_protocol.check_contract import strict_json
    from replay import validators
    samples = [(k, strict_json(raw(obj))) for k, _, obj in cases()]
    observed = {}
    for channel, check in validators():
        observed[channel] = {}
        for key, obj in samples:
            saved = repr(obj)
            observed[channel][key] = check.is_valid(obj)
            assert repr(obj) == saved
    print(json.dumps(observed, indent=2))
