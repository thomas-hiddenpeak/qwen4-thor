"""Reproduce a failed GET after a partial Responses stream without a network."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
REG = HERE.parent / "serve-guardian-readers-20261215/registration"
ROOT = HERE.parents[2]
ARCHIVE = REG / "managed.http.tar.gz"
ERROR = dict(message="Object not found", type="invalid_request_error", code="object_not_found", param=None)
ROLES = ("primary", "fallback")


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fixtures():
    with tarfile.open(ARCHIVE) as archive:
        source = {}
        for role in ROLES:
            raw = archive.extractfile(role + "/client/http.json.gz").read()
            run, = [r for r in read(REG / "managed.json")["packages"] if r["role"] == role]
            assert sha256(raw).hexdigest() == run["metrics"]["wire_sha256"]
            source[role] = json.loads(gzip.decompress(raw))
    rows = {}
    for role in ROLES:
        reply = source[role]
        answer, saved, foreign = (reply[k] for k in ("answer", "saved", "foreign"))
        resource = json.loads(saved["body"])
        assert saved["method"] == foreign["method"] == "GET"
        assert saved["status"] == 200 and foreign["status"] == 404
        assert saved["path"] == foreign["path"] == "/v1/responses/" + resource["id"]
        assert json.loads(foreign["body"]) == {"error": ERROR}
        assert answer["request"]["stream"] is True and answer["status"] == 200
        frames = answer["body"].split("\r\n\r\n")
        assert frames[-1] == "" and frames[-2].startswith("event: response.completed\r\n")
        partial = "\r\n\r\n".join(frames[:-2] + [""])
        other = source[next(k for k in ROLES if k != role)]["saved"]
        assert other["path"] != saved["path"]
        # Keep the original denial and independently check two invalid 200 replies.
        for name, status, body in (("denied", 404, foreign["body"]),
                                   ("error_as_success", 200, foreign["body"]),
                                   ("wrong_owner_response", 200, other["body"])):
            rows[role + "/" + name] = dict(request=answer["request"], stream=partial,
                                            status=status, body=body, path=foreign["path"])
    return rows


def capture(plan):
    readers = read(REG / "project-stream-sdks.json")["readers"]
    for spec in readers.values():
        assert digest(ROOT / spec["name"]) == spec["sha256"]
    data = json.dumps(fixtures()).encode()

    def run(name):
        sdk = plan["sdks"][name]
        family = name.split("-")[0]
        module = ROOT / readers[family]["name"]
        args = ([sdk, "-IBWignore", HERE / "python.py", module] if family == "python" else
                [plan["node"], HERE / "node.mjs", sdk, module])
        return json.loads(subprocess.check_output(args, input=data, timeout=40))

    versions = sorted(plan["sdks"])
    with ThreadPoolExecutor(max_workers=3) as workers:
        results = dict(zip(versions, workers.map(run, versions)))
    return dict(archive=digest(ARCHIVE), input_sha256=sha256(data).hexdigest(),
                model_starts=0, network=False, readers=readers, results=results)


def verify(observed):
    rows = fixtures()
    assert observed["archive"] == digest(ARCHIVE)
    assert observed["input_sha256"] == sha256(json.dumps(rows).encode()).hexdigest()
    earlier = read(REG / "project-stream-sdks.json")
    assert observed["readers"] == earlier["readers"]
    assert observed["results"].keys() == earlier["sdks"].keys() and len(earlier["sdks"]) == 6
    assert observed["model_starts"] == 0 and observed["network"] is False
    count = 0
    for sdk, result in observed["results"].items():
        family, version = sdk.split("-")
        assert result["version"] == version and rows.keys() == result["cases"].keys()
        for label, modes in result["cases"].items():
            assert set(modes) == ({"node"} if family == "node" else {"sync", "asynchronous"})
            role, case = label.split("/")
            for mode, actual in modes.items():
                prefix = earlier["sdks"][sdk]["cases"][role + "/partial"][mode]
                assert prefix["position"] == 1 and prefix["bound"] == rows[label]["path"].rsplit("/", 1)[-1]
                expected = dict(position=prefix["position"], bound=prefix["bound"], saw_output=False,
                                calls=["POST", "GET"], exception="ResponseStreamProtocolError")
                if case == "denied":
                    expected.update(exception="NotFoundError", status=404, type=ERROR["type"],
                                    code=ERROR["code"], param=None, body={"error": ERROR})
                assert actual == expected, (sdk, mode, label, actual, expected)
                count += 1
    assert count == 60
    print("Verified 20 typed cross-tenant denials and 40 rejected invalid lookups after partial SSE.")


if __name__ == "__main__":
    if sys.argv[1:]:
        plan, dest = map(Path, sys.argv[1:])
        result = capture(read(plan))
        with dest.open("x") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    else:
        result = read(HERE / "observed.json")
    verify(result)
