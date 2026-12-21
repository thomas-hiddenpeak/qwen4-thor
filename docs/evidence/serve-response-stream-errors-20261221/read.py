"""Exercise Python sync and async streaming over an in-memory transport."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / "tools/serve_responses"))
import stream_client as reader

rows = json.load(sys.stdin)


async def run(sync):
    results = {}

    class Source(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            data = row["wire"].encode()
            yield data[:19]
            yield data[19:]
            if row["drop"]:
                raise loss

        async def __aiter__(self):
            for chunk in self:
                yield chunk

        def close(self):
            closed.append(True)

        async def aclose(self):
            self.close()

    def get(req):
        assert req.url.host == "q4t.invalid"
        if row.get("lookup"):
            assert req.method == "POST" and req.url.path == "/v1/responses"
            assert json.loads(req.content) == dict(body, q4t_replay_only=True)
            assert req.headers.get("idempotency-key") == "original-key"
            query = {}
        else:
            assert req.method == "GET" and not req.content
            assert req.url.path == "/v1/responses/" + rid
            query = {"stream":"true"}
        if row["prefix"]:
            query["starting_after"] = "1"
        if row["beta"]:
            query["beta"] = "true"
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        assert not reads and req.headers["x-stainless-retry-count"] == "0"
        reads.append(req.url.raw_path.decode())
        return httpx.Response(200, stream=Source(), headers={"content-type":"text/event-stream"})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(get),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url="https://q4t.invalid/v1",api_key="fixture",http_client=transport,max_retries=2)
    try:
        for name, row in rows.items():
            rid, body = row["rid"], row["body"]
            cursor = reader.ResponseStreamCursor(rid)
            reads, closed = [], []
            loss = httpx.ReadError("intentional stream loss")
            if row["prefix"]:
                try:
                    reader.read_response_terminal(row["prefix"], request=body, cursor=cursor)
                except reader.ResponseStreamProtocolError as exc:
                    assert "before a terminal" in str(exc) and cursor.sequence_number == 1
                else:
                    raise AssertionError("unexpected terminal")
            try:
                if row.get("lookup"):
                    read = reader.recover_stored_response if sync else reader.recover_stored_response_async
                    value = read(sdk, body, key="original-key", response_id=rid if row.get("known") else None,
                                 capabilities=row["capabilities"], beta=row["beta"])
                else:
                    read = reader.resume_stored_response if sync else reader.resume_stored_response_async
                    value = read(sdk, body, cursor=cursor, beta=row["beta"])
                if not sync:
                    value = await value
            except reader.ResponseStreamError as exc:
                info = [type(exc).__name__, exc.code, str(exc), exc.param, exc.sequence_number, exc.response_id]
            except reader.ResponseStreamProtocolError as exc:
                info = [type(exc).__name__, str(exc), exc.response_id]
            except (httpx.ReadError, openai.APIConnectionError) as exc:
                assert exc is loss or exc.__cause__ is loss
                info = ["lost", type(exc).__name__]
            except openai.APIError as exc:
                assert "duplicate_diagnostic/" in name or "legacy_nested/" in name or name.count("/")==2
                info = [type(exc).__name__, exc.code, str(exc), exc.param, None, None]
            else:
                assert value.id == rid
                calls = reader.response_client_calls(value, request=body)
                info = [value.status, [c.call_id for c in calls], getattr(value.error,"code",None),
                        getattr(value.error,"type",None), getattr(value.incomplete_details,"reason",None)]
            assert len(reads) == 1 and cursor.response_id == rid
            position = [None,None] if row.get("lookup") else [cursor.sequence_number,cursor.terminal]
            results[name] = [reads[0], info, *position, len(closed)]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag="python-"+openai.__version__, sync=asyncio.run(run(True)), asynchronous=asyncio.run(run(False)))))
