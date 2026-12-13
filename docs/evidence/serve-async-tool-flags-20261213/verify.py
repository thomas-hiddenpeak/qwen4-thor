"""Check the retained matrix, or repeat it with the six installed SDK releases."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RECORDS = {
    "serve-async-business-20261113": ("function-call", "custom-call", "custom-independent", "custom-result"),
    "serve-tool-discovery-business-20261113": (
        "server-function", "server-function-answer", "server-custom", "server-custom-answer",
        "client-search", "client-search-get", "client-loaded", "client-function-answer", "client-function-get"),
}
PYTHON = ("2.8.1", "2.33.0", "3.42.1", "3.55.1")
NODE = ("6.34.0", "7.47.0")
FILES = tuple(Path("tools/serve_responses") / n for n in ("program_client.py", "stream_client.d.mts"))
REGISTRY = HERE.parent / "serve-tools-stream-release-20261213/registration/packages.json"
PINS = HERE.parent / "serve-node-compaction-type-20261212/node.json"


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def records():
    rows = {}
    for archive, names in RECORDS.items():
        with tarfile.open(HERE.parent / archive / "business.tar.gz") as src:
            for name in names:
                prefix = "business-02/" + name
                req = json.load(src.extractfile(prefix + ".request.json"))
                wire = src.extractfile(prefix + ".wire").read().decode()
                assert req["query"] is None and req["action"] in ("retrieve", "create")
                events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: {")]
                if events:
                    assert [v["sequence_number"] for v in events] == list(range(len(events)))
                    assert events[-1]["type"] == "response.completed"
                response = events[-1]["response"] if events else json.loads(wire)
                assert response["status"] == "completed" and bool(events) == (req["request"] or {}).get("stream", False)
                rows[name] = dict(name=name, action=req["action"], id=req["id"], body=req["request"],
                                  wire=wire, events=events, original=response)
    return rows


def check_business(rows):
    def response(name):
        return rows[name]["original"]

    for name, kind in (("function-call", "function"), ("custom-call", "custom")):
        resource = response(name)
        call, message = resource["output"]
        assert call["type"] == ("function_call" if kind == "function" else "custom_tool_call")
        assert call["async"] is True and call["namespace"] == "project" and message["type"] == "message"
        assert all(child["async"] is True for ns in resource["tools"] for child in ns["tools"])
    assert response("custom-independent")["output"][0]["content"][0]["text"] == "42"
    assert len({rows[n]["body"]["conversation"] for n in ("custom-call", "custom-independent", "custom-result")}) == 1
    for kind in ("function", "custom"):
        resource = response("server-" + kind)
        search, loaded, call = resource["output"]
        assert [search["type"], loaded["type"]] == ["tool_search_call", "tool_search_output"]
        assert search["execution"] == loaded["execution"] == "server" and search["call_id"] is loaded["call_id"] is None
        assert search["arguments"] == {"paths": ["project"]}
        ns, = loaded["tools"]
        child, = ns["tools"]
        assert ns == resource["tools"][1] and child["type"] == kind and child["defer_loading"] is True
        assert (call["name"], call["namespace"]) == (child["name"], ns["name"])
    search, = response("client-search")["output"]
    found = rows["client-loaded"]["body"]
    assert search["execution"] == "client" and search["arguments"] == {"query": "project"}
    assert found["previous_response_id"] == response("client-search")["id"] and search["call_id"]
    assert found["input"][0]["type"] == "tool_search_output" and found["input"][0]["call_id"] == search["call_id"]
    for sent, answer in (("custom-call", "custom-result"), ("server-function", "server-function-answer"),
                         ("server-custom", "server-custom-answer"), ("client-loaded", "client-function-answer")):
        call, = [x for x in response(sent)["output"] if x["type"] in ("function_call", "custom_tool_call")]
        reply = rows[answer]["body"]
        assert reply["input"][0]["call_id"] == call["call_id"] and reply["input"][0]["type"] == call["type"] + "_output"
        if "previous_response_id" in reply:
            assert reply["previous_response_id"] == response(sent)["id"]
        doc = json.loads(response(answer)["output"][0]["content"][0]["text"])
        assert "Qwen3.8-Flash-Next" in doc["title"] and doc["citation"] == "[docs/MODEL.md:L1-L3]"
    for sent, stored in (("client-search", "client-search-get"), ("client-function-answer", "client-function-get")):
        expected = deepcopy(response(sent))
        if sent == "client-function-answer":
            # The original GET omitted the unrequested empty token logprobs.
            assert expected["output"][0]["content"][0].pop("logprobs") == []
        assert rows[stored]["id"] == expected["id"] and response(stored) == expected
    return {name: dict(id=r["original"]["id"], action=r["action"], events=len(r["events"]),
                       wire_sha256=sha(r["wire"].encode())) for name, r in rows.items()}


def run(command, **kwargs):
    return subprocess.check_output(command, cwd=ROOT, text=True, timeout=90, **kwargs)


def python_row(exe, payload, old):
    unit = ('import sys,unittest; sys.path.insert(0,"."); unittest.main(module=None,argv='
            '["test","tools.serve_responses.test_compact_client","tools.serve_responses.test_program_client"])')
    stdout = run([exe, "-IBWignore", "-c", unit], stderr=subprocess.STDOUT)
    assert stdout.strip().endswith("OK") and "skipped" not in stdout
    result = json.loads(run([exe, "-IBWignore", HERE / "python_reader.py", old], input=payload))
    result["units"] = int(re.search(r"Ran (\d+) tests", stdout)[1])
    return result


def node_row(version, pkg, plan, compiler, payload, old):
    assert read(pkg / "package.json")["version"] == version
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        stage = Path(tmp)
        (stage / "node_modules").mkdir()
        (stage / "node_modules/openai").symlink_to(pkg.resolve(), target_is_directory=True)
        for name in ("consumer.mts", "controls.mts"):
            shutil.copyfile(HERE / name, stage / name)
        flags = [plan["node"], compiler, "--strict", "--pretty", "false", "--skipLibCheck", "--target", "es2022",
                 "--module", "nodenext", "--moduleResolution", "nodenext", "--outDir", stage / "dist"]
        consumer = stage / "consumer.mts"
        decl = stage / "stream_client.d.mts"
        shutil.copyfile(old, decl)
        before = subprocess.run([*flags, "--noEmit", consumer], capture_output=True, text=True, timeout=60)
        assert before.returncode in (0, 2) and not before.stderr
        diagnostics = re.findall(r"error (TS\d+): Property '([^']+)'", before.stdout)
        assert len(diagnostics) == before.stdout.count("error TS")
        shutil.copyfile(ROOT / FILES[1], decl)
        sources = [consumer, stage / "controls.mts"]
        if version == NODE[-1]:
            native = stage / "native.mts"
            native.write_text("import type {Response,ResponseStreamEvent} from 'openai/resources/responses/responses.mjs';\n"
                              "import type {Resource,Event} from './consumer.mjs';\n"
                              "declare const r:Resource,e:Event,n:Response,s:ResponseStreamEvent;\n"
                              "const a:Response=r,b:Resource=n,c:ResponseStreamEvent=e,d:Event=s;\n")
            sources.append(native)
        run([*flags, *sources], stderr=subprocess.STDOUT)
        result = json.loads(run([plan["node"], HERE / "node_reader.mjs", pkg, stage / "dist/consumer.mjs"], input=payload))
    return dict(**result, registered_errors=sorted({field for _, field in diagnostics}),
                types_sha256=sha((pkg / "resources/responses/responses.d.mts").read_bytes()))


def capture(plan, compiler, shipped, rows):
    compiler = compiler.resolve()
    registered = {str(f): sha((shipped / f).read_bytes()) for f in FILES}
    for role in read(REGISTRY).values():
        assert all(role["client_files"][name] == digest for name, digest in registered.items())
    payload = json.dumps(list(rows.values()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        python = {v: pool.submit(python_row, plan["sdks"]["python-" + v], payload, shipped / FILES[0]) for v in PYTHON}
        node = {v: pool.submit(node_row, v, Path(plan["sdks"]["node-" + v]), plan, compiler, payload, shipped / FILES[1])
                for v in NODE}
        return dict(python={v: job.result() for v, job in python.items()}, node={v: job.result() for v, job in node.items()},
                    originals=check_business(rows), registered=registered, compiler=run([plan["node"], compiler, "--version"]).strip(),
                    compiler_sha256=sha((compiler.parents[1] / "lib/_tsc.js").read_bytes()))


def verify(matrix, rows):
    originals = check_business(rows)
    assert matrix["originals"] == originals
    count, frames = len(originals), sum(o["events"] for o in originals.values())
    assert (count, frames) == (13, 194)
    assert set(matrix["python"]) == set(PYTHON) and set(matrix["node"]) == set(NODE)
    pins = read(PINS)
    assert all(matrix[k] == pins[k] for k in ("compiler", "compiler_sha256"))
    registry = read(REGISTRY)
    for f in FILES:
        assert all(matrix["registered"][str(f)] == r["client_files"][str(f)] for r in registry.values())
        assert matrix["registered"][str(f)] != sha((ROOT / f).read_bytes())
    for version, row in matrix["python"].items():
        assert row["version"] == version and row["sync"] == row["asynchronous"] == count and row["units"] == 18
        assert row["events_per_transport"] == frames
        before = row["registered"]
        assert before["invalid_discovered_async"] == {
            "2.8.1": "union_tag_invalid", "2.33.0": "accepted",
            "3.42.1": "bool_type", "3.55.1": "bool_type"}[version]
        for name in ("function-call", "custom-call"):
            assert before[name] == {"wire": True, "attribute": "missing" if version in PYTHON[:2] else True}
        for name in ("server-function", "server-custom", "client-search"):
            if version == PYTHON[0]:
                locs = [["output", 0], ["tools", 0]]
                if name.startswith("server"):
                    locs.insert(1, ["output", 1])
                assert before[name] == [[loc, "union_tag_invalid"] for loc in locs]
            else:
                assert before[name] == "read"
    for version, row in matrix["node"].items():
        assert (row["requests"], row["events"]) == (count, frames)
        assert row["types_sha256"] == pins["sdks"]["node-" + version]["sdk_types_sha256"]
        assert set(row["registered_errors"]) == ({"async", "allowed_callers", "output_schema"} if version == NODE[0] else set())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sdk-plan", type=Path)
    p.add_argument("--registered-clients", type=Path, help="rev778 engine/clients")
    p.add_argument("--compiler", type=Path, default=ROOT / "build/stored-tool-wire/compiler/node_modules/typescript/bin/tsc")
    p.add_argument("--write", type=Path)
    args = p.parse_args()
    rows = records()
    if args.sdk_plan:
        (ROOT / "build").mkdir(exist_ok=True)
        shipped = args.registered_clients or Path(read(REGISTRY)["primary"]["package"]) / "engine/clients"
        matrix = capture(read(args.sdk_plan), args.compiler, shipped, rows)
    else:
        if args.write:
            p.error("--write requires --sdk-plan")
        matrix = read(HERE / "matrix.json")
    verify(matrix, rows)
    if args.write:
        args.write.write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n")
    print("13 original HTTP captures, 130 SDK exchanges, 194 SSE frames per transport, 72 focused Python unit runs.")
