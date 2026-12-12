"""Exercise direct interpreter cancellation, a missing workspace and a real Python exception."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
from pathlib import Path
import ssl
import sys


EVIDENCE = Path(__file__).resolve().parent.parent
BASE = EVIDENCE / "serve-responses-audio-20261212" / "device.py"
sys.path.insert(0, str(BASE.parent))
spec = importlib.util.spec_from_file_location("thor_private_service", BASE)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


def events(raw):
    return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b"data: {")]


def interpreter(response):
    item, = (item for item in response["output"] if item["type"] == "code_interpreter_call")
    return item


def business(port, ca, keys, _sdks, out):
    tls = ssl.create_default_context(cafile=ca)
    headers = {"Authorization": "Bearer " + keys["alpha"], "Content-Type": "application/json"}
    limit = 8 << 20
    observations = {}
    logs = "?include[]=code_interpreter_call.outputs"

    def connect():
        return HTTPSConnection("127.0.0.1", port, context=tls, timeout=100)

    def record(name, status, raw):
        assert name not in observations and len(raw) < limit
        assert all(key.encode() not in raw for key in keys.values())
        (out / (name + ".wire.gz")).write_bytes(gzip.compress(raw, mtime=0))
        observations[name] = {"status": status, "sha256": hashlib.sha256(raw).hexdigest()}

    def call(name, method, path, body=None, expected=200):
        with closing(connect()) as conn:
            conn.request(method, "/v1" + path, None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            raw = response.read(limit)
            record(name, response.status, raw)
            assert response.status == expected, (name, response.status, raw[:300])
            return raw

    def request(code, container, **options):
        return dict(model="qwen3.8-flash-next", temperature=0, reasoning={"effort": "none"},
                    store=True, include=["code_interpreter_call.outputs"], max_tool_calls=1,
                    max_output_tokens=475, tools=[{"type": "code_interpreter", "container": container}],
                    tool_choice={"type": "code_interpreter"},
                    input="Run this exact Python code once. Do not repair it. Then report the result.\n" + code,
                    **options)

    source = ("with open('/mnt/data/direct.txt','w') as f: f.write('X')\n"
              "print(sum(i % 97 for i in range(16000000)))")
    streaming = {"stream": True, "stream_options": {"include_obfuscation": False}}
    body = request(source, {"type": "auto"}, background=True, **streaming)
    route = None
    cancelled = None
    with closing(connect()) as conn:
        conn.request("POST", "/v1/responses", json.dumps(body), headers)
        response = conn.getresponse()
        assert response.status == 200 and response.getheader("Content-Type").startswith("text/event-stream")
        live = bytearray()
        while line := response.readline(limit):
            live.extend(line)
            assert len(live) < limit
            if not line.startswith(b"data: {"):
                continue
            event = json.loads(line[6:])
            if event["type"] == "response.created":
                route = "/responses/" + event["response"]["id"]
            if event["type"] == "response.code_interpreter_call.interpreting":
                assert route and cancelled is None
                running = json.loads(call("running", "GET", route + logs))
                child = interpreter(running)
                assert (running["status"], child["id"], child["status"], child["outputs"]) == (
                    "in_progress", event["item_id"], "interpreting", None)
                cancelled = json.loads(call("cancel", "POST", route + "/cancel"))
        record("live", response.status, bytes(live))
    assert cancelled and cancelled["status"] == "cancelled"
    child = interpreter(cancelled)
    assert child["status"] == "incomplete" and child["outputs"] is None
    assert json.loads(call("original", "GET", route + logs)) == cancelled
    cursor = next(e["sequence_number"] - 1 for e in events(live) if e["type"].endswith(".interpreting"))
    replay = call("replay", "GET", route + logs + "&stream=true&include_obfuscation=false&starting_after=" + str(cursor))
    assert events(replay) == events(live)[cursor + 1:]
    container = child["container_id"]
    workspace = "/containers/" + container
    assert json.loads(call("files", "GET", workspace + "/files"))["data"] == []
    assert json.loads(call("delete", "DELETE", workspace))["deleted"]
    absent = json.loads(call("absent", "GET", workspace, expected=404))["error"]

    missing = call("missing-live", "POST", "/responses", request("print(42)", container, **streaming))
    terminal, = (e["response"] for e in events(missing) if e["type"] == "response.failed")
    failed = json.loads(call("missing-stored", "GET", "/responses/" + terminal["id"] + logs))
    assert failed == terminal and failed["error"]["type"] == absent["code"]
    assert interpreter(failed)["status"] == "incomplete" and interpreter(failed)["outputs"] is None

    genuine = json.loads(call("exception", "POST", "/responses", request("print(1 / 0)", {"type": "auto"})))
    error = interpreter(genuine)
    assert genuine["status"] == "completed" and error["status"] == "failed"
    assert "ZeroDivisionError" in error["outputs"][0]["logs"]
    return dict(requests=observations, response=cancelled["id"], child=child["id"], cursor=cursor,
                missing=failed["id"], exception=genuine["id"], container=container)


if __name__ == "__main__":
    driver.run = business
    driver.main()
