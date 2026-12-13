"""Replay captured Chat calls through the clients and the rev780 native planner."""
import argparse
from copy import deepcopy
from dataclasses import asdict
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools/examples"))
import chat_client as chat
from project_records import ProjectRecords, VALIDATORS
from tool_recovery import inspect_recovery, journal_lock, save_receipt

MODERN = EVIDENCE / "serve-chat-optional-usage-20261209/generated-wires.json.gz"
LEGACY = EVIDENCE / "serve-legacy-tools-20261108/business-01"
PRIOR_ERROR = EVIDENCE / "serve-chat-history-arguments-20261125/business.json"
IDENTITY = EVIDENCE / "serve-chat-null-contract-20261213/source.json"
CAPS = EVIDENCE / "serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json"


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def run(command, value):
    return json.loads(subprocess.check_output(command, input=(json.dumps(value) + "\n").encode()))


def error_variant(wire, legacy, raw):
    lines, fragments = [], 0
    for line in wire.splitlines(keepends=True):
        if line.startswith("data: {"):
            event = json.loads(line[6:])
            for choice in event["choices"]:
                delta = choice["delta"]
                functions = ([delta.get("function_call", {})] if legacy else
                             [call.get("function", {}) for call in delta.get("tool_calls", [])])
                for function in functions:
                    if "arguments" in function:
                        function["arguments"] = "" if fragments else raw
                        fragments += 1
                        line = "data: " + json.dumps(event) + line[len(line.rstrip("\r\n")):]
        lines.append(line)
    assert fragments
    return "".join(lines)


def play(role, wire, first, answer, recorded, raw, cases, histories):
    legacy = role == "legacy"
    messages = answer["messages"]
    before, assistant, result, after = messages
    assert first["messages"] == [before]
    restored = chat.read_sse(io.BytesIO(wire.encode()), require_usage=legacy)
    assert restored.message == assistant
    invocation, = chat.prepare_tool_calls(restored, VALIDATORS)
    if not legacy:
        actual = ProjectRecords(ROOT).execute(invocation)
        assert actual["ok"] and actual == recorded["actual"]
        assert invocation.call_id == recorded["call_id"] == result["tool_call_id"]
        content = result["content"]
        value = json.loads(content)
        assert value["citation"] == actual["source"]["citation"]
        assert value["source_sha256"] == actual["source"]["sha256"] and value["publication_revision"] == 722
        i = content.index(', "citation"')
        reply = [dict(type="text", text=part) for part in (content[:i], content[i:])]
    else:
        assert invocation.name == result["name"]
        reply = None
    output = {}
    for label, stream, payload in (
        ("original", wire, result["content"]), ("typed" if not legacy else "null", wire, reply),
        ("error", error_variant(wire, legacy, raw), "Invalid arguments. Return a corrected call.")):
        feedback = label == "error"
        item = chat.read_sse(io.BytesIO(stream.encode()), require_usage=legacy, preserve_tool_arguments=feedback)
        results = {invocation.call_id: payload}
        if feedback:
            try:
                chat.prepare_tool_calls(item, VALIDATORS)
            except chat.ProtocolError:
                pass
            else:
                raise AssertionError("malformed call was dispatchable")
            expected = deepcopy(assistant)
            function = expected["function_call"] if legacy else expected["tool_calls"][0]["function"]
            function["arguments"] = raw
            assert item.message == expected
        append = chat.append_tool_errors if feedback else chat.append_tool_results
        history = append([before], item, results)
        assert history[-1] == dict(result, content=payload)
        cases.append(dict(role=role, label=label, body=first, history=[before],
                          wire=stream, results=results, feedback=feedback))
        histories.append(history)
        output[label] = dict(answer, messages=history + [after])
    assert output["original"] == answer
    control = "" if legacy else list(reversed(reply))
    output["control"] = dict(answer, messages=[before, assistant, dict(result, content=control), after])
    output["wrong_association"] = dict(answer, messages=[
        before, assistant, dict(result, **{"name" if legacy else "tool_call_id": "unknown"}), after])
    return output


def recover(case, history):
    wire = case["wire"].encode()
    result = chat.read_sse(io.BytesIO(wire), require_usage=chat.stream_requires_usage(case["body"]))
    item, = chat.prepare_tool_calls(result, VALIDATORS)
    # The journal format requires client-issued request/cancellation identifiers.
    body = dict(case["body"], request_id=result.id, cancel_token="a" * 64, parse_response=True)
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as name:
        directory = Path(name)
        with journal_lock(directory, create=True):
            save_receipt(directory / "run-started.json", dict(journal_version=1, initial_messages=body["messages"],
                         max_requests=2, max_tool_calls=2, model=body["model"]))
            save_receipt(directory / "capabilities.json", json.loads(read(CAPS)["raw"]))
            save_receipt(directory / "round-00-request.json", body)
            save_receipt(directory / "round-00-submitted.json", {"request_id": result.id})
            (directory / "round-00-wire.bin").write_bytes(wire)
            save_receipt(directory / "round-00-response.json", asdict(result))
            save_receipt(directory / "round-00-plan.json", [asdict(item)])
            save_receipt(directory / "round-00-tool-000-started.json", asdict(item))
        before = inspect_recovery(directory)
        assert before["state"] == "TOOL_OUTCOME_UNKNOWN" and not before["automatic_retry"]
        save_receipt(directory / "round-00-tool-000-result.json",
                     dict(tool_call_id=item.call_id, content=case["results"][item.call_id]))
        after = inspect_recovery(directory)
        assert after["state"] == "READY_TO_REQUEST" and not after["automatic_retry"]
        assert after["messages"] == history and after["completed_tool_calls"] == 1
        return [before["state"], after["state"]]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--native-dir", type=Path, help="rev780 contract_probe and planner")
    cli.add_argument("--sdk-plan", type=Path, help="project SDK installation paths")
    cli.add_argument("--official", type=Path, help="frozen upstream OpenAPI document")
    cli.add_argument("--write-receipt", type=Path, help="write results for the selected replays")
    args = cli.parse_args()
    identity = read(IDENTITY)
    raw = read(PRIOR_ERROR)["device"]["original_text"]
    assert raw == '{"record":'
    cases, histories, bodies, answers = [], [], {}, {}
    for role, row in json.loads(gzip.decompress(MODERN.read_bytes())).items():
        calls = row["exchanges"]
        bodies[role] = play(role, calls["tool"]["wire_utf8"], json.loads(calls["tool"]["request_utf8"]),
                            json.loads(calls["answer"]["request_utf8"]), row["tool_read"], raw, cases, histories)
        final = chat.read_sse(io.BytesIO(calls["answer"]["wire_utf8"].encode()), require_usage=False)
        assert final.finish_reason == "stop"
        answers[role] = json.loads(final.message["content"])
        assert answers[role] == {"publication_revision": row["tool_read"]["result"]["publication_revision"]}
    bodies["legacy"] = play("legacy", (LEGACY / "tool.wire").read_bytes().decode(),
                            read(LEGACY / "tool.request.json"), read(LEGACY / "tool-final.request.json"),
                            None, raw, cases, histories)
    source = [MODERN, LEGACY / "tool.wire", LEGACY / "tool.request.json", LEGACY / "tool-final.request.json",
              PRIOR_ERROR, IDENTITY, CAPS, ROOT / "tools/examples/chat_client.py", ROOT / "tools/examples/js/chat_client.mjs",
              ROOT / "tools/examples/tool_recovery.py"]
    receipt = dict(sources={str(path.relative_to(ROOT)): digest(path.read_bytes()) for path in source},
                   python_histories=len(histories), historical_answers=answers)
    receipt["journal"] = {case["role"]: recover(case, history) for case, history in zip(cases, histories)
                          if case["label"] in ("typed", "null")}
    if args.sdk_plan:
        plan = read(args.sdk_plan)
        receipt["sdk_histories"] = {}
        for name in ("node-6.34.0", "node-7.47.0"):
            captured = run([plan["node"], HERE / "reader.mjs", plan["sdks"][name], name[5:]], cases)
            assert captured == histories
            receipt["sdk_histories"][name] = len(captured)
    if args.official:
        from jsonschema import Draft202012Validator
        assert digest(args.official.read_bytes()) == identity["official"]
        schemas = read(args.official)["components"]
        for role, variants in bodies.items():
            schema = "ChatCompletionRequest" + ("FunctionMessage" if role == "legacy" else "ToolMessage")
            validator = Draft202012Validator({"components": schemas, "$ref": "#/components/schemas/" + schema})
            for body in variants.values():
                validator.validate(body["messages"][2])
            for invalid in ([[], {}] if role == "legacy" else [None, [], [{"type": "image_url"}]]):
                assert not validator.is_valid(dict(variants["original"]["messages"][2], content=invalid))
        receipt["official_schema_sha256"] = identity["official"]
    if args.native_dir:
        probe, planner = (args.native_dir / name for name in ("contract_probe", "planner"))
        for path, key in ((probe, "protocol_probe_binary"), (planner, "planner_binary")):
            assert digest(path.read_bytes()) == identity[key]
        receipt["native"] = {}
        for role, variants in bodies.items():
            projections = {}
            for label, body in variants.items():
                admission = run([probe], dict(raw=json.dumps(body), token_vocab=300000))
                if label == "wrong_association":
                    assert not admission["accepted"]
                    projections[label] = admission["response"]["error"]["param"]
                else:
                    assert admission["accepted"]
                    prompt = run([planner], body)["prompt"]
                    if label == "error":
                        assert json.dumps(raw) in prompt and body["messages"][2]["content"] in prompt
                    projections[label] = digest(prompt.encode())
            if role == "legacy":
                assert projections["null"] == projections["control"] != projections["original"]
            else:
                assert projections["typed"] == projections["original"] != projections["control"]
            receipt["native"][role] = projections
    if args.write_receipt:
        args.write_receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    else:
        saved = read(HERE / "replay.json")
        for key, value in receipt.items():
            assert value == saved[key], key
        print("Verified Chat history replay against the saved receipts.")


if __name__ == "__main__":
    main()
