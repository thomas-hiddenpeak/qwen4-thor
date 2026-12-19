"""Compare the old and new standalone clients against the same local SDK fixtures."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0")
BASE = dict(model="qwen3.8-flash-next", stream=True, stream_options=dict(include_usage=True),
            messages=[dict(role="user", content="lookup")])
FORMAT = dict(type="json_schema", json_schema=dict(name="record", strict=True, schema=dict(
    type="object", properties=dict(id=dict(type="integer")), required=["id"],
    additionalProperties=False)))


def fixtures():
    cases = {}

    def add(label, body, parts, reason, done=True):
        meta = dict(id="chatcmpl-test", model=BASE["model"], created=10, object="chat.completion.chunk")
        events = [dict(meta, choices=[dict(index=0, delta=delta, finish_reason=finish)])
                  for delta, finish in [(dict(role="assistant"), None),
                                        *((p, None) for p in parts), ({}, reason)]]
        events.append(dict(meta, choices=[], usage=dict(prompt_tokens=2, completion_tokens=1, total_tokens=3)))
        wire = "".join("data: " + json.dumps(e) + "\n\n" for e in events)
        cases[label] = dict(events=events, body=body, wire=wire + ("data: [DONE]\n\n" if done else ""))

    for kind in ("function", "legacy", "custom"):
        legacy = kind == "legacy"
        field = "input" if kind == "custom" else "arguments"
        defs = [dict(name="read"), dict(name="read_more")]
        controls = (dict(functions=defs) if legacy else
                    dict(tools=[dict(type=kind, **{kind: fn}) for fn in defs]))
        for variant, name, first, suffix, second in (
            ("redirect", "read", "{", "_more", "}"),
            ("empty", "read", "", "_more", "{}"),
            ("fragment", "rea", "{", "d_more", "}"),
            ("stable", "read_more", "{", "", "}"),
        ):
            a, b = {field: first, "name": name}, {field: second, "name": suffix}
            parts = ([dict(function_call=a), dict(function_call=b)] if legacy else
                     [dict(tool_calls=[dict(index=0, id="c", type=kind, **{kind: a})]),
                      dict(tool_calls=[dict(index=0, **{kind: b})])])
            add(kind + "-" + variant, dict(BASE, **controls), parts,
                "function_call" if legacy else "tool_calls")
        if kind == "function":
            add("no-done", dict(BASE, **controls), parts, "tool_calls", done=False)
            add("length", dict(BASE, **controls), parts, "length")
            add("tool-before-typed", dict(BASE, **controls, response_format=FORMAT), parts, "tool_calls")
            error = dict(error=dict(type="server_error", message="fixture interrupted", code="interrupted"))
            events = cases["no-done"]["events"][:-2] + [error]
            cases["stream-error"] = dict(body=dict(BASE, **controls), events=events,
                wire="".join("data: " + json.dumps(e) + "\n\n" for e in events))
    for label, value in (("valid", "1"), ("wrong-type", "true")):
        add(label, dict(BASE, response_format=FORMAT),
            [dict(content='{"id":'), dict(content=value + "}")], "stop")
    return cases


def collect(sdk, directory):
    cases = json.dumps(fixtures())
    result = {}
    manifest = json.loads((HERE/"readback.json").read_bytes())
    for version in ("old", "new"):
        root = directory/version
        proof = manifest if version == "new" else json.loads(
            (HERE.parent/"serve-sdk-beta-recovery-20261219/readback.json").read_bytes())
        assert all(sha256((root/p).read_bytes()).hexdigest() == digest
                   for p, digest in proof["files"].items())
        result[version] = {}
        for tag in TAGS:
            command = ([sdk[tag], "-IB", HERE/"python_stream.py", root] if tag.startswith("python")
                       else ["node", HERE/"node_stream.mjs", root, sdk[tag], tag[5:]])
            run = subprocess.run(command, input=cases, text=True, capture_output=True, timeout=45)
            if run.returncode:
                raise RuntimeError(f"{tag} {version}: {run.stderr}")
            row = json.loads(run.stdout)
            assert row["tag"] == tag
            result[version][tag] = row["rows"]
    return result


def verify(result):
    old = json.loads((HERE.parent/"serve-sdk-beta-recovery-20261219/readback.json").read_bytes())
    new = json.loads((HERE/"readback.json").read_bytes())
    assert new["previous_archive_sha256"] == old["final_archive_sha256"]
    assert new["files"].keys() == old["files"].keys()
    assert {p for p in old["files"] if old["files"][p] != new["files"][p]} == set(new["changed"]) == {
        "tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs"}
    assert all(sha256((ROOT/p).read_bytes()).hexdigest() == digest for p, digest in new["files"].items())
    assert set(result) == {"old", "new"}
    for version, clients in result.items():
        assert set(clients) == set(TAGS)
        for tag, rows in clients.items():
            assert rows.keys() == fixtures().keys()
            for case, row in rows.items():
                expected = ["read_more"]
                if case.endswith("-redirect") and version == "new":
                    expected = "declared tool name changed after input began"
                elif case == "valid":
                    expected = '{"id":1}'
                elif case == "wrong-type":
                    expected = "structured Chat fields do not match the request"
                elif case == "length":
                    expected = "not a completed tool turn"
                elif case == "stream-error":
                    expected = "interrupted"
                elif case == "no-done":
                    expected = ("missing DONE or incomplete SSE event at EOF" if tag.startswith("python")
                                else "incomplete SSE terminal")
                assert row == dict(attempts=1, validations=int(isinstance(expected, list)),
                                   outcome=expected), (version, tag, case, row)
    print(f"{len(TAGS)} SDKs, {len(fixtures())} paired streams each, 18 redirects blocked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", type=Path, help="explicit SDK paths JSON")
    parser.add_argument("--directory", type=Path, help="old and new extracted handoff directories")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.sdk:
        record = collect(json.loads(args.sdk.read_bytes()), args.directory.resolve())
        args.output.write_text(json.dumps(record, indent=2) + "\n")
    else:
        record = json.loads(gzip.decompress((HERE/"observation.json.gz").read_bytes()))
    verify(record)
