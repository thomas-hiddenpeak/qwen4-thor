"""Targeted instrument for an inherited development lease on Thor."""

import gzip
import hashlib
import http.client
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def events(raw):
    result = []
    for row in raw.replace(b"\r\n", b"\n").split(b"\n\n"):
        if not row.strip() or row.startswith(b":"):
            continue
        name, data = row.splitlines()
        assert data.startswith(b"data: ")
        event = json.loads(data[6:])
        assert name == ("event: " + event["type"]).encode() and event[
            "sequence_number"
        ] == len(result)
        result.append(event)
    assert result[-1]["type"] == "response.completed"
    return result


def business(port, token, out):
    receipts = []
    secret = secrets.token_urlsafe(30)
    proof = "project-" + secrets.token_hex(9)

    def call(
        label,
        method,
        path,
        body=None,
        owner="alpha",
        status=200,
        content="application/json",
    ):
        headers = {"X-Q4T-Client-Id": owner, "X-Q4T-Gateway-Token": token}
        if body is not None:
            headers["Content-Type"] = content
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        with_conn = http.client.HTTPConnection("127.0.0.1", port, timeout=110)
        try:
            with_conn.request(method, "/v1" + path, body, headers)
            res = with_conn.getresponse()
            raw = res.read(8 << 20)
            assert len(raw) < 8 << 20 and all(
                x.encode() not in raw for x in (secret, token)
            )
            assert b'"domain_secrets"' not in raw
            (out / (label + ".wire.gz")).write_bytes(gzip.compress(raw, mtime=0))
            receipts.append(
                dict(
                    name=label,
                    status=res.status,
                    sha256=hashlib.sha256(raw).hexdigest(),
                )
            )
            assert res.status == status, (label, res.status)
            return raw
        finally:
            with_conn.close()

    boundary = "q4t" + secrets.token_hex(12)
    upload = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
        f"Content-Type: text/plain\r\n\r\n{proof}\n\r\n--{boundary}--\r\n"
    ).encode()
    file = json.loads(
        call(
            "file",
            "POST",
            "/files",
            upload,
            content="multipart/form-data; boundary=" + boundary,
        )
    )["id"]
    policy = dict(type="allowlist", allowed_domains=["release.test"])
    declaration = dict(
        type="code_interpreter",
        allowed_callers=["programmatic"],
        container=dict(
            type="auto",
            file_ids=[file],
            network_policy=dict(
                policy,
                domain_secrets=[
                    dict(name="RELEASE_KEY", domain="release.test", value=secret)
                ],
            ),
        ),
    )
    tools = [dict(type="programmatic_tool_calling"), declaration]
    python = "with open('/mnt/data/count','a') as f: f.write('X')\nprint(open('/mnt/data/release.txt').read().strip())"
    js = (
        "const r=await tools.code_interpreter({code:"
        + json.dumps(python)
        + "}); text(r.logs.trim());"
    )
    envelope = dict(
        model="qwen3.8-flash-next",
        tools=tools,
        temperature=0,
        reasoning={"effort": "none"},
        max_output_tokens=550,
        max_tool_calls=2,
        store=True,
        include=["code_interpreter_call.outputs"],
        stream_options={"include_obfuscation": False},
        stream=True,
    )
    start = events(
        call(
            "initial",
            "POST",
            "/responses",
            dict(
                envelope,
                tool_choice={"type": "programmatic_tool_calling"},
                input="Use a single JavaScript program with exactly the following code. Then give only its result.\n"
                + js,
            ),
        )
    )
    response = start[-1]["response"]

    def one(output, kind):
        (v,) = [x for x in output if x["type"] == kind]
        return v

    output = response["output"]
    program = one(output, "program")
    child = one(output, "code_interpreter_call")
    assert (
        not {"caller", "call_id"}.intersection(child)
        and child["id"].startswith("ci_p_")
        and child["outputs"][0]["logs"].strip() == proof
    )
    assert (
        one(output, "program_output")["result"] == proof
        and child["status"] == "completed"
    )
    assert one(output, "message")["content"][0]["text"].strip() == proof
    route = "/responses/" + response["id"]
    assert (
        json.loads(
            call("stored", "GET", route + "?include[]=code_interpreter_call.outputs")
        )
        == response
    )
    assert (
        events(
            call(
                "replay",
                "GET",
                route
                + "?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false",
            )
        )
        == start
    )
    call("foreign", "GET", route, owner="beta", status=404)
    again = events(
        call(
            "resume",
            "POST",
            "/responses",
            dict(envelope, tool_choice="none", input=[program]),
        )
    )
    following = again[-1]["response"]["output"]
    assert one(following, "code_interpreter_call") == child and one(
        following, "program_output"
    ) == one(output, "program_output")
    cid = child["container_id"]
    info = json.loads(call("container", "GET", "/containers/" + cid))
    assert info["network_policy"] == policy
    files = json.loads(call("files", "GET", "/containers/" + cid + "/files"))["data"]
    (counter,) = [v for v in files if v["path"] == "/mnt/data/count"]
    assert (
        call(
            "count",
            "GET",
            "/containers/" + cid + "/files/" + counter["id"] + "/content",
        )
        == b"X"
    )
    assert len(receipts) == 9
    return dict(
        exact_nonce=True,
        frames=len(start),
        resume_frames=len(again),
        requests=receipts,
        generated_responses=2,
        committed_counter="X",
        stored_tools_private=True,
        foreign_status=404,
    )


if __name__ != "__main__" or not __debug__ or not os.geteuid():
    raise SystemExit(
        "run as an unprivileged user with assertions and an inherited lease"
    )
os.umask(0o077)
bin, cases, work = map(lambda name: Path(name).resolve(), sys.argv[1:])
assert work.is_relative_to(Path(".q4t-work").resolve())
work.mkdir()
assert sha(bin.read_bytes()) == json.loads(cases.read_bytes())["candidate"]
machine = json.loads(Path("build/service/engine/manifest.json").read_bytes())


def snapshot():
    paths = [
        Path("build") / x
        for x in (
            "q4t",
            "q4t.release.json",
            "service/manifest.json",
            "service.release.json",
            "service-native-state/ledger.json",
        )
    ]
    return [sha(x.read_bytes()) for x in paths]


before = snapshot()
lease = int(os.environ["Q4T_MANAGED_LEASE_FD"])
assert os.path.samefile("/proc/self/fd/" + str(lease), ".q4t-work/gpu-exclusive.lock")
home = work
token = secrets.token_hex(32)
clients = [
    dict(
        id=who,
        max_inflight=4,
        max_control_inflight=4,
        max_prompt_tokens=16384,
        max_output_tokens=1024,
        max_body_bytes=1048576,
        requests_per_minute=32,
        tokens_per_minute=65536,
    )
    for who in ("alpha", "beta")
]
policy = home / "clients.json"
policy.write_text(
    json.dumps(
        dict(
            version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients
        )
    )
)
socks = [socket.socket() for _ in range(2)]
for x in socks:
    x.bind(("127.0.0.1", 0))
p, ops = ports = [x.getsockname()[1] for x in socks]
args = [
    str(bin),
    "serve",
    "--model-dir",
    machine["model_dir"],
    "--host",
    "127.0.0.1",
    "--port",
    str(p),
    "--operations-port",
    str(ops),
    "--mtp",
    "--max-seq",
    "1",
    "--max-len",
    "8192",
    "--max-prefill",
    "2048",
    "--max-tokens",
    "768",
    "--max-inflight-requests",
    "8",
    "--max-queued-requests",
    "2",
    "--object-store-dir",
    str(home / "objects"),
    "--client-policy-file",
    str(policy),
]
report = {"engine": sha(bin.read_bytes()), "starts": 1}


def timed(*args):
    raise TimeoutError("stage deadline")


signal.signal(signal.SIGALRM, timed)
signal.alarm(390)


def call(uri, body=None, timeout=90):
    assert proc.poll() is None and Path("/proc/%s/exe" % proc.pid).samefile(bin)
    conn = http.client.HTTPConnection("127.0.0.1", p, timeout=timeout)
    try:
        conn.request(
            "POST" if body else "GET",
            uri,
            json.dumps(body).encode() if body else None,
            {}
            if uri == "/readyz"
            else {
                "Content-Type": "application/json",
                "X-Q4T-Client-Id": "alpha",
                "X-Q4T-Gateway-Token": token,
            },
        )
        r = conn.getresponse()
        data = r.read(17 * 1024 * 1024)
        assert len(data) < 17 * 1024 * 1024
        return r.status, r.getheader("Content-Type", "").split(";")[0], data
    finally:
        conn.close()


def save():
    (work / "partial.json").write_text(json.dumps(report, indent=2))


for x in socks:
    x.close()
with (work / "model.log").open("xb") as log:
    proc = subprocess.Popen(
        args,
        stdout=log,
        stderr=log,
        pass_fds=(lease,),
        stdin=subprocess.DEVNULL,
        env={"HOME": str(home), "LANG": "C.UTF-8", "PATH": "/nonexistent"},
    )
try:
    end = time.monotonic() + 155
    while time.monotonic() < end:
        assert proc.poll() is None
        try:
            if call("/readyz", timeout=1)[0] == 200:
                break
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.35)
    else:
        raise TimeoutError("readiness")
    print("PASS ready")
    report["workflow"] = business(p, token, work)
    save()
    print("PASS workflow")
    st, _, data = call(
        "/v1/chat/completions",
        dict(
            model="qwen3.8-flash-next",
            enable_thinking=False,
            temperature=0,
            max_completion_tokens=32,
            messages=[
                dict(
                    role="user",
                    content="Compute 17 + 25. Reply only with the decimal number.",
                )
            ],
        ),
    )
    choice = json.loads(data)["choices"][0]
    assert (
        st == 200
        and choice["finish_reason"] == "stop"
        and choice["message"]["content"].strip() == "42"
    )
    assert call("/readyz")[0] == 200
    report["chat"] = dict(http=st, answer="42", finish="stop", ready=True)
    print("PASS Chat")
finally:
    signal.alarm(0)
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=28)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    assert snapshot() == before
    for port in ports:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
    report["postflight"] = dict(
        installed_unchanged=True, ports_free=True, returncode=proc.returncode
    )
    save()
assert proc.returncode == 0
(work / "result.json").write_text(json.dumps(report, indent=2))
print("PASS cleanup")
