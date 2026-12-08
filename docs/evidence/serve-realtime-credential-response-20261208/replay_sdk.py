"""Replay two redacted q4t responses through the installed OpenAI Python SDK."""
import argparse
from copy import deepcopy
import hashlib
import importlib
import json
from pathlib import Path

import openai


def check(role, package, mode, transport):
    ticket = package["credential"]
    body = deepcopy(ticket["value"])
    assert ticket["status"] == 200
    assert body["client_secret"]["value"] == "[redacted client secret]"
    if mode == "malformed":
        body["client_secret"] = {"value": {}, "expires_at": []}

    calls = []
    def respond(request):
        assert (request.method, request.url.host, request.url.path) == (
            "POST", "127.0.0.1", "/v1/realtime/sessions")
        assert json.loads(request.content) == package["request"]
        calls.append(request.url.path)
        return transport.Response(200, json=body, headers={
            "Content-Type": "application/json", "x-request-id": ticket["request_id"]})

    options = {} if mode == "default" else {"_strict_response_validation": True}
    with openai.OpenAI(api_key="local-replay", base_url="http://127.0.0.1:1/v1",
                       max_retries=0, http_client=transport.Client(
                           transport=transport.MockTransport(respond)), **options) as sdk:
        try:
            reply = sdk.beta.realtime.sessions.create(**package["request"])
        except openai.APIResponseValidationError as exc:
            assert mode == "malformed"
            errors = exc.__cause__.errors()
            fields = sorted(".".join(map(str, row["loc"])) for row in errors)
            assert fields == ["client_secret.expires_at", "client_secret.value"]
            result = {"accepted": False, "error": type(exc).__name__, "fields": fields}
        else:
            assert mode != "malformed"
            parsed = reply.model_dump(exclude_unset=True)
            assert all(key in parsed and parsed[key] == value for key, value in body.items())
            assert parsed["modalities"] == parsed["output_modalities"] == ["text"]
            assert parsed["max_output_tokens"] == parsed["max_response_output_tokens"] == 64
            assert parsed["input_audio_transcription"] is None
            assert "transcription" not in parsed["audio"]["input"]
            result = {"accepted": True, "resource": type(reply).__name__,
                      "fields_preserved": sorted(body)}
    assert len(calls) == 1
    return {"role": role, "mode": mode, "source_wire_sha256": ticket["wire_sha256"], **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="?", type=Path,
                        default=Path(__file__).with_name("managed-qualification.json"))
    raw = parser.parse_args().evidence.read_bytes()
    report = json.loads(raw)
    assert report["status"] == "PASS" and report["model_starts"] == report["realtime_sessions"] == 2
    assert set(report["packages"]) == {"primary", "fallback"}
    # The supported 2.x and 3.x clients use different HTTP transport packages.
    module = openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0]
    assert module in {"httpx", "httpx2"}
    transport = importlib.import_module(module)
    cases = [check(role, report["packages"][role], mode, transport)
             for role in ("primary", "fallback")
             for mode in ("default", "strict", "malformed")]
    print(json.dumps({"sdk": openai.__version__, "http_library": module,
                      "http_version": transport.__version__, "cases": cases,
                      "managed_evidence_sha256": hashlib.sha256(raw).hexdigest()}))


if __name__ == "__main__":
    main()
