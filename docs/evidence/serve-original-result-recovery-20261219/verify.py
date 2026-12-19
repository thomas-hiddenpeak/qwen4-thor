"""Verify captured native projections and per-client observations offline."""
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
KINDS = ("explicit", "omitted", "null", "reference", "implicit", "reversed")
TAGS = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0"}


def verify(record):
    with gzip.open(HERE.parent / "serve-projected-results-20261219/observations.json.gz") as stream:
        prior = json.load(stream)["native"]
    page = prior["pages"]["input"]["value"]
    samples = record["samples"]
    assert set(samples) == set(KINDS)
    for kind, sample in samples.items():
        original = page["data"]
        rows = [dict(row) for row in original[:2]]
        for row in original[2:]:
            if kind in ("omitted", "reversed"):
                rows.append({k: v for k, v in row.items() if k != "call_id"})
            elif kind == "null":
                rows.append(dict(row, call_id=None))
            elif kind in ("reference", "implicit"):
                rows.append(dict(id=row["id"], type="item_reference") if kind == "reference" else dict(id=row["id"]))
            else:
                rows.append(row)
        if kind == "reversed":
            rows[2:] = reversed(rows[2:])
        assert sample["body"] == {"items": rows}
        assert sample["reply"] == (prior["rows"]["reversed"][1]["value"] if kind == "reversed" else page)
    cases = runpy.run_path(str(HERE / "cases.py"))["fixtures"](samples)["rows"]
    assert len(cases) == len({case["name"] for case in cases}) == 64
    assert set(record["sdk"]) == TAGS
    paired = corrected = successes = local = 0
    for tag, captures in record["sdk"].items():
        assert set(captures) == {"old", "unbound", "bound"}
        modes = ("sync", "async") if tag.startswith("python-") else ("async",)
        before, after = [], []
        for mode in modes:
            for case in cases:
                kind, change = case["name"].split("/")
                valid, posts = change == "ok", int(kind != "local")
                assert case["valid"] is valid and case["posts"] == posts
                after.append([mode, case["name"], valid, posts])
                if not posts:
                    local += 1
                    continue
                missed = ((kind != "explicit" and change in ("swap", "retarget")) or
                          (kind in ("implicit", "reference") and change in ("text", "parts", "status")))
                before.append([mode, case["name"], valid or missed, 1])
                paired += 1
                corrected += missed
                successes += valid
        assert captures["old"] == captures["unbound"] == before, tag
        assert captures["bound"] == after, tag
    assert (paired, corrected, successes, local) == (540, 160, 60, 100)
    old = json.loads((HERE.parent / "serve-mcp-interrupted-20261219/readback.json").read_bytes())
    new = json.loads((HERE / "readback.json").read_bytes())
    assert old["final_archive_sha256"] == new["previous_archive_sha256"] != new["final_archive_sha256"]
    assert len(new["files"]) == 8 and old["files"].keys() == new["files"].keys()
    changed = [name for name, digest in new["files"].items() if old["files"][name] != digest]
    assert changed == new["changed"] == ["tools/serve_responses/stream_client." + ext for ext in ("d.mts", "mjs", "py")]
    print("540 pairs, 160 corrected, 60 valid, 100 rejected locally, 6 SDKs, 8 archive members")


if __name__ == "__main__":
    with gzip.open(HERE / "observations.json.gz") as stream:
        recorded = json.load(stream)
    verify(recorded)
    if len(sys.argv) == 2:
        work = Path(sys.argv[1])
        assert recorded["samples"] == json.loads((work / "native.json").read_bytes())
        assert recorded["sdk"] == json.loads((work / "results.json").read_bytes())
