"""Exercise native TLS Responses and Conversations without logging credentials."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl

from tools.examples.project_records import ProjectRecords


def terminal(wire):
    if wire.startswith(b"{"):
        return json.loads(wire)
    frames = [json.loads(line[6:]) for line in wire.decode().splitlines()
              if line.startswith("data: {")]
    completed, = [f for f in frames if f["type"] == "response.completed"]
    assert frames[-1] == completed
    return completed["response"]


def run(port, ca, keys, model, issued, output):
    context = ssl.create_default_context(cafile=ca)
    receipts = {}
    root = Path.cwd()
    reference = issued.parent.parent / "serve-tool-identity-business-20261112/business-03"

    def request(name):
        data = gzip.decompress((reference / (name + ".request.json.gz")).read_bytes())
        value = json.loads(data)["request"]
        assert model == value["model"]
        return value

    def exchange(label, path, data=None, tenant="alpha"):
        assert len(receipts) < 20 and label not in receipts
        method = "GET" if data is None else "POST"
        headers = {"Authorization": "Bearer " + keys[tenant]}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
            (output / (label + ".request.gz")).write_bytes(gzip.compress(body, mtime=0))
        with closing(HTTPSConnection("127.0.0.1", port, context=context, timeout=115)) as conn:
            conn.request(method, "/v1" + path, body, headers)
            response = conn.getresponse()
            raw = response.read(4 << 20)
            assert not response.read(1)
            (output / (label + ".wire.gz")).write_bytes(gzip.compress(raw, mtime=0))
            receipts[label] = dict(status=response.status, method=method, path=path,
                                   tenant=tenant, media=response.getheader("Content-Type"),
                                   wire_sha256=hashlib.sha256(raw).hexdigest())
            print(label, response.status, raw[:200] if response.status >= 400 else "", flush=True)
            (output / "receipts.json").write_text(json.dumps(receipts, indent=2))
            return terminal(raw)

    first = request("namespace-function")
    first.pop("stream_options")
    first.update(store=True, stream=False)
    first["tools"][0]["tools"][0]["output_schema"] = {
        "type": "object", "required": ["ok", "source"],
        "properties": {"ok": {"type": "boolean"}, "source": {"type": "object"}}}
    response = exchange("call", "/responses", first)
    call, = [i for i in response["output"] if i["type"] == "function_call"]
    args = json.loads(call["arguments"])
    assert call["name"] == "read_project_record" and call["namespace"] == "project"
    assert args == dict(path="docs/MODEL.md", start_line=1, line_count=3)
    doc = ProjectRecords(root).read(args)
    result = dict(type="function_call_output", output=json.dumps(doc, ensure_ascii=False))
    follow = request("function-follow")
    follow.update(previous_response_id=response["id"], store=True)
    options = dict(explicit=dict(result, call_id=call["call_id"]), omitted=result,
                   nullable=dict(result, call_id=None, name=None, namespace=None))
    counts = {k: v for k, v in follow.items() if k not in ("store", "temperature", "max_output_tokens")}
    for key, value in options.items():
        exchange("count_" + key, "/responses/input_tokens", dict(counts, input=[value]))
    exchange("wrong_id", "/responses/input_tokens", dict(counts, input=[dict(result, call_id="unknown")]))
    exchange("wrong_name", "/responses/input_tokens", dict(counts, input=[dict(result, name="other")]))
    exchange("invalid_output", "/responses/input_tokens", dict(counts, input=[dict(result, output="{}")]))
    exchange("other_client", "/responses/input_tokens", dict(counts, input=[result]), "beta")
    for key in ("omitted", "nullable"):
        current = exchange(key, "/responses", dict(follow, input=[options[key]], stream=key == "nullable"))
        if current.get("id"):
            exchange(key + "_items", "/responses/" + current["id"] + "/input_items")
            if key == "omitted":
                exchange("duplicate", "/responses/input_tokens",
                         dict(counts, previous_response_id=current["id"], input=[result]))
                exchange("foreign_items", "/responses/" + current["id"] + "/input_items", tenant="beta")
    calls = [dict(type="function_call", call_id="read_" + ns, namespace=ns, name="read", arguments="{}")
             for ns in ("project", "release")]
    conversation = exchange("conversation", "/conversations", dict(items=calls))
    path = "/conversations/" + conversation["id"] + "/items"
    exchange("ambiguous", path, dict(items=[dict(result, name="read")]))
    exchange("unique", path, dict(items=[dict(result, name="read", namespace="release"),
                                         dict(result, call_id=None, name=None, namespace=None)]))
    exchange("history", path + "?order=asc")
    exchange("foreign_conversation", path, tenant="beta")
    assert len(receipts) == 19
    for key, row in receipts.items():
        expected = (404 if key in ("other_client", "foreign_items", "foreign_conversation")
                    else 400 if key in ("wrong_id", "wrong_name", "invalid_output", "duplicate", "ambiguous")
                    else 200)
        assert row["status"] == expected, (key, row)
    return dict(requests=receipts, public_requests=len(receipts), generations=3, document_reads=1)
