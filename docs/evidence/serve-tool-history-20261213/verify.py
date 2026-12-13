"""Verify original history pages and replay them with the pinned official SDKs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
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
SOURCES = {
    "serve-async-business-20261113": ("custom-inputs",),
    "serve-tool-discovery-business-20261113": ("client-inputs", "conversation-items"),
}
PYTHON = ("2.8.1", "2.33.0", "3.42.1", "3.55.1")
NODE = ("6.34.0", "7.47.0")
PINS = HERE.parent / "serve-node-compaction-type-20261212/node.json"


def records():
    rows = []
    for archive, names in SOURCES.items():
        with tarfile.open(HERE.parent / archive / "business.tar.gz") as tar:
            for name in names:
                base = "business-02/" + name
                req = json.load(tar.extractfile(base + ".request.json"))
                wire = tar.extractfile(base + ".wire").read().decode()
                resource = json.loads(wire)
                data = resource["data"]
                assert len({i["id"] for i in data}) == len(data) == 6 and resource["has_more"] is False
                assert (resource["first_id"], resource["last_id"]) == (data[0]["id"], data[-1]["id"])
                conversation = name == "conversation-items"
                assert req["action"] == ("conversation_items" if conversation else "input_items")
                if name == "custom-inputs":
                    call, = [i for i in data if i["type"] == "custom_tool_call"]
                    assert call["async"] is True and call["call_id"] == data[0]["call_id"]
                else:
                    search, loaded = data[1:3]
                    assert (search["type"], loaded["type"]) == ("tool_search_call", "tool_search_output")
                    expected = "server" if conversation else "client"
                    assert search["execution"] == loaded["execution"] == expected and loaded["tools"]
                    assert search["call_id"] == loaded["call_id"] and bool(search["call_id"]) != conversation
                target = ("/v1/conversations/{}/items" if conversation else "/v1/responses/{}/input_items").format(req["id"])
                split = []
                for start in range(0, len(data), 2):
                    items = data[start:start + 2]
                    split.append(json.dumps(dict(resource, data=items, first_id=items[0]["id"], last_id=items[-1]["id"],
                                                 has_more=start + 2 < len(data))))
                rows.append(dict(name=name, id=req["id"], path=target, query=req["query"] or {}, conversation=conversation,
                                 wire=wire, split=split))
    return rows


def run(cmd, **kwargs):
    return subprocess.check_output(cmd, cwd=ROOT, text=True, timeout=90, **kwargs)


def python_row(exe, payload):
    stats = json.loads(run([exe, "-IBWignore", HERE / "history_sdk.py"], input=payload))
    unit = ('import sys,unittest; sys.path.insert(0,"."); unittest.main(module=None,argv='
            '["test","tools.serve_responses.test_program_client","tools.serve_responses.test_compact_client"])')
    tests = run([exe, "-IBWignore", "-c", unit], stderr=subprocess.STDOUT)
    assert tests.strip().endswith("OK") and "skipped" not in tests
    stats["units"] = int(re.search(r"Ran (\d+) tests", tests)[1])
    return stats


def node_row(node, compiler, pkg, version, payload):
    assert json.loads((pkg / "package.json").read_bytes())["version"] == version
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        stage = Path(tmp)
        (stage / "node_modules").mkdir()
        (stage / "node_modules/openai").symlink_to(pkg.resolve(), target_is_directory=True)
        shutil.copyfile(ROOT / "tools/serve_responses/stream_client.d.mts", stage / "stream_client.d.mts")
        shutil.copyfile(HERE / "consumer.mts", stage / "consumer.mts")
        sources = [stage / "consumer.mts"]
        if version == NODE[-1]:
            native = stage / "native.mts"
            native.write_text("import type {ResponseItem} from 'openai/resources/responses/responses.mjs';\n"
                              "import type {ConversationItem} from 'openai/resources/conversations/items.mjs';\n"
                              "import type {Input,Conversation} from './consumer.mjs';\n"
                              "declare const i:Input,r:ResponseItem,c:Conversation,v:ConversationItem;\n"
                              "const a:ResponseItem=i,b:Input=r,x:ConversationItem=c,y:Conversation=v;\n")
            sources.append(native)
        run([node, compiler, "--strict", "--skipLibCheck", "--target", "es2022", "--module", "nodenext",
             "--moduleResolution", "nodenext", "--outDir", stage / "dist", *sources])
        stats = json.loads(run([node, HERE / "history_node.mjs", pkg, stage / "dist/consumer.mjs"], input=payload))
    return dict(**stats, sdk_types_sha256=hashlib.sha256((pkg / "resources/responses/responses.d.mts").read_bytes()).hexdigest())


def capture(plan, compiler, rows):
    payload = json.dumps(rows)
    pins = json.loads(PINS.read_bytes())
    assert hashlib.sha256((compiler.resolve().parents[1] / "lib/_tsc.js").read_bytes()).hexdigest() == pins["compiler_sha256"]
    assert run([plan["node"], compiler, "--version"]).strip() == pins["compiler"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        python = {v: pool.submit(python_row, plan["sdks"]["python-" + v], payload) for v in PYTHON}
        node = {v: pool.submit(node_row, plan["node"], compiler, Path(plan["sdks"]["node-" + v]), v, payload) for v in NODE}
        return dict(python={v: job.result() for v, job in python.items()}, node={v: job.result() for v, job in node.items()},
                    originals={r["name"]: hashlib.sha256(r["wire"].encode()).hexdigest() for r in rows})


def verify(matrix, rows):
    assert matrix["originals"] == {r["name"]: hashlib.sha256(r["wire"].encode()).hexdigest() for r in rows}
    assert set(matrix["python"]) == set(PYTHON) and set(matrix["node"]) == set(NODE)
    for version, row in matrix["python"].items():
        assert row["version"] == version and row["units"] == 20
        assert row["counts"] == dict(sync=3, asynchronous=3, sync_cursor=9, async_cursor=9)
        expected = {r["name"]: "rejected" if version == PYTHON[0] else "read" for r in rows}
        if version == PYTHON[1]:
            expected["custom-inputs"] = "async_attribute_missing"
        assert row["native"] == expected
    pins = json.loads(PINS.read_bytes())
    for version, row in matrix["node"].items():
        assert row == dict(original=3, cursor=9, sdk_types_sha256=pins["sdks"]["node-" + version]["sdk_types_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-plan", type=Path)
    parser.add_argument("--compiler", type=Path, default=ROOT / "build/stored-tool-wire/compiler/node_modules/typescript/bin/tsc")
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    rows = records()
    if args.sdk_plan:
        (ROOT / "build").mkdir(exist_ok=True)
        matrix = capture(json.loads(args.sdk_plan.read_bytes()), args.compiler, rows)
    else:
        if args.write:
            parser.error("--write needs --sdk-plan")
        matrix = json.loads((HERE / "matrix.json").read_bytes())
    verify(matrix, rows)
    if args.write:
        args.write.write_text(json.dumps(matrix, indent=2) + "\n")
    print("3 original history pages, 30 original SDK reads, 90 derived cursor requests, 80 focused Python unit runs.")
