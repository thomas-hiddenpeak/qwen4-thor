"""Replay the sealed project tool, SSE and recovery responses in the shipped clients."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / "serve-reader-provider-release-20261215"))
from capacity_actor import check_http, events


def read(path):
    return json.loads(path.read_bytes())


VERSIONS = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
            "node-6.34.0", "node-7.47.0"}
RESULT = HERE / "project-stream-sdks.json"


def digest(raw):
    return sha256(raw).hexdigest()


def cases():
    rows, expected = {}, {}
    with tarfile.open(HERE / "managed.http.tar.gz", "r:gz") as archive:
        for role in ("primary", "fallback"):
            def content(key):
                return archive.extractfile(role + "/client/" + key).read()
            wire = json.loads(gzip.decompress(content("http.json.gz")))
            sdk = json.loads(content("sdk.json"))
            check_http(wire, sdk)
            first = wire["dispatch"]
            for label in ("dispatch", "bad_arguments", "bad_tokens"):
                name = role + "/" + label
                value = json.loads(first["body"])
                program, call = value["output"]
                body = first["body"]
                if label == "bad_arguments":
                    call["arguments"] = '{"path":"docs/MODEL.md","start_line":1,"line_count":false}'
                    body = json.dumps(value)
                elif label == "bad_tokens":
                    value["usage"]["total_tokens"] += 1
                    body = json.dumps(value)
                rows[name] = dict(request=first["request"], resource=body)
                expected[name] = dict(calls=["POST"], bound=None, position=None)
                if label == "dispatch":
                    expected[name].update(id=value["id"], parent=program["call_id"],
                                          caller=call["caller"]["caller_id"], child=call["call_id"],
                                          tool=call["name"], arguments=call["arguments"])
            answer = wire["answer"]
            raw = answer["body"]
            frames = raw.split("\r\n\r\n")
            assert frames[-1] == "" and frames[-2].startswith("event: response.completed\r\n")
            assert len(frames) == sdk["events"] + 1
            partial = "\r\n\r\n".join(frames[:-2] + [""])
            last, = events(frames[-2])
            last["response"]["usage"]["total_tokens"] += 1
            altered = partial + "event: response.completed\r\ndata: " + json.dumps(last) + "\r\n\r\n"
            stored = wire["saved"]["body"]
            resource = json.loads(stored)
            usage = resource["usage"]
            field, = resource["output"][1]["content"]
            success = dict(id=resource["id"], status="completed", text=field["text"],
                           inputs=usage["input_tokens"], outputs=usage["output_tokens"],
                           total=usage["total_tokens"])
            # Keep IDs, usage, and the citation; violate the request's minimum title length.
            assert answer["request"]["text"]["format"]["schema"]["properties"]["title"]["minLength"] == 1
            field["text"] = json.dumps(dict(title="", citation=sdk["citation"]))
            for label, stream in (("complete", raw), ("partial", partial), ("recover", partial),
                                  ("bad_schema", partial), ("bad_usage", altered)):
                name = role + "/" + label
                recover = label in ("recover", "bad_schema")
                rows[name] = dict(request=answer["request"], stream=stream, recover=recover,
                                  stored=json.dumps(resource) if label == "bad_schema" else stored,
                                  id=sdk["id"])
                expected[name] = dict(bound=sdk["id"],
                                      position=sdk["events"] - 1 if label == "complete" else 1,
                                      calls=["POST", "GET"] if recover else ["POST"])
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
    name = "tools/serve_responses/program_client.py"
    values = {pkg["client_files"][name] for pkg in packages.values()}
    assert len(values) == 1
    pins["program"] = dict(name=name, sha256=values.pop())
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
    assert count == 160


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
        args = ([where, "-IBWignore", HERE / "project_stream_python.py", reader] if family == "python"
                else [plan["node"], HERE / "project_stream_node.mjs", where, reader])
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
    check(data)
    if args.write:
        with args.write.open("x") as file:
            file.write(json.dumps(data, indent=2) + "\n")
    print("Verified 20 dispatches, 20 complete and 20 recovered streams, 100 rejected variants.")
