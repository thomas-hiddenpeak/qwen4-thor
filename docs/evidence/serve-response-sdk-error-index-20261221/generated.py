"""Compare the generated Python methods with an explicit generic beta path."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

source = Path(sys.argv[1]) / "tools/serve_responses"
sys.path.insert(0, str(source))
from write_client import single_write_client


async def read(sync):
    result = {}
    sent = []

    def transport(request):
        assert request.url.host == "q4t.invalid"
        sent.append([request.method, request.url.raw_path.decode(), request.headers["x-stainless-retry-count"]])
        return httpx.Response(400, json={"error": {"code": "invalid_request", "message": "fixture"}})

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(transport), trust_env=False, follow_redirects=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key="fixture", base_url="https://q4t.invalid/v1", http_client=http)
    original = client.responses.delete

    async def attempt(method, streaming, args, kwargs):
        sent.clear()
        try:
            reply = method(*args, **kwargs)
            if streaming:
                if sync:
                    with reply:
                        raise AssertionError("unexpected success")
                else:
                    async with reply:
                        raise AssertionError("unexpected success")
            elif not sync:
                await reply
        except (ValueError, openai.BadRequestError) as exc:
            result = "consumed" if "already used" in str(exc) else type(exc).__name__
            return [result, sent.copy()]
        raise AssertionError("unexpected success")

    async def generic(c):
        return await attempt(c.delete, False, ["/responses/resp_test?beta=true"], {"cast_to": object})

    try:
        for variant in ("direct", "raw", "streaming", "root_raw", "root_streaming"):
            for name in ("delete", "cancel"):
                for label, rid in (("query", "resp_test?beta=true"), ("empty", ""),
                                   ("valid", "resp_test"), ("upper", "resp_" + "a"*123)):
                    once = single_write_client(client)
                    resource = once.responses
                    if variant != "direct":
                        attr = "with_" + variant.removeprefix("root_") + "_response"
                        resource = (getattr(once, attr).responses if variant.startswith("root_")
                                    else getattr(resource, attr))
                    args, kwargs = ([], {"response_id": rid}) if label in ("empty", "upper") else ([rid], {})
                    first = await attempt(getattr(resource, name), "streaming" in variant, args, kwargs)
                    result["/".join([variant, name, label])] = [first, await generic(once)]
        result["generic"] = await generic(single_write_client(client))
        assert client.responses.delete == original
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


print(json.dumps(dict(version=openai.__version__, source=sha256((source/"write_client.py").read_bytes()).hexdigest(),
                      sync=asyncio.run(read(True)), asynchronous=asyncio.run(read(False)))))
