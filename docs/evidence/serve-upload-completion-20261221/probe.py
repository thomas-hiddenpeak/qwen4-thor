"""Exercise actual Python sync and async clients against an in-memory transport."""
import asyncio
import base64
import importlib
import json
from pathlib import Path
import sys

import openai
assert sys.argv[1] == "python-" + openai.__version__
http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split(".")[0])
sys.path.insert(0, str(Path.cwd()))
from tools.serve_responses import write_client as writer

data = json.load(sys.stdin)
original, request = data["original"], data["request"]
source = base64.b64decode(data["data"])


async def run(sync):
    class Stream(http.SyncByteStream, http.AsyncByteStream):
        def __iter__(self):
            split = len(source) // 2
            if test == "reversed":
                yield source[split:]
                yield source[:split]
            else:
                yield source[:split]
                if test != "truncated":
                    yield source[split:]
            if test == "late":
                raise http.ReadError("late disconnect")

        async def __aiter__(self):
            for chunk in self:
                yield chunk

        def close(self):
            closed.append(1)

        async def aclose(self):
            self.close()

    def handle(req):
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get_list("idempotency-key"),
                     json.loads(req.content) if req.content else None])
        assert req.url.host == "fixture.invalid"
        status = (409 if test == "conflict" else
                  404 if test == "missing" and len(sent) == 2 else
                  410 if test == "gone" and len(sent) == 2 else 200)
        if status != 200:
            return http.Response(status, json={"error": {"message": "unavailable"}},
                                 headers={"x-should-retry": "true"})
        if len(sent) == 1:
            return http.Response(200, json=row)
        assert req.headers.get("accept-encoding") == "identity"
        return http.Response(200, headers={"content-type": "application/octet-stream",
                                          "content-length": str(len(source))}, stream=Stream())

    transport = (http.Client if sync else http.AsyncClient)(
        transport=http.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key="fixture", base_url="https://fixture.invalid/record/v1", http_client=transport, max_retries=2)

    async def call(name, *args, **opts):
        fn = getattr(writer, name + ("" if sync else "_async"))
        return fn(client, *args, **opts) if sync else await fn(client, *args, **opts)

    out = {}
    try:
        for test, count in data["cases"].items():
            sent, closed = [], []
            row = dict(original)
            if test == "substituted":
                row["file"] = dict(row["file"], id="file_" + "a" * 32)
            if test == "changed":
                row["id"] = "upload_" + "a" * 32
            if test in ("pending", "expired", "cancelled"):
                row["status"] = test
                del row["file"]
            opts = dict(key="create", upload_id=None if test == "identity" else original["id"],
                        capabilities={} if test == "unavailable" else data["caps"])
            verified = None
            try:
                if data["control"]:
                    current = await call("recover_upload_write", request, **opts)
                    verified = await call("verify_file_content", current["file"]["id"],
                                          expected_bytes=current["bytes"], sha256=data["digest"])
                else:
                    verified = await call("verify_completed_upload", request, **opts,
                                          file_id=None if test == "unknown" else original["file"]["id"],
                                          sha256=None if test == "digest" else data["digest"])
                result = "ok"
            except Exception as exc:
                result = type(exc).__name__
            expected = [["POST", "/record/v1/uploads", ["create"], dict(request, q4t_replay_only=True)]]
            if count == 2:
                expected.append(["GET", "/record/v1/files/" + row["file"]["id"] + "/content", [], None])
            assert sent == expected[:count], (test, result, sent)
            if verified is not None:
                content = dict(bytes=len(source), file_id=row["file"]["id"], sha256=data["digest"])
                assert verified == (content if data["control"] else dict(upload=original, content=content))
            out[test] = [result, len(sent), verified is not None, len(closed)]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return out


print(json.dumps({"sync": asyncio.run(run(True)), "async": asyncio.run(run(False))}))
