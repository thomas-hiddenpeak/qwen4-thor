"""Capture append pages with the in-process storage probe bound to #896."""
from pathlib import Path
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
with gzip.open(HERE.parent / "serve-projected-results-20261219/observations.json.gz") as stream:
    prior = json.load(stream)
page = prior["native"]["pages"]["input"]["value"]
binary = Path(sys.argv[1]).resolve()
assert hashlib.sha256(binary.read_bytes()).hexdigest() == prior["link"]["binary"]
with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
    with subprocess.Popen([binary, Path(temp)/"data"], stdin=-1, stdout=-1, text=True) as proc:
        def post(path, items, status=200):
            print(json.dumps(dict(op="POST", path=path, body=dict(items=items))), file=proc.stdin, flush=True)
            reply = json.loads(proc.stdout.readline())
            assert reply["status"] == status, reply
            return reply["value"]

        root = "/v1/conversations"
        items = page["data"]
        post(root, items)
        samples = {}
        for kind in ("explicit", "omitted", "null", "reference", "implicit", "reversed"):
            source = [dict(row) for row in items]
            for i in (2, 3):
                if kind in ("omitted", "reversed"):
                    del source[i]["call_id"]
                elif kind == "null":
                    source[i]["call_id"] = None
                elif kind in ("reference", "implicit"):
                    source[i] = dict(id=source[i]["id"])
                    if kind == "reference":
                        source[i]["type"] = "item_reference"
            if kind == "reversed":
                source[2:] = reversed(source[2:])
            conv = post(root, [])["id"]
            reply = post(root + "/" + conv + "/items", source)
            samples[kind] = dict(body=dict(items=source), reply=reply)
        historical = "lookup" + "a" * 251
        tools = [
            dict(type="mcp_approval_request", id="ask_a", server_label="project", name="read", arguments="{}"),
            dict(type="mcp_approval_response", id="denied", approval_request_id="ask_a", approve=False, reason="paused"),
            dict(type="mcp_approval_request", id="ask_b", server_label="project", name="read", arguments='{"limit":1}'),
            dict(type="mcp_approval_response", id="approved", approval_request_id="ask_b", approve=True, reason=None),
            dict(type="custom_tool_call", id="query", name="read", input="version", call_id=historical),
            dict(type="custom_tool_call_output", id="entry", call_id=historical, output="794"),
            dict(type="function_call", id="command", name="read", arguments="{}", call_id="test", **{"async": False}),
            dict(type="function_call_output", id="result", call_id="test", output=[dict(type="input_text", text="好")]),
        ]
        for kind in ("tools", "refs", "ids", "mixed"):
            source = []
            for i, item in enumerate(tools):
                if kind == "tools" or kind == "mixed" and i % 2 == 0:
                    source.append(item)
                elif kind == "refs":
                    source.append(dict(type="item_reference", id=item["id"]))
                else:
                    source.append(dict(id=item["id"]))
            conv = post(root, [])["id"]
            reply = post(root + "/" + conv + "/items", source)
            samples[kind] = dict(body=dict(items=source), reply=reply)
        # Keep the first failed submission. Conversation custom calls omit status.
        attempt = list(tools)
        for i in (4, 5):
            attempt[i] = dict(tools[i], status="completed")
        conv = post(root, [])["id"]
        samples["tools"]["invalid"] = post(root + "/" + conv + "/items", attempt, 400)
        proc.stdin.close()
        assert proc.wait(timeout=8) == 0
        print(json.dumps(samples))
