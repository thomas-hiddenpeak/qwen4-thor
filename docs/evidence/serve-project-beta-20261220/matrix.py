"""Offline Python SDK replay for the two-turn source example. Run from root."""
import json
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup




def exercise(directory, code, beta=False, query=False):
    module = lookup
    targets = []
    record = RecordedResponses()
    sends = []
    events = []
    posts = {}
    reads = []

    def handle(request):
        sends.append(request.method)
        if request.url.path == "/v1/redirect":
            return httpx.Response(400, json={"error": {"message": "extra request"}})
        if query:
            return httpx.Response(400, json={"error": {"message": "extra query"}})
        assert request.url.query == (b"beta=true" if beta else b"")
        assert request.headers["x-stainless-retry-count"] == "0"
        assert "OpenAI-Beta" not in request.headers
        targets.append(request.url.raw_path.decode())
        if request.method == "GET":
            rid = request.url.path.removeprefix("/v1/responses/")
            assert rid in (record.call["id"], record.answer["id"])
            if rid == record.answer["id"] and "answer-get" not in events:
                events.append("answer-get")
                return httpx.Response(code, headers={"Location": "/v1/redirect"})
            return httpx.Response(200, json=record.retrieve(rid))
        assert request.method == "POST" and request.url.path == "/v1/responses"
        key = request.headers["Idempotency-Key"]
        body = json.loads(request.content)
        assert "beta" not in body and "betas" not in body
        turn = "answer" if body["stream"] else "call"
        replay = body.get("q4t_replay_only")
        if replay:
            assert (key, body) == (posts[turn][0], dict(posts[turn][1], q4t_replay_only=True))
        else:
            assert replay is None and turn not in posts
            posts[turn] = (key, body)
        label = turn + ("-lookup" if replay else "-create")
        if label not in events:
            events.append(label)
            return httpx.Response(code, headers={"Location": "/v1/redirect"})
        assert replay is True
        record.pending = "queued" if turn == "call" else None
        data = record.create(extra_body=body, extra_headers={"Idempotency-Key": key},
                             stream=body["stream"])
        if not body["stream"]:
            record.pending = None
            return httpx.Response(200, json=data)
        with data as stream:
            payload = "".join(f"event: {row['type']}\r\ndata: {json.dumps(row)}\r\n\r\n"
                              for row in list(stream)[:5])
        return httpx.Response(200, content=payload.encode(),
                              headers={"Content-Type": "text/event-stream"})

    def read(*args, **kwargs):
        reads.append(True)
        return original(*args, **kwargs)

    original = module._read_revision
    root = directory / "operation"
    with httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True,
                      trust_env=False) as http, patch.object(module, "_read_revision", read):
        api = openai.OpenAI(api_key=record.api_key, base_url=record.base_url,
                            http_client=http, max_retries=2,
                            default_query={"beta": "true"} if query else {})
        errors = []
        for step in range(2 if query else 9):
            instance = module.ResponsesReleaseLookup(root, api, beta=beta, **record.options)
            if query and step and module is lookup:
                assert not root.exists()
                # Resume an existing intent without sending either POST.
                module._begin(root, instance._expected("a" * 32))
            try:
                result = (instance.resume if step else instance.start)(capabilities=record.caps)
            except openai.APIStatusError as exc:
                errors.append(exc.status_code)
            except module.responses.ResponsePending as exc:
                assert exc.response_id == record.call["id"]
                errors.append("pending")
            except module.responses.ResponseStreamProtocolError as exc:
                if query:
                    assert "Unexpected SDK query" in str(exc)
                else:
                    assert (root / "answer-id").is_file()
                errors.append("query" if query else "cut")
            else:
                assert result["publication_revision"] == 792
                assert result["response_id"] == record.answer["id"]
                assert result["previous_response_id"] == record.call["id"]
                errors.append("proof")
            assert http.follow_redirects is True and api.max_retries == 2
        assert len(reads) == (0 if query else 1)
        if not query:
            assert events == ["call-create", "call-lookup", "answer-create",
                              "answer-lookup", "answer-get"]
        return dict(sends=sends, outcomes=errors, reads=len(reads), targets=targets,
                    named=bool(getattr(getattr(api, "beta", None), "responses", None)))


def main():
    rows = []
    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline only")):
        for beta in (False, True):
            for case in ("307", "308", "query"):
                with tempfile.TemporaryDirectory(dir=ROOT / ".q4t-work") as temp:
                    data = exercise(Path(temp), 308 if case == "308" else 307, beta, case == "query")
                    rows.append(dict(beta=beta, case=case, **data))
    print(json.dumps(dict(version=openai.__version__, rows=rows)))


if __name__ == "__main__":
    main()
