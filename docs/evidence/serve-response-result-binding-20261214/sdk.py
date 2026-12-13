"""Run the installed SDK matrix against the retained, unmodified HTTP bodies."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_responses.stream_client import read_response_resource, read_response_terminal


def cases():
    requests, raw = [json.loads(gzip.decompress((HERE / (n + ".json.gz")).read_bytes()))
                     for n in ("requests", "http")]
    return {key: dict(body=json.loads(requests[key]), wire=raw[key])
            for key in ("call", "omitted", "nullable")}


def python_sdk(rows, version):
    import openai
    if version.startswith("3."):
        import httpx2 as httpx
    else:
        import httpx
    assert openai.__version__ == version
    seen = []

    def dispatch(request):
        assert request.method == "POST" and str(request.url) == "https://q4t.invalid/v1/responses"
        assert json.loads(request.content) == body
        seen.append(key)
        media = "text/event-stream" if body["stream"] else "application/json"
        return httpx.Response(200, content=row["wire"].encode(), headers={"content-type": media})

    result = {}
    with openai.OpenAI(api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
        for key, row in rows.items():
            body = row["body"]
            value = sdk.responses.create(**body)
            if body["stream"]:
                with value:
                    response = read_response_terminal(value, request=body)
            else:
                response = read_response_resource(value, request=body)
            assert response.status == "completed"
            item, = response.output
            result[key] = item.call_id if item.type == "function_call" else json.loads(item.content[0].text)
    assert seen == list(rows)
    return result


def run(plan):
    rows = cases()

    def check(pair):
        sdk, directory = pair
        language, version = sdk.split("-")
        cmd = ([directory, "-IB", __file__, "--python", version] if language == "python"
               else [plan["node"], HERE / "sdk.mjs", directory, version])
        result = json.loads(subprocess.check_output(cmd, timeout=60, input=json.dumps(rows).encode()))
        return sdk, result

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(check, plan["sdks"].items()))


if __name__ == "__main__":
    if sys.argv[1] == "--python":
        summary = python_sdk(json.load(sys.stdin), sys.argv[2])
    else:
        summary = run(json.loads(Path(sys.argv[1]).read_bytes()))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
