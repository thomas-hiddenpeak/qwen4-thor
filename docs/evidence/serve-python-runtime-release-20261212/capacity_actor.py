"""Read the registered project record through the public programmatic Code Interpreter."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPConnection, HTTPSConnection
import json
from pathlib import Path
import secrets
import ssl


SOURCE = Path(__file__).resolve().parents[1] / "serve-container-count-release-20261212" / "issued.json"
FORMAT = {"type": "json_schema", "name": "project_release", "strict": True, "schema": {
    "type": "object", "properties": {"revision": {"type": "integer"}, "primary_prefix": {"type": "string"}},
    "required": ["revision", "primary_prefix"], "additionalProperties": False}}


def events(raw):
    return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b"data: {")]


def only(output, kind):
    item, = (i for i in output if i["type"] == kind)
    return item


def run(port, ca, keys, model, capacity, out):
    tls = ssl.create_default_context(cafile=ca) if ca else None
    private = secrets.token_urlsafe(32)
    captured, receipts = {}, []

    def call(label, method, path, body=None, media="application/json", who="alpha", expected=200):
        client = (HTTPSConnection("127.0.0.1", port, context=tls, timeout=120) if tls
                  else HTTPConnection("127.0.0.1", port, timeout=120))
        with closing(client):
            headers = {"Authorization": "Bearer " + keys[who]}
            if body is not None:
                headers["Content-Type"] = media
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
            client.request(method, "/v1" + path, body, headers)
            response = client.getresponse()
            raw = response.read(8 << 20)
            assert len(raw) < 8 << 20 and all(k.encode() not in raw for k in (*keys.values(), private))
            assert b'"domain_secrets"' not in raw
            (out / (label + ".wire.gz")).write_bytes(gzip.compress(raw, mtime=0))
            assert response.status == expected, (label, response.status, raw[:200])
            captured[label] = raw.decode()
            receipts.append(dict(name=label, http_status=response.status, sha256=hashlib.sha256(raw).hexdigest()))
            return raw

    source = SOURCE.read_bytes()
    publication = json.loads(source)["publication"]
    expected = {"revision": publication["publication_revision"], "primary_prefix": publication["primary"][:12]}
    boundary = "q4t" + secrets.token_hex(12)
    upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
              f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="issued.json"\r\n'
              'Content-Type: application/json\r\n\r\n').encode() + source + f'\r\n--{boundary}--\r\n'.encode()
    file = json.loads(call("file", "POST", "/files", upload, "multipart/form-data; boundary=" + boundary))["id"]
    public = dict(type="allowlist", allowed_domains=["release.test"])
    policy = dict(public, domain_secrets=[dict(name="RELEASE_KEY", domain="release.test", value=private)])
    tool = dict(type="code_interpreter", allowed_callers=["programmatic"],
                container=dict(type="auto", file_ids=[file], network_policy=policy))
    code = ("import json\np=json.load(open('/mnt/data/issued.json'))['publication']\n"
            "print(json.dumps(dict(revision=p['publication_revision'],primary_prefix=p['primary'][:12])))")
    program = "const r=await tools.code_interpreter({code:" + json.dumps(code) + "}); text(r.logs.trim());"
    prompt = "Use a single JavaScript program with exactly the following code. Then return its JSON result as your final answer.\n" + program
    assert str(expected["revision"]) not in prompt and expected["primary_prefix"] not in prompt
    body = dict(model=model, input=prompt, tools=[dict(type="programmatic_tool_calling"), tool],
                tool_choice=dict(type="programmatic_tool_calling"), temperature=0, reasoning=dict(effort="none"),
                max_output_tokens=550, max_tool_calls=2, store=True, stream=True, text=dict(format=FORMAT),
                include=["code_interpreter_call.outputs"], stream_options=dict(include_obfuscation=False))
    stream = events(call("python", "POST", "/responses", body))
    assert [e["sequence_number"] for e in stream] == list(range(len(stream))) and stream[-1]["type"] == "response.completed"
    response = stream[-1]["response"]
    fmt = response["text"]["format"]
    assert all(fmt.get(k) == v for k, v in FORMAT.items()) and response["status"] == "completed"
    assert only(response["tools"], "code_interpreter")["container"]["network_policy"] == public
    output = response["output"]
    parent, child, result = (only(output, k) for k in ("program", "code_interpreter_call", "program_output"))
    assert child["status"] == "completed" and child["id"].startswith("ci_p_") and parent["call_id"] == result["call_id"]
    assert not {"caller", "call_id"}.intersection(child)
    answer = json.loads(only(output, "message")["content"][0]["text"])
    for obj in (answer, json.loads(child["outputs"][0]["logs"]), json.loads(result["result"])):
        assert obj == expected and type(obj["revision"]) is int and type(obj["primary_prefix"]) is str
    route = "/responses/" + response["id"]
    assert json.loads(call("stored", "GET", route + "?include[]=code_interpreter_call.outputs")) == response
    assert events(call("replay", "GET", route + "?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false")) == stream
    call("foreign", "GET", route, who="beta", expected=404)
    assert json.loads(call("container", "GET", "/containers/" + child["container_id"]))["network_policy"] == public
    (out / "http.json.gz").write_bytes(gzip.compress(json.dumps(captured, separators=(",", ":")).encode(), mtime=0))
    return dict(model_requests=1, requests=len(receipts), endpoint_receipts=receipts, capacity=capacity,
                caller="programmatic", id=response["id"], call_id=child["id"], parent=parent["call_id"],
                container=child["container_id"], file=file, proof=expected, answer=answer, events=len(stream),
                stored_tools_private=True, replay_matches=True, foreign_status=404, source_sha256=hashlib.sha256(source).hexdigest())
