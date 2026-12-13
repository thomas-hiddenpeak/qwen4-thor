"""Replay the scoped legacy MOV, custody, usage, and device observations."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RELEASE = HERE.parent / "serve-tools-stream-release-20261213"
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def load(name):
    path = HERE / name
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_build():
    native = load("native.json")
    manifests = {}
    for role, key, protocol in (("candidate", "candidate_protocol_sha256", "candidate_protocol"),
                                ("registered", "baseline_protocol_sha256", "registered_protocol")):
        data = gzip.decompress((HERE / (role + "-sources.json.gz")).read_bytes())
        assert digest(data) == native[key]
        files = json.loads(data)
        assert digest("".join(f"{p}:{files[p]}\n" for p in sorted(files)).encode()) == native[protocol]
        manifests[role] = files
    old, new = manifests["registered"], manifests["candidate"]
    assert set(new) - set(old) == {"src/server/file_video_container.h"} and not set(old) - set(new)
    changed = {k for k in new if new[k] != old.get(k)}
    assert changed == set(native["changed_protocol_inputs"]) == set(native["source"]) - {"cmake/ChatProtocolIdentity.cmake"}
    for k in changed:
        assert new[k] == native["source"][k]
        assert old.get(k) == native["registered_source"].get(k)
    registered = json.loads((RELEASE / "registration/packages.json").read_bytes())["primary"]
    assert registered["protocol"] == native["registered_protocol"] and registered["binary"] == native["baseline"]
    return native


def check_formats():
    reference, tokens = load("pixels.json"), load("token-identities.json")
    data = {k: (HERE / (k + ".mov")).read_bytes() for k in ("capture", "source")}
    source = data["source"]
    size = int.from_bytes(source[:4], "big")
    assert source[4:8] == b"ftyp" and 16 <= size < len(source)
    assert data["capture"] == source[:4] + b"free" + bytes(size - 8) + source[size:]
    for k, blob in data.items():
        row = reference[k]
        assert len(blob) == row["bytes"] and digest(blob) == row["sha256"] == tokens["source_sha256"][k]
        assert tokens["fragments"][k] == '"source_sha256":"' + row["sha256"] + '","duration_ns":'
        assert len(tokens["token_ids"][k]) == tokens["lengths"][k]
        stream, = row["probe"]["streams"]
        assert (stream["width"], stream["height"], stream["nb_frames"], stream["codec_name"]) == (96, 64, "12", "h264")
        assert [float(x["best_effort_timestamp_time"]) for x in row["probe"]["frames"]] == [i / 2 for i in range(12)]
        assert row["rgb_bytes"] == 12 * 96 * 64 * 3
        assert all(r > 240 and g < 5 and b < 5 for r, g, b in row["first_pixel_rgb"][:6])
        assert all(b > 240 and g < 5 and r < 5 for r, g, b in row["first_pixel_rgb"][6:])
    for field in ("frame_sha256", "rgb_sha256", "probe"):
        assert reference["capture"][field] == reference["source"][field]
    failures = set(re.findall(r"^\[FAIL\] (\w+)$", (HERE / "before.log").read_text(), re.M))
    after = (HERE / "after.log").read_text()
    assert len(failures) == 3 and "3 tests, 0 passed, 3 failed" in (HERE / "before.log").read_text()
    assert all("[PASS] " + case in after for case in failures) and "9 tests, 9 passed, 0 failed, 0 skipped" in after
    assert "4 tests, 4 passed, 0 failed, 0 skipped" in (HERE / "controls.log").read_text()
    return tokens["lengths"]["capture"] - tokens["lengths"]["source"]


def answer(response):
    assert response["status"] == "completed"
    part, = [p for i in response["output"] if i["type"] == "message" for p in i["content"] if p["type"] == "output_text"]
    return json.loads(part["text"])


def check_business():
    native, delta = check_build(), check_formats()
    published = json.loads((RELEASE / "issued.json").read_bytes())["publication"]
    result, first = load("result.json"), load("first-attempt.json.gz")
    assert published["publication_revision"] == result["registered_revision"] == 778
    assert published["desired"] == "STOPPED" and result["manifest"] == published["primary"]
    assert result["protocol"] == native["candidate_protocol"] and result["engine"] == native["candidate_engine"] != published["engine"]
    for attempt in (first["result"], result):
        assert attempt["starts"] == 1 and attempt["model_exit"] == 0 and attempt["ports_free"]
        assert attempt["protected_unchanged"] and len(attempt["protected"]) == published["protected_files"] == 13
    assert first["result"]["protected"] == result["protected"] and first["result"]["engine"] == result["engine"]
    assert first["lease"]["status"] == "COMMAND_FAILED" and first["result"]["status"] == "INCOMPLETE"
    get_count = lambda raw: json.loads(raw)["input_tokens"]
    assert set(first["raw"]) == {k + ".wire.gz" for k in ("branded_tokens", "legacy_tokens", "upload", "truncated")}
    assert get_count(first["raw"]["legacy_tokens.wire.gz"]) - get_count(first["raw"]["branded_tokens.wire.gz"]) == delta == 6
    lease = load("lease.json")
    samples = [json.loads(line) for line in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {p for row in samples for p in row["pids"]} == {result["pid"]} and not samples[-1]["pids"]
    assert result["status"] == "PASS"
    raw, business = load("http.json.gz"), result["business"]
    requests = business["requests"]
    assert set(requests) == set(raw) and business["public_requests"] == len(raw) == 7 and business["generations"] == 2
    for key, wire in raw.items():
        assert requests[key]["wire_sha256"] == digest(wire.encode())
        assert requests[key]["status"] == (400 if key == "truncated" else 200)
    upload = json.loads(raw["upload"])
    assert upload["id"] == business["file_id"] and upload["filename"] == "clip.mov" and upload["bytes"] == (HERE / "capture.mov").stat().st_size
    assert json.loads(raw["truncated"])["error"]["code"] == "invalid_file_video"
    events = [json.loads(line[6:]) for line in raw["legacy_stream"].splitlines() if line.startswith("data: {")]
    assert [e["sequence_number"] for e in events] == list(range(business["events"]))
    assert events[0]["type"] == "response.created" and events[-1]["type"] == "response.completed"
    direct, live, saved = json.loads(raw["branded_response"]), events[-1]["response"], json.loads(raw["stored"])
    assert saved["id"] == live["id"] == business["stored_id"] and direct["id"] != live["id"]
    assert requests["stored"]["path"] == "/responses/" + live["id"] and requests["stored"]["method"] == "GET"
    assert answer(direct) == answer(live) == answer(saved) == business["answer"] == {"start": "red", "end": "blue"}
    assert json.loads("".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")) == answer(saved)
    assert saved["usage"] == live["usage"]
    for variant, response in (("branded_tokens", direct), ("legacy_tokens", live)):
        assert get_count(raw[variant]) == response["usage"]["input_tokens"] == business["counts"][variant] > 0
    assert get_count(raw["legacy_tokens"]) - get_count(raw["branded_tokens"]) == delta


if __name__ == "__main__":
    check_business()
    print("Verified three original failures, 13 CPU contracts, both MOVs, seven HTTPS exchanges and strict lease cleanup.")
