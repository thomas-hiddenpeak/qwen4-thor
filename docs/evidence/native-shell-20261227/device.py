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


DELTA = "response.shell_call_output_content.delta"
DONE = "response.shell_call_output_content.done"
LIMIT = 4 << 20


def events(data):
    result = []
    for block in data.replace(b"\r\n", b"\n").split(b"\n\n"):
        if not block.strip() or block.startswith(b":"):
            continue
        header, body = block.splitlines()
        event = json.loads(body.removeprefix(b"data: "))
        assert header == ("event: " + event["type"]).encode()
        result.append(event)
    return result


def business(port, gateway, dest):
    recorded = {}

    def save(name, data):
        assert gateway.encode() not in data
        (dest / (name + ".wire.gz")).write_bytes(gzip.compress(data, mtime=0))
        recorded[name] = hashlib.sha256(data).hexdigest()

    def open_request(method, path, body, role, content):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=100)
        headers = {"X-Q4T-Client-Id": role, "X-Q4T-Gateway-Token": gateway}
        if body is not None:
            headers["Content-Type"] = content
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        conn.request(method, "/v1" + path, body, headers)
        return conn, conn.getresponse()

    def request(
        name,
        method,
        path,
        body=None,
        role="alpha",
        status=200,
        media="application/json",
        raw=False,
    ):
        conn, result = open_request(method, path, body, role, media)
        try:
            data = result.read(LIMIT)
            save(name, data)
            assert result.status == status, (name, result.status, data[:500])
            return data if raw else json.loads(data)
        finally:
            conn.close()

    caps = request("capabilities", "GET", "/capabilities")
    assert caps["responses"]["shell"]["hosted"]["executor"] == "native"
    model = caps["model"]
    assert caps["responses"]["shell"]["hosted"]["allowed_callers"] == [
        "direct",
        "programmatic",
    ]
    common = dict(
        model=model,
        temperature=0,
        reasoning={"effort": "none"},
        max_output_tokens=500,
        max_tool_calls=2,
        store=True,
        tool_choice={"type": "programmatic_tool_calling"},
    )
    auto = {"type": "container_auto"}
    container = request("container", "POST", "/containers", {"name": "release-record"})
    owner = container["id"]
    reference = {"type": "container_reference", "container_id": owner}
    token = "REL-" + secrets.token_hex(5).upper()
    split = "q4tshellfixture"
    upload = (
        f'--{split}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="report.txt"\r\nContent-Type: text/plain\r\n\r\n'
        f"{token}\n\r\n--{split}--\r\n"
    ).encode()
    path = "/containers/" + owner + "/files"
    file = request(
        "uploaded", "POST", path, upload, media="multipart/form-data; boundary=" + split
    )
    assert file["path"] == "/mnt/data/report.txt"

    def options(env, instructions, **extra):
        tools = [
            {"type": "programmatic_tool_calling"},
            {"type": "shell", "environment": env, "allowed_callers": ["programmatic"]},
        ]
        return dict(common, input=instructions, tools=tools, **extra)

    def prompt(commands):
        code = (
            "const r = await tools.shell({commands:"
            + json.dumps(commands)
            + "}); text(r.output[0].stdout);"
        )
        return (
            "Call the programmatic tool once. Run the following exact JavaScript, "
            "including the text() call. Use only the shell provided to that program.\n"
            + code
            + "\nAfter the tool finishes, answer only with its printed text."
        )

    def live(label, body, observe):
        conn, received = open_request(
            "POST", "/responses", body, "alpha", "application/json"
        )
        raw = bytearray()
        parsed, times = [], []
        try:
            if received.status != 200:
                raw.extend(received.read(LIMIT))
                raise RuntimeError(f"{label}: {received.status}: {bytes(raw[:700])!r}")
            block = bytearray()
            start = time.monotonic()
            while len(raw) < LIMIT:
                line = received.readline(256 << 10)
                if not line:
                    break
                raw.extend(line)
                block.extend(line)
                if line.strip():
                    continue
                batch = events(bytes(block))
                block.clear()
                for item in batch:
                    parsed.append(item)
                    times.append(round(1000 * (time.monotonic() - start), 1))
                    if not observe(item, parsed):
                        return parsed, times
            assert not block and len(raw) < LIMIT
            return parsed, times
        finally:
            conn.close()
            save(label, bytes(raw))

    stream = {"stream": True, "stream_options": {"include_obfuscation": False}}
    # Appending twice cannot produce the accepted one-byte file. The X only
    # appears when both expressions see the redirected loop output.
    command = (
        "for i in a b; do v=$(printf hidden; break); printf A; break; done >> count.txt; "
        "sed -i -e s/A/B/ -e s/B/X/ count.txt; cat report.txt"
    )
    rows, times = live(
        "live", options(reference, prompt([command]), **stream), lambda *_: True
    )
    assert [e["sequence_number"] for e in rows] == list(range(len(rows)))
    assert rows[-1]["type"] == "response.completed", (
        rows[-1].get("response", {}).get("error")
    )
    resource = rows[-1]["response"]
    target = "/responses/" + resource["id"]
    assert request("stored", "GET", target) == resource
    assert (
        events(
            request(
                "replay",
                "GET",
                target + "?stream=true&include_obfuscation=false",
                raw=True,
            )
        )
        == rows
    )

    def outcome(reply):
        assert reply["status"] == "completed", reply.get("error")
        by_type = {
            k: [i for i in reply["output"] if i["type"] == k]
            for k in ("program", "shell_call", "shell_call_output", "program_output")
        }
        assert all(len(items) == 1 for items in by_type.values()), list(by_type)
        program, call, output, answer = (items[0] for items in by_type.values())
        assert (
            call["caller"]
            == output["caller"]
            == {"type": "program", "caller_id": program["call_id"]}
        )
        assert (
            answer["call_id"] == program["call_id"]
            and call["call_id"] == output["call_id"]
        )
        return program, call, output, answer

    program, call, item, answer = outcome(resource)
    assert call["environment"] == reference and call["action"]["commands"] == [command]
    assert item["output"] == [
        {
            "stdout": token + "\n",
            "stderr": "",
            "outcome": {"type": "exit", "exit_code": 0},
        }
    ]
    assert answer["result"].strip() == token and token not in program["code"]
    assert any(
        token in part.get("text", "")
        for o in resource["output"]
        if o["type"] == "message"
        for part in o["content"]
    )
    first = next(e for e in rows if e["type"] == DELTA)
    cursor = first["sequence_number"]
    assert (
        events(
            request(
                "suffix",
                "GET",
                target
                + f"?stream=true&include_obfuscation=false&starting_after={cursor}",
                raw=True,
            )
        )
        == rows[cursor + 1 :]
    )
    request("foreign", "GET", target, role="beta", status=404)
    # A new public response can resume an interrupted item's exact ID.
    controls = options(reference, [program, call])
    controls["tool_choice"] = "none"
    resumed = request("resumed", "POST", "/responses", controls)
    assert resumed["status"] == "completed"
    assert [o for o in resumed["output"] if o["type"] == "shell_call_output"] == [item]
    assert [o for o in resumed["output"] if o["type"] == "program_output"] == [answer]
    assert not any(o["type"] == "shell_call" for o in resumed["output"])
    forged = json.loads(json.dumps(item))
    forged["output"][0]["stdout"] = "forged"
    controls["input"] = [program, call, forged]
    error = request("forged", "POST", "/responses", controls, status=400)
    assert error["error"]["code"] == "invalid_program_state", error
    files = request("files-after-resume", "GET", path)["data"]
    counter = next(f for f in files if f["path"] == "/mnt/data/count.txt")
    assert (
        request(
            "count-content", "GET", path + "/" + counter["id"] + "/content", raw=True
        )
        == b"X"
    )
    plain = request(
        "auto", "POST", "/responses", options(auto, prompt(["printf AUTO"]))
    )
    _, auto_call, auto_output, auto_answer = outcome(plain)
    assert (
        auto_call["environment"]["container_id"] != owner
        and auto_answer["result"] == "AUTO"
    )
    assert auto_output["output"][0]["stdout"] == "AUTO"
    direct = request(
        "direct",
        "POST",
        "/responses",
        dict(
            model=model,
            temperature=0,
            reasoning={"effort": "none"},
            max_output_tokens=600,
            max_tool_calls=1,
            store=True,
            tool_choice={"type": "shell"},
            input="Use the hosted shell to run printf AUTOWORK. Answer with exactly its output.",
            tools=[dict(type="shell", environment=auto)],
        ),
    )
    automatic = next(i for i in direct["output"] if i["type"] == "shell_call")
    printed = next(i for i in direct["output"] if i["type"] == "shell_call_output")
    assert (
        direct["status"] == "completed"
        and automatic["environment"]["container_id"] != owner
    )
    assert printed["output"][0]["stdout"] == "AUTOWORK"
    assert any(
        "AUTOWORK" in part.get("text", "")
        for o in direct["output"]
        if o["type"] == "message"
        for part in o["content"]
    )
    cancel_id = None

    def cancel(event, prefix):
        nonlocal cancel_id
        if event["type"] != DELTA or "PENDING" not in event["delta"].get("stdout", ""):
            return True
        cancel_id = prefix[0]["response"]["id"]
        stopped = request("cancel", "POST", "/responses/" + cancel_id + "/cancel")
        assert stopped["status"] == "cancelled"
        return False

    prefix, _ = live(
        "cancel-prefix",
        options(
            reference,
            prompt(
                [
                    "printf PENDING; printf dirty > transient.txt; sleep 3; printf TOO_LATE"
                ]
            ),
            background=True,
            **stream,
        ),
        cancel,
    )
    assert cancel_id
    cancelled = request("cancelled", "GET", "/responses/" + cancel_id)
    assert cancelled["status"] == "cancelled"
    stopped = next(i for i in cancelled["output"] if i["type"] == "shell_call_output")
    assert stopped["status"] == "incomplete" and stopped["output"] == []
    replay = events(
        request(
            "cancel-replay",
            "GET",
            "/responses/" + cancel_id + "?stream=true&include_obfuscation=false",
            raw=True,
        )
    )
    assert replay[: len(prefix)] == prefix and not any(
        e["type"] in (DONE, "response.completed") for e in replay
    )
    after = request("files-after-cancel", "GET", path)
    assert sorted(x["path"] for x in after["data"]) == [
        "/mnt/data/count.txt",
        "/mnt/data/report.txt",
    ]
    return dict(
        digests=recorded,
        exact_nonce=True,
        frames=len(rows),
        foreign_status=404,
        invalid_replay_status=400,
        stored_replayed=True,
        continued_without_repeat=True,
        single_write="X",
        loop_and_edits=True,
        scoped_substitution=True,
        automatic="AUTO",
        direct="AUTOWORK",
        cancelled_prefix=len(prefix),
        cancelled=cancelled["status"],
        uncommitted_file_absent=True,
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
