"""Reconcile exact SDK inputs, native decisions and both validator documents."""
import gzip
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parent / "serve-history-text-metadata-20261217/cases.py"
TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0")
ROUTES = ("responses", "input_tokens", "response_compact",
          "conversation_create", "conversation_items_create")
DYNAMIC = {"utf16", "utf8", "url_zero", "file_oversize", "container_oversize"}


def check(record):
    rows = list(runpy.run_path(SAMPLES)["cases"]())
    assert len(rows) == len({r["case"] for r in rows}) == 26
    assert set(record["sdk"]) == set(TAGS)
    for tag, data in record["sdk"].items():
        assert data["version"] == tag.split("-")[1]
        expected = [dict(model="qwen3.8-flash-next", input=r["items"]) for r in rows]
        assert json.dumps(data["wire"], sort_keys=True) == json.dumps(expected, sort_keys=True)
    for row, native in zip(rows, record["native"], strict=True):
        expected = ("400/invalid_request/item.content[1]." + row["field"]) if row["field"] else "ok"
        assert native == [expected] * 3, row["case"]
    pairs = [(route, row) for route in ROUTES for row in rows]
    for phase in ("before", "after"):
        accepted = fixed = 0
        for (route, row), (key, name, actual, bundled) in zip(pairs, record[phase], strict=True):
            assert (key, name) == (route, row["case"]) and bundled == actual
            if not row["field"] or (phase == "before" and name in DYNAMIC):
                assert actual == "ok"
                accepted += 1
                continue
            assert actual != "ok"
            if phase == "after" and name in DYNAMIC:
                fixed += 1
                match = re.fullmatch(r"annotations\[(\d+)\]\.(\w+)", row["field"])
                prefix = "items" if key.startswith("conversation") else "input"
                assert actual == [prefix, 0, "content", 1, "annotations", int(match[1]), match[2]]
        assert (accepted, fixed) == ((35, 0) if phase == "before" else (10, 25))


if __name__ == "__main__":
    with gzip.open(HERE / "observations.json.gz") as stream:
        record = json.load(stream)
    check(record)
    if len(sys.argv) > 1:
        # Run capture.py separately under the pinned schema interpreter.
        assert [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()] == record["after"]
    print("156 SDK round trips, 78 native item checks, 130 paired decisions per document, 25 corrected")
