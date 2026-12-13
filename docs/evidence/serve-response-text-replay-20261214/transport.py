"""Check real SDK GETs against local SSE, then a separate JSON lookup when requested."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_responses.stream_client import (
    ResponseStreamCursor, ResponseStreamProtocolError, read_response_terminal)


def read(rows, version):
    import openai
    if version.startswith("3."):
        import httpx2 as httpx
    else:
        import httpx
    assert openai.__version__ == version

    def dispatch(request):
        assert request.url.host == "q4t.invalid" and request.method == "GET"
        assert request.url.path == "/v1/responses/" + row["id"]
        stream = request.url.params.get("stream") == "true"
        start = row["start"]
        assert request.url.params.get("starting_after") == (str(start) if stream and start is not None else None)
        calls.append(stream)
        return httpx.Response(200, content=row["wire" if stream else "lookup"].encode(),
                              headers={"content-type": "text/event-stream" if stream else "application/json"})

    result = {}
    with openai.OpenAI(api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
        for name, row in rows.items():
            cursor = ResponseStreamCursor(row["id"], row["start"])
            calls = []
            opts = {} if row["start"] is None else dict(starting_after=row["start"])
            try:
                with client.responses.retrieve(row["id"], stream=True, **opts) as events:
                    item = read_response_terminal(events, cursor=cursor, request=dict(extra_body=row["request"]),
                                                  retrieve_stored=client.responses.retrieve)
                assert item.id == row["id"] and item.status == "completed" and row["valid"], name
                part = item.output[0].content[0]
                assert getattr(part, row["field"]) == row["text"]
                result[name] = True
            except ResponseStreamProtocolError as error:
                assert error.response_id == row["id"] and not row["valid"], (name, error)
                result[name] = False
            assert cursor.sequence_number == row["checkpoint"], (name, cursor.sequence_number)
            assert calls == ([True, False] if row["lookup"] else [True]), (name, calls)
    return result


def run(plan, rows):
    def check(entry):
        label, location = entry
        language, version = label.split("-")
        cmd = ([location, "-IB", __file__, version] if language == "python"
               else [plan["node"], HERE / "transport.mjs", location, version])
        verdicts = json.loads(subprocess.check_output(cmd, timeout=60, input=json.dumps(rows).encode()))
        assert verdicts == {k: v["valid"] for k, v in rows.items()}
        return label, verdicts
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(check, plan["sdks"].items()))


if __name__ == "__main__":
    print(json.dumps(read(json.load(sys.stdin), sys.argv[1])))
