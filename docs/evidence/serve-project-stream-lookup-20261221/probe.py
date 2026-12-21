"""Exercise sync and async clients on the real local release read, without sockets."""
import asyncio
from contextlib import AsyncExitStack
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

sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


async def run(asynchronous, beta, case, fault):
    cut, kind = case.split("/")
    rec = RecordedResponses()
    rec.structured()
    methods, sent = [], {}

    def handle(req):
        assert req.url.host == "q4t.invalid" and req.url.query == (b"beta=true" if beta else b"")
        assert req.headers["x-stainless-retry-count"] == "0"
        if req.method == "GET":
            assert req.url.path == "/v1/responses/" + rec.answer["id"]
            methods.append("get")
            return httpx.Response(200, json=rec.answer)
        assert req.method == "POST" and req.url.path == "/v1/responses"
        body = json.loads(req.content)
        key = req.headers["Idempotency-Key"]
        if body.get("q4t_replay_only"):
            assert body == dict(sent[key], q4t_replay_only=True)
            methods.append("lookup")
        else:
            assert key not in sent
            sent[key] = body
            methods.append(body["metadata"]["turn"])
        data = rec.create(extra_body=body, extra_headers={"Idempotency-Key": key}, stream=body["stream"])
        if not body["stream"]:
            return httpx.Response(200, json=data)
        assert body["tools"][0]["output_schema"] == body["text"]["format"]["schema"]
        output, = body["input"]
        assert output["call_id"] == rec.call["output"][0]["call_id"]
        assert json.loads(output["output"]) == dict(publication_revision=792)
        with data as rows:
            frames = [f"event: {r['type']}\r\ndata: {json.dumps(r)}\r\n\r\n" for r in rows]
        assert len(frames) == 9
        if methods[-1] == "lookup":
            raw = "".join(frames)
        elif kind == "http":
            return httpx.Response(409, json=dict(error=dict(message="conflict", code="lookup_refused")))
        elif kind == "lost":
            raise httpx.ReadError("fixture", request=req)
        else:
            raw = "".join(frames[:int(cut)]) + fault
        return httpx.Response(200, content=raw.encode(), headers={"content-type": "text/event-stream"})

    async with AsyncExitStack() as pool:
        parent = pool.enter_context(tempfile.TemporaryDirectory(dir=".q4t-work"))
        directory = Path(parent) / "operation"
        options = dict(transport=httpx.MockTransport(handle), trust_env=False)
        if asynchronous:
            http = await pool.enter_async_context(httpx.AsyncClient(**options))
            sdk = openai.AsyncOpenAI
        else:
            http = pool.enter_context(httpx.Client(**options))
            sdk = openai.OpenAI
        api = sdk(api_key=rec.api_key, base_url=rec.base_url, http_client=http, max_retries=2)
        reads = pool.enter_context(patch.object(lookup, "_read_revision", wraps=lookup._read_revision))

        async def invoke(action="resume"):
            job = lookup.ResponsesReleaseLookup(directory, api, beta=beta, structured=True, **rec.options)
            if asynchronous:
                return await getattr(job, action + "_async")(capabilities=rec.caps)
            return getattr(job, action)(capabilities=rec.caps)

        try:
            answer = await invoke("start")
            first = "completed"
        except Exception as e:
            first = lookup.release_lookup_error_code(e) or type(e).__name__
            if first == "lookup_remote":
                assert e.code == "lookup_refused" and str(e) == "private notice"
            if kind == "http":
                assert isinstance(e, openai.APIStatusError) and e.status_code == 409 and e.code == "lookup_refused"
            if kind == "lost":
                assert isinstance(e, openai.APIConnectionError)
        assert methods == ["call", "answer"] and reads.call_count == 1
        saved = (directory / "result").read_bytes()
        final = (directory / "final").exists()
        known = (directory / "answer-id").exists()
        assert final == (kind == "clean") and known == (cut != "0")
        if not final:
            answer = await invoke()
        assert await invoke() == answer
        assert answer["response_id"] == rec.answer["id"] and answer["publication_revision"] == 792
        assert reads.call_count == 1 and (directory / "result").read_bytes() == saved
        assert methods == ["call", "answer"] + ([] if final else ["get" if known else "lookup"])
        return dict(first=first, known=known, final=final, methods=methods, revision=792, reads=reads.call_count)


async def main():
    cases = json.load(sys.stdin)["cases"]
    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline")):
        groups = {f"{mode}/{route}": {k: await run(mode == "async", route == "beta", k, fault)
                                     for k, fault in cases.items()}
                  for mode in ("sync", "async") for route in ("ordinary", "beta")}
    print(json.dumps(dict(tag="python-" + openai.__version__, groups=groups)))


if __name__ == "__main__":
    asyncio.run(main())
