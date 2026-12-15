"""Replay the registered pair's wire and mutated copies through the six SDK transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
REGISTERED = HERE.parent / "serve-runtime-safety-release-20261215/registration"
TRANSPORT = HERE.parent / "serve-responses-probability-reader-20261215"
STREAM = runpy.run_path(str(REGISTERED / "mkv_stream_matrix.py"))
VERSIONS = STREAM["VERSIONS"]


def variants(source):
    yield "original", source
    # A valid nonzero split exercises both bounds exactly.
    split = deepcopy(source)
    cost = split["usage"]
    cost["input_tokens_details"].update(cached_tokens=2, cache_write_tokens=cost["input_tokens"] - 2)
    cost["output_tokens_details"]["reasoning_tokens"] = cost["output_tokens"]
    yield "split", split
    for label, path, value in (
        ("absent", "", ...), ("null", "", None), ("array", "", []),
        ("total", "total_tokens", cost["total_tokens"] + 1),
        ("no-total", "total_tokens", ...),
        ("no-in", "input_tokens", ...), ("no-out", "output_tokens", ...),
        ("no-input-details", "input_tokens_details", ...),
        ("null-output-details", "output_tokens_details", None),
        ("no-read", "input_tokens_details.cached_tokens", ...),
        ("no-write", "input_tokens_details.cache_write_tokens", ...),
        ("no-reasoning", "output_tokens_details.reasoning_tokens", ...),
        ("read", "input_tokens_details.cached_tokens", cost["input_tokens"] + 1),
        ("write", "input_tokens_details.cache_write_tokens", cost["input_tokens"] + 1),
        ("overlap", "input_tokens_details.cache_write_tokens", cost["input_tokens"] - 1),
        ("negative", "input_tokens_details.cache_write_tokens", -1),
        ("null-read", "input_tokens_details.cached_tokens", None),
        ("fraction", "output_tokens_details.reasoning_tokens", 0.5),
        ("negative-reasoning", "output_tokens_details.reasoning_tokens", -1),
        ("reasoning", "output_tokens_details.reasoning_tokens", cost["output_tokens"] + 1),
    ):
        body = deepcopy(split if label == "overlap" else source)
        parts = ["usage"] + (path.split(".") if path else [])
        obj = body
        for key in parts[:-1]:
            obj = obj[key]
        if value is ...:
            del obj[parts[-1]]
        else:
            obj[parts[-1]] = value
        yield label, body


def cases():
    originals, _ = STREAM["cases"]()
    rows = {}
    for role in ("primary", "fallback"):
        item = originals[role + "/complete"]
        body = json.loads(item["stored"])
        assert body["usage"]["total_tokens"] == 998
        raw = item["stream"]
        last = raw.split("\r\n\r\n")[-2]
        head, sep, data = last.partition("data: ")
        terminal = json.loads(data)
        assert terminal["response"]["usage"] == body["usage"]
        end = terminal["sequence_number"]
        assert end == 19 and item["id"] == body["id"]
        prefix = raw[:-(len(last) + 4)]
        for label, changed in variants(body):
            event = deepcopy(terminal)
            if "usage" in changed:
                event["response"]["usage"] = changed["usage"]
            else:
                del event["response"]["usage"]
            frame = last if label == "original" else head + sep + json.dumps(event)
            full = prefix + frame + "\r\n\r\n"
            if label == "original":
                assert full == raw
            for channel, mode, start, stream in (
                ("get", "direct", None, ""), ("sse", "stream", None, full),
                ("suffix", "stream", end - 1, frame + "\r\n\r\n"),
                ("recover", "lookup", None, prefix),
            ):
                rows["/".join((role, channel, label))] = dict(
                    valid=label in ("original", "split"), id=item["id"], request=item["request"],
                    mode=mode, start=start, stream=stream, include=[], types=["message"],
                    answer=body["output"][0]["content"][0]["text"],
                    raw=item["stored"] if label == "original" else json.dumps(changed))
    return rows


def dispatch_cases():
    rows = {}
    with tarfile.open(REGISTERED / "managed.http.tar.gz") as archive:
        for role in ("primary", "fallback"):
            raw = archive.extractfile(role + "/client/http.json.gz").read()
            row = json.loads(gzip.decompress(raw))["dispatch"]
            body = json.loads(row["body"])
            assert row["method"] == "POST" and row["path"] == "/v1/responses"
            assert body["output"][-1]["name"] == "read_project_record"
            kinds = [v["type"] for v in body["output"]]
            assert kinds == ["program", "function_call"]
            for label, changed in variants(body):
                rows[role + "/dispatch/" + label] = dict(
                    valid=label in ("original", "split"), id=body["id"], request=row["request"],
                    mode="create", start=None, include=[], types=kinds, answer=None,
                    raw=row["body"] if label == "original" else json.dumps(changed))
    return rows


def capture(plan, source, rows):
    wire = json.dumps(rows).encode()

    def check(label):
        family, version = label.split("-")
        sdk = plan["sdks"][label]
        args = ([sdk, "-IBWignore", TRANSPORT / "read.py", source] if family == "python"
                else [plan["node"], TRANSPORT / "read.mjs", source, sdk, version])
        result = json.loads(subprocess.check_output(args, input=wire, timeout=90))
        assert result["sdk"] == label and result["result"].keys() == rows.keys()
        return label, result["result"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(pool.map(check, sorted(VERSIONS)))
    hashes = {name: sha256((source / name).read_bytes()).hexdigest()
              for name in ("stream_client.py", "stream_client.mjs")}
    return dict(input_sha256=sha256(wire).hexdigest(), readers=hashes, results=results)


if __name__ == "__main__":
    plan_path, source, output = map(Path, sys.argv[1:4])
    rows = {"dispatch": dispatch_cases, "media": cases}[sys.argv[4]]()
    result = capture(json.loads(plan_path.read_bytes()), source.resolve(), rows)
    with output.open("x") as dest:
        dest.write(json.dumps(result, separators=(",", ":")) + "\n")
    for label, rows in result["results"].items():
        print(label, len(rows), "received", sum(ok for ok, _ in rows.values()))
