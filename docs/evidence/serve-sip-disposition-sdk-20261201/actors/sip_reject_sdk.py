"""Run an official SDK against a supplied inbound call and validate the HTTP evidence."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def run_client(runtime, sdk, family, resource_id, base, ca, tokens, mode):
    here = Path(__file__).resolve().parent
    if sdk.startswith("python-"):
        command = [runtime, "-I", "-B", here / "sip_reject_reader.py"]
    else:
        command = ["node", here / "sip_reject_reader.mjs", runtime]
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=str(ca))
    env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
    plan = dict(sdk=sdk, family=family, id=resource_id, base=base, ca=str(ca), mode=mode, **tokens)
    completed = subprocess.run(command, input=json.dumps(plan), text=True, capture_output=True, env=env,
                               cwd=here, timeout=32)
    if completed.returncode:
        # HTTP exceptions may include requests. Surface only the failing call site.
        frames = [line.strip() for line in completed.stderr.splitlines()
                  if ("sip_reject_reader" in line and "Bearer" not in line)]
        raise RuntimeError(f"{sdk} {family} disposition client failed ({completed.returncode}): {frames[-2:]}")
    return json.loads(completed.stdout)


def check(actor, sdk, family, resource_id, mode, catalog):
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    require((actor["sdk"], actor["mode"], actor["family"], actor["id"]) ==
            (sdk, mode, family, resource_id), "SDK, accessor or call identity differs")
    live = family == "live"
    require(family in ("live", "realtime") and mode in ("resource","generic")
            and re.fullmatch(("live_" if live else "rtc_") + r"[A-Za-z0-9_-]{8,128}", resource_id),
            "Invalid method family or public call handle")
    root = "/live/sessions/" if live else "/realtime/calls/"
    path = "/v1" + root + resource_id + "/reject"
    operation = ("POST", root + ("{session_id}" if live else "{call_id}") + "/reject")
    rows = actor["rows"]
    require(len(rows) == 3, "Unexpected request count")
    lang, version = sdk.split("-", 1)
    seen = set()
    for row, (role, status) in zip(rows, (("peer",404),("owner",200),("owner",404)), strict=True):
        require((row["method"],row["path"],row["query"],row["status"],row["role"],row["status_code"]) ==
                ("POST",path,"",status,role,486), "Method, target, owner or HTTP result differs")
        require(row["version"] == version and row["lang"] == ("python" if lang=="python" else "js")
                and re.fullmatch(r"req-[a-f0-9]{32}", row["trace"]) and row["trace"] not in seen
                and re.fullmatch(r"[a-f0-9]{64}", row["request_sha256"])
                and re.fullmatch(r"[a-f0-9]{64}", row["reply_sha256"]), "SDK headers or trace differs")
        require(catalog.match(row, client=sdk) == operation, "Public method differs")
        if status == 200:
            require(row["bytes"] == 0 and row["error"] is None
                    and row["reply_sha256"] == hashlib.sha256(b"").hexdigest(), "SIP success must have an empty payload")
        else:
            require(row["bytes"] > 0 and isinstance(row["error"], str) and row["error"],
                    "Missing scoped error")
        seen.add(row["trace"])
    return seen
