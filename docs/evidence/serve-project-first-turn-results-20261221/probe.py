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
    path = case.split("/")[0]
    rec = RecordedResponses()
    if fault['typed']:
        rec.structured()
    methods, sent = [], {}
    failed = False

    def first_turn():
        return rec.call if failed else dict(rec.call, output=fault['items'])

    def handle(req):
        assert req.url.host == 'q4t.invalid' and req.url.query == (b'beta=true' if beta else b'')
        assert req.headers['x-stainless-retry-count'] == '0'
        if req.method == 'GET':
            assert req.url.path == '/v1/responses/'+rec.call['id'] and not req.content
            assert 'Idempotency-Key' not in req.headers
            methods.append('get')
            return httpx.Response(200, json=first_turn())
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
            if path == 'lost' and len(methods)==1:
                raise httpx.ReadError("lost", request=req)
            if path == 'poll' and len(methods)==1:
                return httpx.Response(200, json=rec.progress(data,'in_progress'))
            return httpx.Response(200, json=first_turn())
        assert body['previous_response_id'] == rec.call['id']
        if fault['typed']:
            assert body['tools'][0]['output_schema'] == body['text']['format']['schema']
        else:
            assert 'text' not in body
        output, = body["input"]
        assert output["call_id"] == rec.call["output"][0]["call_id"]
        assert json.loads(output["output"]) == dict(publication_revision=792)
        with data as rows:
            frames = [f"event: {r['type']}\r\ndata: {json.dumps(r)}\r\n\r\n" for r in rows]
        assert len(frames) == 9
        raw = "".join(frames)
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
            job = lookup.ResponsesReleaseLookup(directory, api, beta=beta, structured=fault['typed'], **rec.options)
            if asynchronous:
                return await getattr(job, action + "_async")(capabilities=rec.caps)
            return getattr(job, action)(capabilities=rec.caps)

        stages = []
        async def attempt(action):
            try:
                answer = await invoke(action)
            except Exception as err:
                stages.append(lookup.release_lookup_error_code(err) or type(err).__name__)
            else:
                assert answer['response_id'] == rec.answer['id'] and answer['publication_revision'] == 792
                assert answer['call_id'] == rec.call['output'][0]['call_id']
                stages.append('completed')
            return stages[-1]

        await attempt('start')
        if path != 'direct':
            await attempt('resume')
        state = sorted(p.name for p in directory.iterdir())
        first_reads = reads.call_count
        failed = True
        await attempt('resume')
        await attempt('resume')
        return dict(stages=stages,methods=methods,state=state,first_reads=first_reads,reads=reads.call_count)


async def main():
    cases = json.load(sys.stdin)["cases"]
    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline")):
        groups = {f"{mode}/{route}": {k: await run(mode == "async", route == "beta", k, fault)
                                     for k, fault in cases.items()}
                  for mode in ("sync", "async") for route in ("ordinary", "beta")}
    print(json.dumps(dict(tag="python-" + openai.__version__, groups=groups)))


if __name__ == "__main__":
    asyncio.run(main())
