"""Rebuild file references and compare the generation readers with the recorded classifications."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import matrix
import verify as original


def expected():
    chat = ["stop", "error"]
    responses = [["completed", ["function_call"]], ["completed", ["message"]]]
    return {
        **dict.fromkeys(("chat", "exact", "crlf", "unicode", "row-error", "expired", "custom-ttl",
                         "alias-chat", "omitted-chat", "explicit-chat"), chat),
        **dict.fromkeys(("responses", "alias-responses", "omitted-responses"), responses),
        "cancel": [["cancelled", []]],
        "inner-failed": [["failed", []]],
        "inner-incomplete": [["incomplete", []]],
        "rollback": ["stop"],
        "program": ["error", "blocked", "error", "blocked", "blocked"],
    }


def verify():
    ok, bad = matrix.cases.fixtures()
    assert len(ok) == 26 and len(bad) == 82
    for run in (original.python, original.node):
        results = run({**ok, **bad})
        assert all(results[k] == [original.expected(v)] * 2 for k, v in ok.items())
        assert all(results[k] == [None, None] for k in bad)

    samples = {k: v for k, v in ok.items()
               if v["batch"]["endpoint"] in ("/v1/chat/completions", "/v1/responses")}
    saved = json.loads((HERE / "observations.json").read_bytes())
    assert saved["python"] == {k: matrix.python(v) for k, v in samples.items()} == expected()
    assert saved["node"] == matrix.node(samples) == expected()
    assert sum(map(len, expected().values())) == 35
    history = HERE.parent / "serve-program-batch-20261220/https.json.gz"
    anchor = json.loads(gzip.decompress(history.read_bytes()))[0]["business"]
    assert anchor["answers"] == {name: {"declared": 219} for name in ("foreground", "background", "stored")}
    assert saved["local"]["anchors"] == {
        v["name"]: {k: v[k] for k in ("request", "reply")} for v in anchor["requests"]
        if v["name"] in ("input", "batch", "poll8", "output", "errors")}
    assert len(saved["local"]["anchors"]) == 5
    assert saved["local"]["verified_values"] == [None, 219, None, 219, 219]
    prior = json.loads((HERE.parent / "serve-chat-diagnostic-prefix-20261221/readback.json").read_bytes())
    current = json.loads((HERE / "readback.json").read_bytes())
    assert current["previous_archive_sha256"] == prior["final_archive_sha256"]
    for path, h in current["files"].items():
        assert sha256((matrix.ROOT / path).read_bytes()).hexdigest() == h
    assert [k for k in current["files"] if current["files"][k] != prior["files"][k]] == [
        "tools/examples/js/chat_client.mjs"]
    print("108 original samples in both chunk modes, 35 generation rows per reader, local anchors checked")


if __name__ == "__main__":
    verify()
