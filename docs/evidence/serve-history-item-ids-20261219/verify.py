"""Check the archived comparisons without an SDK installation or a live store."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent / "serve-response-media-sources-20261218"
TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0")
ROUTES = ("responses", "input_tokens", "response_compact",
          "conversation_create", "conversation_items_create")
GOOD = {"seed", "reference", "implicit", "paired", "same_call_id", "different_case",
        "limit", "opaque_text"}
PAIRED = {"repeated_item", "empty", "slash", "unicode", "long", "newline"}
AGENT_ERRORS = {"null": "logprobs", "byte": "logprobs[0].bytes[0]",
                "score": "logprobs[0].logprob", "bounds": "annotations[0].end_index"}


def check_probes(record, batches, agents):
    with gzip.open(ORIGIN / "differential.json.gz") as stream:
        assert record["ids_binary"] == json.load(stream)["link"]["binary"]
    with gzip.open(ORIGIN / "sources.json.gz") as stream:
        original = json.load(stream)
    paths = ["include/q4t/server/application_routes.h", "src/io/json.cpp"]
    paths += ["src/server/" + name for name in (
        "responses_state.cpp", "conversation_api.cpp", "conversation_state.cpp",
        "responses_item_shape.cpp", "object_protocol.h", "tool_result_contracts.cpp")]
    for path in paths:
        assert hashlib.sha256((HERE.parents[2] / path).read_bytes()).hexdigest() == original[path]
    assert set(record["ids"]) == set(batches)
    for name, (_, result, _) in record["ids"].items():
        assert result == ("ok" if name in GOOD else "invalid_request"), name
    assert set(record["agents"]) == set(agents)
    for name, (_, result, _) in record["agents"].items():
        expected = ("400/invalid_request/item.content[0]." + AGENT_ERRORS[name]
                    if name in AGENT_ERRORS else "ok")
        assert result == expected, name


def check_sdk(record, batches, agents):
    items = [item for batch in batches.values() for item in batch]
    items.extend(agents.values())
    assert len(items) == 53 and set(record["sdk"]) == set(TAGS)
    for tag, data in record["sdk"].items():
        assert data["version"] == tag.split("-")[1]
        expected = []
        for item in items:
            sent = deepcopy(item)
            if item is agents["score"] and tag.startswith("python-"):
                # The Python SDK preserves the value but serializes it as a float.
                sent["content"][0]["logprobs"][0]["logprob"] = 1.0
            expected.append(dict(model="qwen3.8-flash-next", input=[sent]))
        assert json.dumps(data["wire"], sort_keys=True) == json.dumps(expected, sort_keys=True), tag


def decisions(batches, agents):
    for route in ROUTES:
        field = "items" if route.startswith("conversation") else "input"
        for name in batches:
            early_reject = route in ROUTES[:2] and name in PAIRED
            old = "reject" if early_reject else "ok"
            index = 2 if name == "reference_result" else int(
                name == "repeated_item" or name.startswith("reference_") or name == "message_reference")
            new = "ok" if name in GOOD else [field, index, "id"]
            yield route, name, old, new
        if field == "input":
            for name in agents:
                old = "ok" if name in {"empty", "valid"} else "reject"
                new = "reject" if name in AGENT_ERRORS else "ok"
                yield route, "agent_" + name, old, new


def check(record):
    cases = runpy.run_path(HERE / "cases.py")
    batches, agents = dict(cases["batches"]()), dict(cases["agents"]())
    assert (len(batches), len(agents)) == (25, 8)
    check_probes(record, batches, agents)
    check_sdk(record, batches, agents)
    pairs = list(decisions(batches, agents))
    assert len(pairs) == 149
    assert sum(old == "ok" and new != "ok" for _, _, old, new in pairs) == 73
    assert sum(old != "ok" and new == "ok" for _, _, old, new in pairs) == 6
    for phase in ("before", "after"):
        expected = []
        for key, name, old, new in pairs:
            result = old if phase == "before" else new
            expected.append([key, name, result, result])
        for name in agents:
            result = "ok" if name in {"empty", "valid"} else "reject"
            expected.append(["http_output", "agent_" + name, result])
        assert record[phase] == expected, phase


if __name__ == "__main__":
    with gzip.open(HERE / "observations.json.gz") as stream:
        record = json.load(stream)
    check(record)
    if len(sys.argv) > 1:
        assert [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()] == record["after"]
    print("318 SDK serializations, 25 native batches, 8 agent inputs, "
          "149 paired decisions per document, 73 false accepts and 6 false rejects fixed, 8 outputs unchanged")
