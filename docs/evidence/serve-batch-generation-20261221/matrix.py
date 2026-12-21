"""Exercise both source readers without networking. The optional private input never leaves memory."""
from base64 import b64encode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
INDEX = HERE.parent / "serve-batch-result-index-20261221"
sys.path[:0] = [str(ROOT), str(INDEX)]
import cases
from tools.serve_responses.batch_results import index_batch_results, read_batch_generation


def program(folder):
    public = HERE.parent / "serve-program-batch-20261220/https.json.gz"
    requests = json.loads(gzip.decompress(public.read_bytes()))[0]["business"]["requests"]
    anchors = {v["name"]: v for v in requests}

    def raw(name, ext="wire"):
        data = (folder / (name + "." + ext)).read_bytes()
        key = "request" if ext == "request" else "reply"
        assert sha256(data).hexdigest() == anchors[name][key]
        return data

    multipart = raw("input", "request")
    end = b"\r\n--batch--\r\n"
    assert multipart.endswith(end)
    lines = multipart.rsplit(b"\r\n\r\n", 1)[1][:-len(end)]
    assert len(lines) == json.loads(raw("input"))["bytes"]
    return cases.assemble(json.loads(raw("poll8")), json.loads(raw("batch"))["id"],
                          lines, raw("output"), raw("errors"), json.loads(raw("batch", "request")))


def python(case, *, real=False):
    rows = index_batch_results(**case, bind_inputs=True)
    files = {v["file"]["id"]: v["chunks"] for v in case["files"]}
    results = []
    for ref in rows:
        start, offset = ref["input_offset"], ref["offset"]
        line = case["input_bytes"][start:start + ref["input_bytes"]]
        output = files[ref["file_id"]][offset:offset + ref["bytes"]]
        try:
            value = read_batch_generation(ref, input_line=line, result_line=output)
        except ValueError as exc:
            if ref["status_code"] == 200:
                assert str(exc) in ("Invalid program snapshot", "Invalid reasoning snapshot")
                results.append("blocked")
            else:
                assert str(exc) == "Batch results: expected a bound HTTP 200 generation"
                results.append("error")
        else:
            if ref["endpoint"] == "/v1/responses":
                if real:
                    text = value["output"][-1]["content"][0]
                    assert text["type"] == "output_text" and json.loads(text["text"]) == {"declared": 219}
                results.append([value["status"], [item["type"] for item in value["output"]]])
            else:
                results.append(value.finish_reason)
    return results


def node(rows):
    data = json.dumps(rows, default=lambda b: b64encode(b).decode()).encode()
    reply = subprocess.run(["node", HERE / "read.mjs"], input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=30)
    if reply.returncode:
        raise RuntimeError("Node generation reader failed")
    return json.loads(reply.stdout)


def verify_private(folder):
    case = program(folder)
    outcome = ["completed", ["program_output", "reasoning", "message"]]
    expected = ["error", outcome, "error", outcome, outcome]
    assert python(case, real=True) == expected
    assert node({"original": case}) == {"original": expected}
    print("Original request and reply digests match, both clients checked answers 1, 3, 4 and rejected 0, 2")


if __name__ == "__main__":
    verify_private(Path(sys.argv[1]))
