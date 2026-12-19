"""Replay local serialization evidence. --collect runs the six isolated transports."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.cases import history_boundaries

TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0")
MATRIX = history_boundaries()
INPUTS = {name: row["body"] for name, row in MATRIX.items()}
MODEL = INPUTS["refusal"]["model"]
SEED = dict(model=MODEL, messages=INPUTS["refusal"]["messages"][:1])


def replies():
    """Synthetic response fixtures. No tool or audio back end is called."""
    rows = {}
    for name, case, finish, results in (
        ("refusal", "refusal", "stop", None),
        ("audio", "audio-only", "stop", None),
        ("tools", "reordered", "tool_calls", dict(call_2="custom", call_1="ok")),
        ("legacy", "legacy-history", "function_call", dict(read=None)),
        ("bad-args", "rejected-args", "tool_calls", dict(call_1="rejected")),
    ):
        msg = dict(INPUTS[case]["messages"][1], content=None)
        if name == "audio":
            msg["audio"] = dict(msg["audio"], expires_at=2000000000, data="YQ==", transcript="answer")
        if name == "refusal":
            msg.update(tool_calls=None, reasoning_content=None, reasoning="why")
        choice = dict(index=0, finish_reason=finish, message=msg)
        response = dict(id="chatcmpl-fixture", object="chat.completion", model=MODEL,
                        created=1000, choices=[choice],
                        usage=dict(prompt_tokens=1, completion_tokens=2, total_tokens=3))
        rows[name] = dict(reply=response, results=results)
    return rows


def expected():
    # Independent request projections, including call order and null legacy result.
    for name, case in (("refusal", "refusal"), ("audio", "audio-only"),
                       ("tools", "reordered"), ("legacy", "legacy-history"),
                       ("bad-args", "rejected-args")):
        msg, *outputs = INPUTS[case]["messages"][1:-1]
        assistant = dict(msg, content=None)
        if name == "tools":
            outputs.reverse()
        if name == "legacy":
            del assistant["tool_calls"]
        if name == "refusal":
            assistant["reasoning"] = "why"
        yield name, dict(model=MODEL, messages=[*SEED["messages"], assistant, *outputs])


def collect(paths, probe):
    from tools.serve_protocol.check_contract import load_validators
    schema = load_validators()
    spec = json.dumps(dict(inputs=INPUTS, seed=SEED, replies=replies()))
    sdk = {}
    for tag in TAGS:
        command = ([paths[tag], "-IB", HERE / "python_sdk.py"] if tag.startswith("python")
                   else ["node", HERE / "node_sdk.mjs", paths[tag], tag[5:]])
        result = subprocess.run(command, input=spec, text=True, capture_output=True, timeout=45)
        if result.returncode:
            raise RuntimeError(f"{tag}: {result.stderr}")
        row = json.loads(result.stdout)
        assert row["tag"] == tag
        sdk[tag] = row["wire"]
    routes = {}
    for route in ("chat", "preflight"):
        bodies = {**INPUTS, **{"output-" + k: b for k, b in expected()}}
        requests = [b if route == "chat" else dict(request=b) for b in bodies.values()]
        data = "".join(json.dumps(dict(kind=route, raw=json.dumps(b), report_plan=True)) + "\n"
                       for b in requests)
        result = subprocess.run([probe], input=data, check=True, text=True, capture_output=True, timeout=15)
        assert not result.stderr
        routes[route] = {k: dict(schema=schema[route].is_valid(b), native=json.loads(line))
                         for k, b, line in zip(bodies, requests, result.stdout.splitlines(), strict=True)}
    return dict(sdk=sdk, routes=routes, probe=hashlib.sha256(probe.read_bytes()).hexdigest())


def verify(record):
    # JSON true and 1 compare equal in Python. Preserve their wire types.
    def same(a, b):
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

    assert set(record["sdk"]) == set(TAGS)
    projected = dict(expected())
    for tag, wire in record["sdk"].items():
        assert len(wire) == len(INPUTS) + 2 * len(projected)
        for name, body in zip(INPUTS, wire[:len(INPUTS)], strict=True):
            assert same(body, INPUTS[name]), (tag, name, body)
        for i, (name, body) in enumerate(projected.items()):
            offset = len(INPUTS) + i * 2
            assert same(wire[offset:offset+2], [SEED, body]), (tag, name, wire[offset+1])
    assert set(record["routes"]) == {"chat", "preflight"}
    for route, rows in record["routes"].items():
        assert set(rows) == set(INPUTS) | {"output-" + k for k in projected}
        for key, row in rows.items():
            case = MATRIX.get(key, dict(accepted=True, lookup=key == "output-audio",
                                        plan=dict(legacy_output=False, parallel_tool_calls=True)))
            obs = row["native"]
            assert row["schema"] is case["accepted"] and ("plan" in obs) == case["accepted"], (route, key)
            if case["accepted"]:
                assert same(obs["plan"], case["plan"]), (route, key)
            assert obs["accepted"] is (case["accepted"] and not case["lookup"]), (route, key)
            if case["lookup"]:
                assert obs["response"]["error"]["message"] == "Audio history must be resolved before rendering"
    print(f"Chat history: {len(INPUTS)} inputs, {len(projected)} projections, "
          f"{len(TAGS)} SDKs, two native/schema routes. No network or private lookup.")


def regression(record):
    trace = json.loads(gzip.decompress((HERE / "regression.json.gz").read_bytes()))
    before, after = trace["before"], trace["after"]
    assert trace["candidate"]["binary_sha256"] == record["probe"]
    assert before["result"]["probe_sha256"] == after["result"]["probe_sha256"]
    assert len(set(trace["selection"])) == 62
    assert [r["id"] for r in before["comparisons"]] == trace["selection"]
    failed = [r for r in before["comparisons"] if not r["passed"]]
    assert failed == before["result"]["failures"] and len(failed) == 1
    name = "message-content-assistant-null"
    assert failed[0]["id"] == name and failed[0]["expected"] is False
    assert failed[0]["shape_accepted"] and failed[0]["native"]["accepted"]
    assert after["result"]["prior_result"]["unchanged_native_passes_reused"] == 61
    assert len(after["comparisons"]) == 1 and after["result"]["passed"]
    observed = after["comparisons"][0]
    assert observed["id"] == name and observed["expected"] and observed["passed"]
    original = next(c for c in before["cases"] if c["id"] == name)
    assert original["fixture"] == after["cases"][0]["fixture"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect", type=Path, help="local SDK paths JSON")
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.collect:
        record = collect(json.loads(args.collect.read_bytes()), args.probe)
        args.output.write_bytes(gzip.compress(json.dumps(record, ensure_ascii=False).encode(), mtime=0))
    else:
        record = json.loads(gzip.decompress((HERE / "observation.json.gz").read_bytes()))
        regression(record)
    verify(record)
