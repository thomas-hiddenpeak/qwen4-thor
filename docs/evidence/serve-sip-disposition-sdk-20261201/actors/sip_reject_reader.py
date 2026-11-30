"""Send the SIP disposition through an installed official Python client."""
import hashlib
import json
import re
import ssl
import sys
from urllib.parse import urlsplit

import openai
try:
    import httpx2 as httpx
except ImportError:
    import httpx


def run(plan):
    sdk = "python-" + openai.__version__
    assert sdk == plan["sdk"]
    base = urlsplit(plan["base"])
    assert base.scheme == "https" and base.hostname == "127.0.0.1" and base.port and base.path == "/v1"
    assert not any((base.username, base.password, base.query, base.fragment))
    live = plan["family"] == "live"
    assert plan["family"] in ("live", "realtime")
    call = plan["id"]
    assert re.fullmatch(("live_" if live else "rtc_") + r"[A-Za-z0-9_-]{8,128}", call)
    route = ("/live/sessions/" if live else "/realtime/calls/") + call + "/reject"
    rows = []

    for role, expected in (("peer", 404), ("owner", 200), ("owner", 404)):
        def observe(res):
            req = res.request
            assert req.method == "POST" and str(req.url) == plan["base"] + route
            assert req.headers["authorization"] == "Bearer " + plan[role]
            body = req.read()
            assert json.loads(body) == {"status_code": 486}
            raw = res.read()
            assert len(raw) < 8192
            error = None if not raw else json.loads(raw)["error"]["code"]
            rows.append(dict(role=role, method=req.method, path=req.url.path, query=req.url.query.decode(),
                             lang=req.headers["x-stainless-lang"], version=req.headers["x-stainless-package-version"],
                             trace=res.headers["x-request-id"], status=res.status_code, error=error,
                             bytes=len(raw), reply_sha256=hashlib.sha256(raw).hexdigest(),
                             request_sha256=hashlib.sha256(body).hexdigest(), status_code=486))
        transport = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=plan["ca"]),
                                              trust_env=False, event_hooks={"response": [observe]})
        with openai.OpenAI(api_key=plan[role], base_url=plan["base"], http_client=transport,
                           timeout=8, max_retries=0) as client:
            family = getattr(client, "live", None) if live else client.realtime
            calls = getattr(family, "sessions" if live else "calls", None)
            mode = "resource" if calls is not None else "generic"
            assert mode == plan["mode"]
            before = len(rows)
            try:
                if mode == "resource":
                    result = calls.reject(call, status_code=486)
                    assert result is None
                else:
                    result = client.post(route, cast_to=httpx.Response, body={"status_code": 486})
                    assert result.content == b""
                assert expected == 200
            except openai.APIStatusError as err:
                assert expected == err.status_code == 404
            assert len(rows) == before + 1 and rows[-1]["status"] == expected
    return dict(sdk=sdk, mode=mode, family=plan["family"], id=call, rows=rows)


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
