"""Check both sealed SSE captures and the response readers shipped with each role."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mkv_error_matrix import read, sample
from managed_mkv import check_http

VERSIONS = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
            "node-6.34.0", "node-7.47.0"}
RESULT = HERE / "mkv-stream-sdks.json"


def digest(raw):
    return sha256(raw).hexdigest()


def cases():
    templates, captures = sample()
    rows, expected = {}, {}
    for role, capture in captures.items():
        bodies, receipt = capture["bodies"], capture["receipt"]
        check_http(bodies, receipt)
        body = json.loads(json.dumps(templates["foreign_type"]))
        body["input"][0]["content"][0] = dict(type="input_file", file_id=receipt["file"])
        body.update(stream=True, stream_options=dict(include_obfuscation=False))
        raw = bodies["live"]
        frames = raw.split("\r\n\r\n")
        assert frames[-1] == "" and frames[-2].startswith("event: response.completed\r\n")
        assert frames[6].startswith("event: response.output_text.delta\r\n")
        assert raw.count('"delta":"start"') == 1
        partial = "\r\n\r\n".join(frames[:-2] + [""])
        altered = raw.replace('"delta":"start"', '"delta":"wrong"', 1)
        gap = "\r\n\r\n".join(frames[:6] + frames[7:])
        stored = json.loads(bodies["stored"])
        usage = stored["usage"]
        message, = stored["output"]
        content, = message["content"]
        assert json.loads(content["text"]) == {"start": "red", "end": "blue"}
        success = dict(id=receipt["response"], status="completed", text=content["text"],
                       inputs=usage["input_tokens"], outputs=usage["output_tokens"],
                       total=usage["total_tokens"])
        for label, stream in (("complete", raw), ("partial", partial), ("recover", partial),
                              ("modified", altered), ("gap", gap)):
            name = role + "/" + label
            rows[name] = dict(request=body, stream=stream, stored=bodies["stored"],
                              id=receipt["response"], recover=label == "recover")
            # Unverified output stays replayable. Only the full SSE may move the
            # checkpoint past the two initial lifecycle events.
            expected[name] = dict(bound=receipt["response"],
                                  position=receipt["events"] - 1 if label == "complete" else 1,
                                  calls=["POST", "GET"] if label == "recover" else ["POST"])
            if label in ("complete", "recover"):
                expected[name].update(success)
    return rows, expected


def reader_files():
    packages = read(HERE / "packages.json")
    assert set(packages) == {"primary", "fallback"}
    pins = {}
    for label, extension in (("python", "py"), ("node", "mjs")):
        name = "tools/serve_responses/stream_client." + extension
        values = {pkg["client_files"][name] for pkg in packages.values()}
        assert len(values) == 1
        pins[label] = dict(name=name, sha256=values.pop())
    return pins


def check(result):
    rows, expected = cases()
    assert result["input"] == digest(json.dumps(rows, sort_keys=True).encode())
    assert result["readers"] == reader_files() and set(result["sdks"]) == VERSIONS
    count = 0
    for label, tests in result["sdks"].items():
        family, version = label.split("-")
        assert version == tests["version"] and tests["cases"].keys() == rows.keys()
        modes = {"node"} if family == "node" else {"sync", "asynchronous"}
        for name, modes_seen in tests["cases"].items():
            assert modes_seen.keys() == modes
            for mode, actual in modes_seen.items():
                assert actual == expected[name], (label, name, mode, actual, expected[name])
                count += 1
    assert count == 100


def capture(plan):
    rows, _ = cases()
    pins = reader_files()
    # Verify both packages, then run the identical reader bytes only once per SDK.
    for pkg in read(HERE / "packages.json").values():
        package = Path(pkg["package"])
        assert digest((package / "manifest.json").read_bytes()) == pkg["manifest_sha256"]
        for info in pins.values():
            path = package / "engine/clients" / info["name"]
            assert digest(path.read_bytes()) == info["sha256"]
    out = {}
    for label in sorted(VERSIONS):
        family = label.split("-")[0]
        reader = package / "engine/clients" / pins[family]["name"]
        where = plan["sdks"][label]
        args = ([where, "-IBWignore", HERE / "mkv_stream_python.py", reader] if family == "python"
                else [plan["node"], HERE / "mkv_stream_node.mjs", where, reader])
        out[label] = json.loads(subprocess.check_output(
            args, input=json.dumps(rows).encode(), timeout=45))
    return dict(input=digest(json.dumps(rows, sort_keys=True).encode()), readers=pins, sdks=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    if args.write and not args.plan:
        parser.error("--write requires --plan")
    data = capture(read(args.plan)) if args.plan else read(RESULT)
    if args.write:
        with args.write.open("x") as file:
            file.write(json.dumps(data, indent=2) + "\n")
    check(data)
    print("Verified 20 complete and 20 recovered Matroska streams, 60 rejected variants.")
