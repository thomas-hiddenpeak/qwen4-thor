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
RELEASE = HERE.parent / "serve-inference-contract-release-20261214"
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_recovery.profile_migration import explicit_extension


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
    changed = {"src/server/" + name + ".cpp" for name in
               ("chat_capabilities", "file_document", "file_video", "mcp_projection", "mcp_provider_dropbox")}
    assert set(native["changed"]) == changed and len(native["changed_inputs"]) == 13
    assert all(new[k] == native["changed"][k][1] != native["changed"][k][0] for k in changed)
    prior = json.loads((HERE.parent / "serve-legacy-parallel-20261214/planner.json").read_bytes())
    assert native["prior"] == prior["production"]
    assert native["previous_archive"] == prior["libraries"]["libq4t_server.a"]
    inputs = dict(new, **{name: pair[0] for name, pair in native["changed"].items()})
    fingerprint = "".join(f"{k}:{inputs[k]}\n" for k in sorted(inputs)).encode()
    assert digest(fingerprint) == native["prior_protocol"] == prior["protocol"]
    assert {Path(k).name for k in changed} <= set(native["recompiled"])
    packages = json.loads((RELEASE / "registration/packages.json").read_bytes())
    assert packages["primary"]["binary"] == native["registered_engine"]
    assert packages["primary"]["protocol"] == native["registered_protocol"]
    installed = load("installed.json")
    assert set(installed) == {"primary", "fallback"}
    target = json.loads(load("http.json.gz")["capabilities"])["file_inputs"]
    current = target["native_video"]
    assert current["containers"] == ["mp4", "webm", "mov", "mkv"]
    assert current["decoder_compiled"] and current["model_media_enabled"]
    for role, row in installed.items():
        receipt = packages[role]
        assert (receipt["binary"], receipt["manifest_sha256"], receipt["protocol"]) == (
            row["engine"], row["package"], row["protocol"])
        engine, caps = [gzip.decompress((HERE / (role + suffix)).read_bytes())
                        for suffix in ("-engine.json.gz", "-declaration.json.gz")]
        assert digest(engine) == receipt["engine_manifest_sha256"]
        files = json.loads(engine)["files"]
        assert files["q4t"] == row["engine"] and files["declarations/capabilities.json"] == digest(caps)
        previous = json.loads(caps)["file_inputs"]
        prior_video = previous["native_video"]
        assert prior_video["containers"] == current["containers"][:-1]
        assert prior_video["codecs"] == ["h264", "vp8", "vp9", "quicktime-raw-argb", "hevc", "av1"]
        assert previous == dict(target, native_video=dict(current, containers=current["containers"][:-1]))
        assert explicit_extension(dict(file_inputs=previous), dict(file_inputs=target))
        assert not explicit_extension(dict(file_inputs=target), dict(file_inputs=previous))
        readings = row["readback"]
        assert [r["http"] for r in readings] == [200, 200, 408, 408]
        assert [Path(r["path"]).name for r in readings] == [
            "h264.mkv", "streamable-vp9.mkv", "audio-only.mkv", "foreign.ebml"]
        for record in readings:
            name = Path(record["path"]).name.removeprefix("streamable-")
            control = load("timelines.json.gz")[name]["before"]
            assert record["workers"] == 1
            assert all(record[k] == control[k] for k in record if k != "path")
        assert all(r["code"] == "request_deadline_exceeded" for r in readings[2:])
    return native


def fixture(name):
    if name == "bad.mkv":
        return b"This is not a movie."
    if name == "foreign.ebml":
        return fixture("h264.mkv").replace(b"matroska", b"unknown!", 1)
    if name in {"vp8.mkv", "vp9.mkv", "transition-vp8.mkv", "transition-vp9.mkv"}:
        data = (HERE.parent / "serve-webm-timeline-20261214" / name).read_bytes()
        if name.startswith("vp"):
            assert data == fixture("streamable-" + name)
        return data
    return (ROOT / "tests/fixtures/file_video" / name).read_bytes()


def video():
    data = load("timelines.json.gz")
    invalid = {"bad.mkv", "audio-only.mkv", "foreign.ebml"}
    assert set(data) == invalid | {"av1.mkv", "h264.mkv", "hevc-hvc1.mkv", "wide-pixels.mkv", "transition.mkv",
                                   "vp8.mkv", "vp9.mkv", "transition-vp8.mkv", "transition-vp9.mkv"}
    for name, row in data.items():
        first, final = row["before"], row["after"]
        assert digest(fixture(name)) == first["sha256"] == final["sha256"]
        assert name == Path(first["path"]).name == Path(final["path"]).name
        if name in invalid:
            if name == "bad.mkv":
                assert first == final
            else:
                assert first["http"] == 408 and first["workers"] == 1
                assert first["code"] == "request_deadline_exceeded"
            assert final["http"] == 400 and final["code"] == "invalid_file_video"
            assert not final["workers"] and not final["valid"] and not final["frames"]
            continue
        assert first == final and final["http"] == 200 and final["valid"] and final["workers"] == 1
        assert (final["conversion"].get("duration_source") == "video_packet_end") == ("vp" in name)
        n = 12 if name.startswith("transition") else 4 if name == "wide-pixels.mkv" else 6
        assert final["count"] == n and final["duration"] == n * 500000000
        indices = [0, 2, 3] if n == 4 else [0, n // 3, n * 2 // 3, n - 1]
        assert [f["source_index"] for f in final["frames"]] == indices
        for f in final["frames"]:
            assert f["timestamp_ns"] == f["source_index"] * 500000000 and f["duration_ns"] == 500000000
            assert re.fullmatch("[0-9a-f]{64}", f["sha256"])
    tests = (HERE / "tests.log").read_text()
    passed = set(re.findall(r"^\[PASS\] (\w+)$", tests, re.M))
    assert len(passed) == 26 and passed == set((HERE / "cases.txt").read_text().splitlines())
    assert sum("matroska" in name for name in passed) == 4
    assert "26 tests, 26 passed, 0 failed, 0 skipped" in tests
    migration = (HERE / "migration.log").read_text()
    assert "test_matroska_only_extends_current_video_containers" in migration
    assert migration.count(" ... ok") == 2 and migration.rstrip().endswith("OK")


def answer(response):
    assert response["status"] == "completed"
    text, = [p["text"] for i in response["output"] if i["type"] == "message"
             for p in i["content"] if p["type"] == "output_text"]
    return json.loads(text)


def http(native):
    result, lease = load("result.json"), load("lease.json")
    published = json.loads((RELEASE / "issued.json").read_bytes())["publication"]
    assert published["publication_revision"] == result["registered_revision"] == 782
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
    assert business["public_requests"] == len(raw) == 12 and business["generations"] == 2
    assert set(raw) == {"capabilities", "upload", "audio_only", "foreign_type", "h264_tokens", "vp9_tokens",
                        "h264_response", "vp9_stream", "delete", "deleted_file", "foreign", "stored"}
    for key, wire in raw.items():
        assert requests[key]["wire_sha256"] == digest(wire.encode())
        assert requests[key]["status"] == {"foreign_type": 400, "audio_only": 400, "deleted_file": 404, "foreign": 404}.get(key, 200)
        assert requests[key]["tenant"] == ("beta" if key == "foreign" else "alpha")
    clips = {"h264": fixture("transition.mkv"), "vp9": fixture("transition-vp9.mkv")}
    assert all(digest(data) == business[c + "_sha256"] for c, data in clips.items())
    upload, deleted = json.loads(raw["upload"]), json.loads(raw["delete"])
    assert upload["filename"] == "clip.mkv" and upload["bytes"] == len(clips["vp9"])
    assert upload["id"] == business["file_id"] == deleted["id"] and deleted["deleted"]
    for key in ("delete", "deleted_file"):
        assert requests[key]["path"] == "/files/" + upload["id"]
    assert requests["delete"]["method"] == "DELETE" and requests["deleted_file"]["method"] == "GET"
    assert raw["deleted_file"] == raw["foreign"] and json.loads(raw["foreign"])["error"]["code"] == "object_not_found"
    for key in ("foreign_type", "audio_only"):
        assert json.loads(raw[key])["error"]["code"] == "invalid_file_video"
    invalid_doc = clips["h264"].replace(b"matroska", b"unknown!", 1)
    assert invalid_doc != clips["h264"]
    for key, expected in (("foreign_type", invalid_doc), ("audio_only", fixture("audio-only.mkv")),
                          ("h264_response", clips["h264"])):
        content = bodies[key]["input"][0]["content"][0]
        prefix, data = content["file_data"].split(",", 1)
        assert prefix == "data:video/x-matroska;base64" and b64decode(data, validate=True) == expected
    assert bodies["vp9_stream"]["input"][0]["content"][0]["file_id"] == upload["id"]
    assert bodies["vp9_stream"]["stream"] is True
    events = [json.loads(line[6:]) for line in raw["vp9_stream"].splitlines() if line.startswith("data: {")]
    assert [e["sequence_number"] for e in events] == list(range(business["events"]))
    assert events[0]["type"] == "response.created" and events[-1]["type"] == "response.completed"
    direct, live, saved = json.loads(raw["h264_response"]), events[-1]["response"], json.loads(raw["stored"])
    assert saved["id"] == live["id"] == business["stored_id"] and direct["id"] != live["id"]
    for key in ("stored", "foreign"):
        assert requests[key]["path"] == "/responses/" + live["id"] and requests[key]["method"] == "GET"
    assert answer(direct) == answer(live) == answer(saved) == business["answer"] == {"start": "red", "end": "blue"}
    assert json.loads("".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")) == answer(saved)
    assert saved["usage"] == live["usage"]
    for codec, label, response in (("h264", "h264_response", direct), ("vp9", "vp9_stream", live)):
        count = codec + "_tokens"
        assert all(bodies[label][k] == v for k, v in bodies[count].items())
        assert json.loads(raw[count])["input_tokens"] == response["usage"]["input_tokens"] == business["counts"][codec] > 0
    clients = load("sdks.json")
    assert {r["sdk"] for r in clients} == {"python-2.8.1", "python-2.33.0", "python-3.42.1",
                                         "python-3.55.1", "node-6.34.0", "node-7.47.0"}
    for r in clients:
        assert r["seen"] == ["upload", "foreign_type", "audio_only", "h264_response", "vp9_stream", "foreign", "stored"]
        assert r["stored"] == saved["id"] and r["answer"] == answer(saved) and r["events"] == len(events)


if __name__ == "__main__":
    video()
    http(build())
    print("Verified 12 timelines, 26 contracts, two migrations, both installed workers, 12 TLS exchanges, six SDK readers and cleanup.")
