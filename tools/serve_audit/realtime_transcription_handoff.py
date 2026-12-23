"""Exercise a freshly delegated project transcription on a selected native service generation."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import time
from urllib.parse import urlsplit

from .producer_sdk_evidence import require
from .realtime_credential_business import parameters, public_receipt, reader
from .realtime_credential_evidence import LEAD, REQUEST, verify_issue, verify_redemption
from .sdk_business_evidence import Catalog
from tools.serve_live.client_acceptance import phone_query_matches

TRANSCRIPTION = "transcription"
SOCKET_PATH = "/v1/realtime?intent=transcription"
READER = Path(__file__).with_name("realtime_credential_redeem.mjs")


def deny(base, ca, grant, path):
    """Use the live client binding, including a genuine upgrade for a superseded model."""
    origin = urlsplit(base)
    require(origin.scheme == "https" and origin.hostname == "127.0.0.1" and origin.port
            and origin.path == "/v1" and not origin.username and not origin.password,
            "Expected the test service's loopback TLS origin")
    headers = {"Authorization": "Bearer " + grant}
    if path == SOCKET_PATH:
        headers.update({"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
                        "Sec-WebSocket-Key": base64.b64encode(secrets.token_bytes(16)).decode(),
                        "OpenAI-Beta": "realtime=v1"})
    else:
        require(path == "/v1/models", "Unexpected bearer scope check")
    connection = http.client.HTTPSConnection(origin.hostname, origin.port, timeout=8,
                                              context=ssl.create_default_context(cafile=ca))
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        require(response.status == 401, "Credential unexpectedly granted access")
        raw = response.read(65537)
        require(len(raw) <= 65536, "Oversized denial response")
        body = json.loads(raw)
        trace = response.getheader("X-Request-ID")
        require(REQUEST.fullmatch(trace or "") and body["error"]["code"], "Missing scoped denial identity")
        return dict(path=path, status=response.status, trace=trace, code=body["error"]["code"],
                    sha256=hashlib.sha256(grant.encode()).hexdigest())
    finally:
        connection.close()


def verify(record, role, clip, catalog, previous=None):
    require(record["role"] == role and record["sdk"] == LEAD, "Credential phase owner differs")
    grant, socket, denied = record["grant"], record["socket"], record["ordinary_api"]
    row = verify_issue(grant, TRANSCRIPTION, LEAD, role, catalog)
    verify_redemption(grant, socket, clip, {}, phone_query_matches)
    require(denied["path"] == "/v1/models" and denied["status"] == 401 and denied["code"]
            and denied["sha256"] == grant["secret_sha256"]
            and REQUEST.fullmatch(denied["trace"]) and denied["trace"] != row["trace"],
            "Ordinary API did not reject the transcription-only credential")
    require("ek_" not in json.dumps(record), "Credential bearer leaked into the receipt")
    if previous is not None:
        require(previous["grant"]["secret_sha256"] != grant["secret_sha256"]
                and previous["socket"]["session"] != socket["session"]
                and previous["grant"]["wire"]["trace"] != row["trace"]
                and previous["socket"]["clip_sha256"] == socket["clip_sha256"],
                "The new service generation did not issue an independent credential for the same clip")
    if "superseded" in record:
        old = record["superseded"]
        require(previous is not None and old["path"] == SOCKET_PATH and old["status"] == 401 and old["code"]
                and old["sha256"] == previous["grant"]["secret_sha256"]
                and old["expires_at"] == previous["grant"]["wire"]["reply"]["client_secret"]["expires_at"]
                and old["checked_at"] < old["expires_at"]
                and REQUEST.fullmatch(old["trace"]) and old["trace"] not in {row["trace"], denied["trace"]},
                "Superseded credential was not rejected while still unexpired")


def execute(base, ca, key, role, python_sdk, node_sdk, clip, previous=None, superseded=None):
    """Return the nonsecret receipt and a short-lived grant for an in-memory recovery check."""
    catalog = Catalog.published()
    with open(os.devnull, "w") as errors, reader(LEAD, python_sdk, base, ca, key, errors) as issue:
        packet = issue(dict(kind=TRANSCRIPTION, params=parameters(TRANSCRIPTION, LEAD)))
        grant, token = public_receipt(packet, TRANSCRIPTION, LEAD, role, catalog)
    expired = None
    if superseded is not None:
        old_token, expiry = superseded
        require(previous is not None and int(time.time()) < expiry, "Old grant expired before recovery")
        denied = deny(base, ca, old_token, SOCKET_PATH)
        expired = dict(denied, checked_at=int(time.time()), expires_at=expiry)
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=str(ca))
    env.pop("NODE_TLS_REJECT_UNAUTHORIZED", None)
    args = dict(base=base, token=token, issuer=LEAD, kind=TRANSCRIPTION, business=True,
                clip=str(clip["path"]), clip_sha256=clip["sha256"])
    child = subprocess.run(["node", READER, node_sdk], input=json.dumps(args), env=env,
                           text=True, capture_output=True, timeout=115)
    require(child.returncode == 0, "The typed transcription WebSocket failed")
    require(token not in child.stdout and key not in child.stdout, "Socket returned a bearer")
    record = dict(role=role, sdk=LEAD, grant=grant, socket=json.loads(child.stdout),
                  ordinary_api=deny(base, ca, token, "/v1/models"))
    if expired is not None:
        record["superseded"] = expired
    verify(record, role, clip, catalog, previous)
    return record, (token, grant["wire"]["reply"]["client_secret"]["expires_at"])
