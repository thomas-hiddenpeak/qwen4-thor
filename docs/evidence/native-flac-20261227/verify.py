"""Verify the stage receipts without touching a service or a GPU."""
from pathlib import Path
import hashlib
import json
import re

if not __debug__:
    raise SystemExit('Assertions required')


def read(name):
    return json.loads((Path(__file__).resolve().parent/name).read_bytes())


def check_lease(row, success):
    assert row['status'] == ('COMPLETED' if success else 'COMMAND_FAILED')
    assert (row['child_returncode'] == 0) is success
    assert row['compute_backend'] == 'nvml' and not row['performance_acceptance']
    assert row['released'] and row['lease_inherited_by_child']
    worker = row['nvml_session']
    assert worker['status'] == 'OK' and worker['worker_reaped'] and not worker['worker_returncode']
    assert worker['completed_queries'] == worker['queries'] > 0


def check_build(row):
    assert set(row['programs']) == {'q4t', 'q4t-guardian', 'q4t-ingress',
        'q4t-cuda-probe', 'q4t-resource-enter', 'q4t-resource-control'}
    for digest in row['programs'].values():
        assert re.fullmatch('[0-9a-f]{64}', digest)


host, samples, business = [read(f"{x}.json") for x in ("host", "samples", "business")]
assert host["inventory"] == 42
initial = host["initial"]
assert initial == dict(passed=3, failed="speech_stream_output_budget_thread_failure_and_empty_eof_are_bounded")
assert initial["failed"] in host["full"]["tests"]
for label, count in (("full", 26), ("isolated", 5)):
    row = host[label]
    assert row["gstreamer_headers"] == (label == "full")
    assert len(set(row["tests"])) == count and re.fullmatch("[0-9a-f]{64}", row["executable_sha256"])
    assert "speech_native_flac_full_scale_short_blocks_and_frame_numbers" in row["tests"]
assert host["full"]["executable_sha256"] != host["isolated"]["executable_sha256"]
assert set(host["isolated"]["tests"]) < set(host["full"]["tests"])
root = Path(__file__).resolve().parents[3]/"src/server"
files = [hashlib.sha256((root/("speech_flac."+ext)).read_bytes()).hexdigest() for ext in ("h", "cpp")]
assert samples["source"] == hashlib.sha256(":".join(files).encode()).hexdigest()
assert samples["decoders"] == ["FFmpeg", "SoX"]
assert [r["samples"] for r in samples["records"]] == [
    1, 2, 15, 16, 255, 256, 1023, 1024, 1025, 2049, 4096, 131073, 2098177, 24000, 72000]
for item in samples["records"]:
    assert all(re.fullmatch("[0-9a-f]{64}", item[key]) for key in ("input", "output"))
    assert 42 < item["size"] <= 42 + item["samples"] * 2 + 16 * ((item["samples"]+1023)//1024)
check_lease(business, True)
check_build(business)
result = business["result"]
assert business["direct"] == ["entry", "resource", "guardian", "ingress", "engine"]
assert result["starts"] == 1 and result["engine"] == business["programs"]["q4t"]
assert result["tts"]["model"] == "qwen3-tts-12hz-1.7b-customvoice"
audio, stream = result["speech"]
assert (audio["wire"], audio["mime"]) == ("audio", "audio/flac")
assert (stream["wire"], stream["mime"]) == ("sse", "text/event-stream")
for key in ("http", "output_sha256", "raw_sha256", "output_bytes", "samples"):
    assert audio[key] == stream[key]
assert audio["http"] == 200 and audio["samples"] == 61440 and audio["output_bytes"] == 66354
assert stream["events"] == 61 and stream["usage"] == dict(input_tokens=23, output_tokens=513, total_tokens=536)
assert result["chat"] == dict(http=200, answer="42", finish="stop", ready=True)
assert result["postflight"] == dict(installed_unchanged=True, ports_free=True, returncode=0)
print("PASS native FLAC, 15 independent PCM comparisons and HTTP audio, SSE and Chat")
