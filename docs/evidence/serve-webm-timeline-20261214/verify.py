"""Offline replay of the input, duration, resource, wire and SDK evidence."""
from base64 import b64decode
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RELEASE = HERE.parent / "serve-observer-mov-release-20261213"
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def load(name):
    path = HERE / name
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(data):
    return sha256(data).hexdigest()


def build():
    native = load("native.json")
    sources = {}
    for role in ("registered", "candidate"):
        data = gzip.decompress((HERE / (role + "-sources.json.gz")).read_bytes())
        assert digest(data) == native[role + "_sources_sha256"]
        files = json.loads(data)
        assert len(files) == native["native_inputs"] == 1152
        assert digest("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode()) == native[role + "_protocol"]
        sources[role] = files
    old, new = sources["registered"], sources["candidate"]
    assert old.keys() == new.keys()
    assert native["changed_inputs"] == {k: [old[k], new[k]] for k in old if old[k] != new[k]}
    assert {"file_video.cpp", "file_video_worker.cpp"} <= set(native["recompiled"])
    packages = json.loads((RELEASE / "registration/packages.json").read_bytes())
    assert packages["primary"]["binary"] == native["registered_engine"]
    assert packages["primary"]["protocol"] == native["registered_protocol"]
    installed = load("installed.json")
    assert set(installed) == {"primary", "fallback"}
    for role, row in installed.items():
        receipt = packages[role]
        assert (receipt["binary"], receipt["manifest_sha256"], receipt["protocol"]) == (
            row["engine"], row["package"], row["protocol"])
        readings = row["readback"]
        assert [r["http"] for r in readings] == [200, 400, 400]
        assert [Path(r["path"]).name for r in readings] == ["vp9.webm", "streamable-vp8.webm", "streamable-vp9.webm"]
        for record in readings:
            assert digest((ROOT / record["path"]).read_bytes()) == record["sha256"]
        assert all(r["code"] == "invalid_file_video" for r in readings[1:])
    return native


def video():
    data = load("timelines.json.gz")
    assert len(data) == 12
    controls = {}
    for name, row in data.items():
        first, final = row["before"], row["after"]
        assert digest((ROOT / name).read_bytes()) == first["sha256"] == final["sha256"]
        if row["ffprobe"]["format"].get("duration"):
            controls[Path(name).stem] = row
            assert first == final and final["duration_source"] == "declared"
    assert set(controls) == {"vp8", "vp9", "transition-vp8", "transition-vp9"}
    for name, row in data.items():
        stem = Path(name).stem.removeprefix("streamable-")
        ref = controls[stem]
        first, final = row["before"], row["after"]
        n = 12 if stem.startswith("transition-") else 6
        if ref is not row:
            assert not row["ffprobe"]["format"] and first["http"] == 400
            assert first["code"] == "invalid_file_video" and not first["frames"]
            assert final["duration_source"] == "video_packet_end"
        packets = row["ffprobe"]["packets"]
        assert packets == ref["ffprobe"]["packets"] and len(packets) == final["count"] == n
        for i, packet in enumerate(packets):
            assert float(packet["pts_time"]) == i / 2 and float(packet["duration_time"]) == 0.5
            assert re.fullmatch("SHA256:[0-9a-f]{64}", packet["data_hash"])
        assert final["http"] == 200 and final["duration"] == n * 500000000
        assert final["frames"] == ref["before"]["frames"]
        assert [f["source_index"] for f in final["frames"]] == [0, n // 3, n * 2 // 3, n - 1]
        for f in final["frames"]:
            assert f["timestamp_ns"] == f["source_index"] * 500000000 and f["duration_ns"] == 500000000
    first, retry = [(HERE / name).read_text() for name in ("initial.log", "worker-entry.log")]
    passed = set(re.findall(r"^\[PASS\] (\w+)$", first, re.M))
    failed = set(re.findall(r"^\[FAIL\] (\w+)$", first, re.M))
    assert len(passed) == 16 and len(failed) == 3 and not (passed & failed)
    assert failed == set(re.findall(r"^\[PASS\] (\w+)$", retry, re.M))
    assert "3 tests, 3 passed, 0 failed, 0 skipped" in retry
    assert sum("streamable_webm" in case for case in passed | failed) == 4


def answer(response):
    assert response["status"] == "completed"
    text, = [p["text"] for i in response["output"] if i["type"] == "message"
             for p in i["content"] if p["type"] == "output_text"]
    return json.loads(text)


def http(native):
    result, lease = load("result.json"), load("lease.json")
    published = json.loads((RELEASE / "issued.json").read_bytes())["publication"]
    assert published["publication_revision"] == result["registered_revision"] == 780
    assert published["desired"] == "STOPPED" and result["manifest"] == published["primary"]
    assert result["status"] == "PASS" and result["protocol"] == native["candidate_protocol"]
    assert result["engine"] == native["candidate_engine"] != published["engine"]
    assert result["starts"] == 1 and result["model_exit"] == 0 and result["ports_free"]
    assert result["protected_unchanged"] and len(result["protected"]) == published["protected_files"] == 13
    samples = [json.loads(line) for line in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {pid for row in samples for pid in row["pids"]} == {result["pid"]} and not samples[-1]["pids"]
    raw, business, bodies = load("http.json.gz"), result["business"], load("requests.json.gz")
    requests = business["requests"]
    assert set(requests) == set(raw) == set(bodies) | {"upload"}
    assert business["public_requests"] == len(raw) == 10 and business["generations"] == 2
    for key, wire in raw.items():
        assert requests[key]["wire_sha256"] == digest(wire.encode())
        assert requests[key]["status"] == {"truncated": 400, "deleted_file": 404, "foreign": 404}.get(key, 200)
        assert requests[key]["tenant"] == ("beta" if key == "foreign" else "alpha")
    clips = {c: (HERE / ("transition-" + c + ".webm")).read_bytes() for c in ("vp8", "vp9")}
    assert all(digest(data) == business[c + "_sha256"] for c, data in clips.items())
    upload, deleted = json.loads(raw["upload"]), json.loads(raw["delete"])
    assert upload["filename"] == "clip.webm" and upload["bytes"] == len(clips["vp9"])
    assert upload["id"] == business["file_id"] == deleted["id"] and deleted["deleted"]
    for key in ("delete", "deleted_file"):
        assert requests[key]["path"] == "/files/" + upload["id"]
    assert requests["delete"]["method"] == "DELETE" and requests["deleted_file"]["method"] == "GET"
    assert raw["deleted_file"] == raw["foreign"] and json.loads(raw["foreign"])["error"]["code"] == "object_not_found"
    assert json.loads(raw["truncated"])["error"]["code"] == "invalid_file_video"
    for key, expected in (("truncated", clips["vp9"][:-1]), ("vp8_response", clips["vp8"])):
        content = bodies[key]["input"][0]["content"][0]
        prefix, data = content["file_data"].split(",", 1)
        assert prefix == "data:video/webm;base64" and b64decode(data, validate=True) == expected
    assert bodies["vp9_stream"]["input"][0]["content"][0]["file_id"] == upload["id"]
    assert bodies["vp9_stream"]["stream"] is True
    events = [json.loads(line[6:]) for line in raw["vp9_stream"].splitlines() if line.startswith("data: {")]
    assert [e["sequence_number"] for e in events] == list(range(business["events"]))
    assert events[0]["type"] == "response.created" and events[-1]["type"] == "response.completed"
    direct, live, saved = json.loads(raw["vp8_response"]), events[-1]["response"], json.loads(raw["stored"])
    assert saved["id"] == live["id"] == business["stored_id"] and direct["id"] != live["id"]
    for key in ("stored", "foreign"):
        assert requests[key]["path"] == "/responses/" + live["id"] and requests[key]["method"] == "GET"
    assert answer(direct) == answer(live) == answer(saved) == business["answer"] == {"start": "red", "end": "blue"}
    assert json.loads("".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")) == answer(saved)
    assert saved["usage"] == live["usage"]
    for codec, label, response in (("vp8", "vp8_response", direct), ("vp9", "vp9_stream", live)):
        count = codec + "_tokens"
        assert all(bodies[label][k] == v for k, v in bodies[count].items())
        assert json.loads(raw[count])["input_tokens"] == response["usage"]["input_tokens"] == business["counts"][codec] > 0
    clients = load("sdks.json")
    assert {r["sdk"] for r in clients} == {"python-2.8.1", "python-2.33.0", "python-3.42.1",
                                         "python-3.55.1", "node-6.34.0", "node-7.47.0"}
    for r in clients:
        assert r["seen"] == ["upload", "truncated", "vp8_response", "vp9_stream", "foreign", "stored"]
        assert r["stored"] == saved["id"] and r["answer"] == answer(saved) and r["events"] == len(events)


if __name__ == "__main__":
    video()
    http(build())
    print("Verified 12 timelines, 19 contracts, two installed workers, 10 TLS exchanges, six SDK readers and cleanup.")
