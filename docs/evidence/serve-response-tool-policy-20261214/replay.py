"""Keep the recorded output fixed. Vary only the requesting tool policy."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / "serve-response-call-identity-20261214"
BINDING = HERE.parent / "serve-response-result-binding-20261214"
sys.path.insert(0, str(PREVIOUS))
import cases
import reader
import sdk


def matrix():
    rows = {}
    native = cases.originals()

    def add(name, kind="namespace-function", valid=False, **opts):
        row = deepcopy(native[kind])
        row.pop("wire")
        row.update(valid=valid)
        row["request"].update(opts)
        rows[name] = row
        return row

    function = dict(type="function", name="project.read_project_record")
    catalog = dict(function, name="catalog.read_project_record")
    def allowed(*tools):
        return dict(type="allowed_tools", tools=list(tools), mode="auto")
    add("qualified", valid=True, tool_choice=function)
    add("different-member", tool_choice=catalog)
    add("ambiguous", tool_choice=dict(function, name="read_project_record"))
    add("global-shadow", tool_choice=dict(function, name="read_project_record"))["request"]["tools"].append(
        dict(function, name="read_project_record"))
    add("global-dotted", tool_choice=function)["request"]["tools"].append(dict(function))
    add("missing-namespace")["request"]["tools"].pop(0)
    add("none", tool_choice="none")
    add("none-empty", tool_choice="none", tools=[])
    add("none-inherited", tool_choice="none", previous_response_id="resp_parent")
    add("empty", tools=[])
    add("wrong-name", tools=[function])
    add("unlisted", tool_choice=allowed(catalog))
    add("listed", valid=True, tool_choice=allowed(catalog, function))
    add("wrong-family", tool_choice=dict(type="custom", name="project.read_project_record"))
    add("disabled-custom", "namespace-custom", tool_choice="none")
    add("unique-short", "namespace-custom", valid=True, tool_choice=dict(type="custom", name="raw"))
    add("mixed", "mixed", valid=True, tool_choice="required")
    add("mixed-denied", "mixed", tool_choice=allowed(dict(type="custom", name="lookup")))
    add("caller-denied", "program-function")["request"]["tools"][1]["tools"][0]["allowed_callers"] = ["direct"]
    add("caller-allowed", "program-custom", valid=True, tool_choice=dict(type="programmatic_tool_calling"))
    add("program-only")["request"]["tools"][0]["tools"][0]["allowed_callers"] = ["programmatic"]
    add("async", "async-function", valid=True)
    add("unexpected-async", "async-custom")["request"]["tools"][0]["tools"][0]["async"] = False
    add("missing-async")["request"]["tools"][0]["tools"][0]["async"] = True
    add("review", "reviewed", valid=True, tool_choice="required")
    add("terminated", "truncated", valid=True, tool_choice="none")
    add("inherited", valid=True, tools=[], previous_response_id="resp_parent")
    add("dynamic", valid=True, tools=[dict(type="tool_search", execution="client")])
    add("dynamic-none", tools=[dict(type="tool_search", execution="client")], tool_choice="none")
    add("reference", valid=True, tools=[], input=[dict(id="item")])
    add("late-program", "program-function", valid=True, tools=[], previous_response_id="resp_parent")
    add("allow-program", "program-function", valid=True, tool_choice=allowed(dict(type="programmatic_tool_calling")))
    add("none-program", "program-function", tool_choice="none")
    add("program-off", "program-custom")["request"]["tools"][0]["enabled"] = False
    add("program-async", "program-function")["request"]["tools"][1]["tools"][0]["async"] = True
    for key, replacement in (("no-parent", []), ("other-parent", [dict(type="program", call_id="p")])):
        row = add(key, "program-custom")
        row["events"] = []
        row["resource"]["output"][:-1] = replacement
    row = add("ended-parent", "program-function")
    row["events"] = []
    parent = row["resource"]["output"][0]["call_id"]
    row["resource"]["output"].insert(1, dict(type="program_output", call_id=parent))
    add("dynamic-wrong-choice", previous_response_id="resp_parent", tool_choice=catalog)
    add("dynamic-same-choice", valid=True, conversation="conv_1", tool_choice=function)
    add("additional-tools", valid=True, tools=[], input=[
        dict(type="additional_tools", role="developer", tools=native["namespace-function"]["request"]["tools"])])
    for method in ("lookup", "suffix", "json"):
        for valid in (False, True):
            row = add(method + "-" + str(valid), valid=valid, tool_choice=function if valid else catalog)
            if method == "lookup":
                row.update(events=row["events"][:8], lookup=True)
            elif method == "suffix":
                row.update(events=row["events"][8:], start=7)
            else:
                row["events"] = []
    raw, requests = [json.loads(gzip.decompress((BINDING / (name + ".json.gz")).read_bytes()))
                     for name in ("http", "requests")]
    for name in ("call", "nullable", "omitted"):
        events = [json.loads(line[6:]) for line in raw[name].splitlines() if line.startswith("data: {")]
        resource = events[-1]["response"] if events else json.loads(raw[name])
        rows["tls-" + name] = dict(events=events, resource=resource, request=json.loads(requests[name]),
                                    valid=True, start=None, lookup=False)
    return rows


def read(directory, mode):
    # Reuse the synchronous and asynchronous cursor assertions and Node harness.
    with patch.object(reader, "cases", matrix):
        return reader.read(directory, mode)


def transport():
    rows = matrix()
    for row in rows.values():
        row["wire"] = "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n"
                              for e in row["events"]) or json.dumps(row["resource"])
    with patch.object(sdk, "cases", lambda: rows):
        return sdk.fixtures()


if __name__ == "__main__":
    if sys.argv[1] == "sdk":
        result = sdk.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = read(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))
