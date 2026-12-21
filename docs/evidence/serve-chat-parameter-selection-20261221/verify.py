"""Compare the shipped Chat contracts with the CPU planner at this revision."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROBE = HERE.parent / "serve-chat-stored-turn-wire-20261221/probe.json"
sys.path.insert(0, str(ROOT))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases():
    user = dict(role="user", content="查版本")
    previous = dict(name="read", arguments="{}")
    history = [user, dict(role="assistant", content=None, tool_calls=[
        dict(id="prior", type="function", function=previous)]),
        dict(role="tool", tool_call_id="prior", content="v1"), user]
    named = dict(type="function", function=dict(name="read"))
    allow = lambda tools: dict(type="allowed_tools", allowed_tools=dict(mode="auto", tools=tools))
    formats = dict(response_format=dict(type="json_object"))
    sibling = dict(type="function", function=dict(name="other", strict=True))
    custom = dict(type="custom", custom=dict(name="literal"))
    # Malformed nested declarations, plus legal open and recursive alternatives.
    shapes = {
        "missing-ref": (False, {"$ref": "#/$defs/not_here"}),
        "unknown-type": (False, dict(properties=dict(v=dict(type="text")))),
        "bounds": (False, dict(additionalProperties=dict(minLength=3, maxLength=1))),
        "unknown-key": (False, dict(properties=dict(v=dict(unrecognized=True)))),
        "open": (True, dict(type="object", properties=dict(v=True), additionalProperties=True)),
        "ref": (True, {"$defs": {"a/b": False}, "properties": {"v": {"$ref": "#/$defs/a~1b"}}}),
        "recursive": (True, {"additionalProperties": {"$ref": "#"}}),
    }
    for label, (valid, params) in shapes.items():
        fn = dict(name="read", parameters=params)
        for key, compile_args, extra in [
                ("implicit", False, {}), ("auto", False, dict(tool_choice="auto")),
                ("parallel", False, dict(parallel_tool_calls=True, response_format=None)),
                ("single", True, dict(parallel_tool_calls=False)),
                ("force", True, dict(tool_choice="required")), ("named", True, dict(tool_choice=named)),
                ("json", True, formats),
                ("disabled", False, dict(tool_choice="none", **formats)),
                ("empty", False, dict(tool_choice=allow([]), parallel_tool_calls=False)),
                ("selected", True, dict(tool_choice=allow([named]))),
                ("filtered", True, dict(tool_choice=allow([dict(type="function", function=dict(name="other"))]))),
                ("strict", True, {}), ("custom", True, {})]:
            tools = [dict(type="function", function=fn)]
            if key in ("strict", "filtered"):
                tools.append(sibling if key == "strict" else dict(type="function", function=dict(name="other")))
            if key == "custom":
                tools.append(custom)
            yield f"{label}-{key}", valid or not compile_args, dict(messages=history, tools=tools, **extra)
        for key, compile_args, extra in [
                ("implicit", True, {}), ("auto", True, dict(function_call="auto", parallel_tool_calls=False)),
                ("parallel", False, dict(parallel_tool_calls=True, function_call=None, tool_choice=None)),
                ("named", True, dict(parallel_tool_calls=True, function_call=dict(name="read"))),
                ("strict", True, dict(parallel_tool_calls=True)),
                ("json", True, dict(parallel_tool_calls=True, **formats)),
                ("disabled", False, dict(function_call="none", **formats))]:
            functions = [dict(fn, strict=None if key == "parallel" else False)]
            if key == "strict":
                functions.append(sibling["function"])
            yield f"{label}-legacy-{key}", valid or not compile_args, dict(
                messages=history, functions=functions, **extra)


def check_native(rows, results):
    for (identifier, expected, body), row in zip(rows, results, strict=True):
        assert row["accepted"] == expected, (identifier, row)
        if expected:
            parallel = body.get("parallel_tool_calls", "tools" in body)
            assert row["plan"] == dict(parallel_tool_calls=parallel,
                                       legacy_output="functions" in body and not parallel), identifier
        else:
            field = "functions[0].parameters" if "functions" in body else "tools[0].function.parameters"
            assert row["response"]["error"]["param"].startswith(field), (identifier, row)


def native(binary, rows):
    identity = json.loads(PROBE.read_bytes())
    assert digest(binary) == identity["result"]["binary_sha256"]
    header = binary.parent / "generated/q4t/server/chat_protocol_identity.h"
    assert digest(header) == identity["protocol_header_sha256"]
    for path, expected in (identity["sources"] | identity["headers"]).items():
        assert digest(ROOT / path) == expected, path
    requests = []
    for _, _, request in rows:
        for kind, body in [("chat", request), ("preflight", dict(request=request))]:
            requests.append(json.dumps(dict(kind=kind, raw=json.dumps(body), report_plan=True)))
    result = subprocess.run([binary], input="\n".join(requests) + "\n", text=True,
                            check=True, capture_output=True, timeout=45)
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert not result.stderr and len(replies) == len(requests)
    assert replies[::2] == replies[1::2]
    check_native(rows, replies[::2])
    return dict(probe=digest(binary), observations=replies[::2])


def validate(rows):
    from tools.serve_protocol.check_contract import Validator, load_validators
    routes = load_validators()
    docs = ROOT / "docs"
    bundle = json.loads((docs / "serve-openapi-bundle-v1.json").read_bytes())

    def bundled(path):
        spec = bundle["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
        return Validator(dict(components=bundle["components"], allOf=[spec]))

    chat = bundled("/v1/chat/completions")
    preflight = bundled("/v1/chat/preflight")
    text, vision = (Validator(json.loads((docs / f"serve-{name}-request-v1.schema.json").read_bytes()))
                    for name in ("chat", "vision"))
    results = {}
    for identifier, expected, body in rows:
        envelope = dict(request=body)
        lookup = dict(body, store=True, q4t_replay_only=True)
        results[identifier] = dict(text=text.is_valid(body), vision=vision.is_valid(body),
            chat=routes["chat"].is_valid(body), preflight=routes["preflight"].is_valid(envelope),
            lookup=routes["chat"].is_valid(lookup), bundled_chat=chat.is_valid(body),
            bundled_preflight=preflight.is_valid(envelope), bundled_lookup=chat.is_valid(lookup))
    return results


def summarize(rows, results):
    wrong = [name for name, expected, _ in rows if set(results[name].values()) != {expected}]
    print(len(rows), "requests,", sum(len(v) for v in results.values()), "checks,",
          len(wrong), "requests with mismatches", wrong[:6], flush=True)
    return wrong


if __name__ == "__main__":
    rows = list(cases())
    assert len({name for name, _, _ in rows}) == len(rows)
    if len(sys.argv) == 3:
        data = native(Path(sys.argv[1]), rows)
        data["before"] = validate(rows)
        assert summarize(rows, data["before"])
        Path(sys.argv[2]).write_text(json.dumps(data))
    else:
        if len(sys.argv) == 2:
            data = json.loads(Path(sys.argv[1]).read_bytes())
            data["after"] = validate(rows)
            assert not summarize(rows, data["after"])
            (HERE / "results.json.gz").write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
        data = json.loads(gzip.decompress((HERE / "results.json.gz").read_bytes()))
        assert data["probe"] == json.loads(PROBE.read_bytes())["result"]["binary_sha256"]
        assert len(summarize(rows, data["before"])) == 52
        expected_ids = {name for name, _, _ in rows}
        for phase in ("before", "after"):
            assert data[phase].keys() == expected_ids
            for entries in data[phase].values():
                assert entries.keys() == {"text", "vision", "chat", "preflight", "lookup",
                                          "bundled_chat", "bundled_preflight", "bundled_lookup"}
                assert all(type(value) is bool for value in entries.values())
        assert all(all(record.values()) for record in data["before"].values())
        assert len(rows) == 140 and sum(expected for _, expected, _ in rows) == 88
        assert not summarize(rows, data["after"])
        check_native(rows, data["observations"])
        controls = json.loads(gzip.decompress((HERE / "regression.json.gz").read_bytes()))
        assert [r["id"] for r in controls] == (HERE / "selection.txt").read_text().splitlines()
        assert len(controls) == 218 and sum(r["expected"] for r in controls) == 142
        assert all(r["passed"] and r["native"]["accepted"] == r["expected"] for r in controls)
        unit = (HERE / "unit.txt").read_text()
        assert "Ran 53 tests in" in unit and unit.count(" ... ok\n") == 53 and unit.endswith("\nOK\n")
