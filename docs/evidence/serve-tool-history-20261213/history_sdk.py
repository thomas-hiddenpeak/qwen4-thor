"""Read archived history pages through a strict official Python SDK."""
import asyncio
from importlib import import_module
import inspect
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl

import openai
from openai.pagination import AsyncConversationCursorPage, AsyncCursorPage, SyncConversationCursorPage, SyncCursorPage

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.program_client import ProgramConversationItem, ProgramResponseItem

httpx = import_module(openai.DefaultHttpxClient.__base__.__module__)
SETTINGS = dict(base_url="https://fixture.invalid/v1", api_key="offline", max_retries=0, _strict_response_validation=True)


def check_item(item, raw):
    assert item.to_dict() == raw
    if "async" in raw:
        assert item.async_ is raw["async"]
    if item.type == "tool_search_output":
        for namespace in item.tools:
            if namespace.type == "namespace":
                for child in namespace.tools:
                    assert child.defer_loading is child.to_dict().get("defer_loading")
                    if child.type == "function":
                        assert child.output_schema == child.to_dict().get("output_schema")


def transport(row, split, calls):
    def reply(req):
        pages = row["split"] if split else [row["wire"]]
        index = len(calls)
        query = {k: str(v) for k, v in row["query"].items()}
        if split:
            query["limit"] = "2"
        if index:
            query["after"] = json.loads(pages[index - 1])["last_id"]
        assert index < len(pages) and req.method == "GET" and req.url.path == row["path"] and not req.content
        assert dict(parse_qsl(req.url.query.decode())) == query
        calls.append(req.url.path)
        return httpx.Response(200, content=pages[index].encode(), headers={"Content-Type": "application/json"})
    return httpx.MockTransport(reply)


def request(client, row, split):
    api = client.conversations.items if row["conversation"] else client.responses.input_items
    return api.with_raw_response.list(row["id"], **(row["query"] | ({"limit": 2} if split else {})))


def check_page(page, wire):
    raw = json.loads(wire)
    assert page.to_dict() == raw and page.has_next_page() == raw["has_more"]
    for item, data in zip(page.data, raw["data"], strict=True):
        check_item(item, data)


def plain(row):
    calls = []
    with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=transport(row, False, calls))) as client:
        api = client.conversations.items if row["conversation"] else client.responses.input_items
        try:
            page = api.list(row["id"], **row["query"])
        except openai.APIResponseValidationError:
            result = "rejected"
        else:
            assert page.to_dict() == json.loads(row["wire"])
            missing = any("async" in i.to_dict() and not hasattr(i, "async_") for i in page.data)
            result = "async_attribute_missing" if missing else "read"
    assert len(calls) == 1
    return result


async def run(rows):
    counts = dict(sync=0, asynchronous=0, sync_cursor=0, async_cursor=0)
    for row in rows:
        for split in (False, True):
            wires = row["split"] if split else [row["wire"]]
            calls = []
            with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=transport(row, split, calls))) as client:
                typ = SyncConversationCursorPage[ProgramConversationItem] if row["conversation"] else SyncCursorPage[ProgramResponseItem]
                page = request(client, row, split).parse(to=typ)
                for i, wire in enumerate(wires):
                    if i:
                        page = page.get_next_page()
                    check_page(page, wire)
            assert len(calls) == len(wires)
            counts["sync_cursor" if split else "sync"] += len(calls)
            calls = []
            async with openai.AsyncOpenAI(**SETTINGS, http_client=httpx.AsyncClient(transport=transport(row, split, calls))) as client:
                typ = AsyncConversationCursorPage[ProgramConversationItem] if row["conversation"] else AsyncCursorPage[ProgramResponseItem]
                raw = await request(client, row, split)
                page = raw.parse(to=typ)
                if inspect.isawaitable(page):
                    page = await page
                for i, wire in enumerate(wires):
                    if i:
                        page = await page.get_next_page()
                    check_page(page, wire)
            assert len(calls) == len(wires)
            counts["async_cursor" if split else "asynchronous"] += len(calls)
    return dict(version=openai.__version__, counts=counts, native={r["name"]: plain(r) for r in rows})


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run(json.load(sys.stdin)))))
