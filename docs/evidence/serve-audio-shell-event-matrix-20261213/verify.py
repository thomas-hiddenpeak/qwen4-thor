"""Extend the existing per-SDK event matrix with six previously missing audio/shell events."""
import argparse
from base64 import b64decode
import csv
import gzip
import hashlib
import io
import json
import lzma
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit.replay_response_events import replay
from tools.serve_audit.response_event_matrix import changed_field, frames, verify_stream

PRIOR = HERE.parent / "serve-stored-tool-wire-20261212"
AUDIO = HERE.parent / "serve-responses-audio-20261212"
SHELL = HERE.parent / "serve-hosted-shell-output-20261212"
TAGS = {
    "responses_pcm": {"response.audio." + end for end in ("delta", "done", "transcript.delta", "transcript.done")},
    "hosted_shell": {"response.shell_call_output_content.delta", "response.shell_call_output_content.done"},
}


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def corpus():
    cases = {}
    for name, folder, label in (("responses_pcm", AUDIO, "replay"), ("hosted_shell", SHELL, "live")):
        run = read(folder / "execution.json")
        assert run["status"] == "PASSED" and run["ports_free"] and run["exit_code"] == 0
        source = json.loads(gzip.decompress((folder / "wire.json.gz").read_bytes()))
        raw = source[label].encode()
        business = run["business"]
        if name == "responses_pcm":
            request, = [r for r in business["http"] if r["label"] == label]
            assert request["status"] == 200 and request["method"] == "GET" and request["sha256"] == sha(raw)
        else:
            assert business["requests"][label] == sha(raw)
        events = frames(raw)
        verify_stream(events)
        assert TAGS[name] <= {e["type"] for e in events}
        assert events[-1]["response"] == json.loads(source["stored"])
        cases[name] = ("wire", raw, events)
    return cases


def collect(rows, cases, observations):
    sdks = sorted({r["sdk"] for r in rows})
    assert len(sdks) == 6 and set(observations) == set(sdks)
    audio_reads, shell_reads = read(AUDIO / "readers.json"), read(SHELL / "readers.json")
    assert set(audio_reads) == set(shell_reads) == set(sdks)
    selected = {}
    for sdk in sdks:
        actor = observations[sdk]
        assert actor["sdk"] == sdk and set(actor["cases"]) == set(cases)
        for name, (_, _, original) in cases.items():
            row = actor["cases"][name]
            assert row["error"] is None and len(original) == len(row["events"])
            assert row["events"][-1]["value"]["response"]["id"] == original[-1]["response"]["id"]
            types = {}
            for sent, item in zip(original, row["events"], strict=True):
                kind, actual = sent["type"], item["value"]
                assert actual["type"] == kind and actual["sequence_number"] == sent["sequence_number"]
                if kind not in TAGS[name]:
                    continue
                mismatch = changed_field(sent, actual)
                if mismatch:
                    mode = "field_changed:" + mismatch
                elif sdk.startswith("node-"):
                    mode = "js_object"
                elif not item.get("model"):
                    mode = "mapping"
                else:
                    mode = "declared_model" if kind in item["declared_tags"] else "fallback_model"
                types.setdefault(kind, set()).add(mode)
            assert set(types) == TAGS[name]
            device = audio_reads[sdk] if name == "responses_pcm" else shell_reads[sdk]
            assert sdk.endswith("-" + device["version"]) and device["id"] == original[-1]["response"]["id"]
            target = [r for r in original if r["type"] in TAGS[name]]
            if name == "responses_pcm":
                pcm = b64decode("".join(e["delta"] for e in target if e["type"] == "response.audio.delta"), validate=True)
                transcript = "".join(e["delta"] for e in target if e["type"] == "response.audio.transcript.delta")
                assert sha(pcm) == device["sha256"] and len(pcm) == device["bytes"] and transcript == device["transcript"]
                assert [(r["type"], r["sequence"]) for r in device["rows"]] == [(e["type"], e["sequence_number"]) for e in original]
            else:
                assert device["events"] == target
            for kind, modes in types.items():
                selected[kind, sdk] = (name, modes, name == "hosted_shell" and sdk.startswith("python-"))
    return selected


def matrix(cases, observations):
    with (PRIOR / "matrix.csv").open(newline="") as data:
        prior = csv.DictReader(data)
        fields = prior.fieldnames
        rows = list(prior)
    assert len(rows) == len({(row["event"], row["sdk"]) for row in rows}) == 354
    original_wire = {row["event"] for row in rows if row["wire_cases"]}
    assert len(original_wire) == read(PRIOR / "summary.json")["wire_types"] == 49
    selected = collect(rows, cases, observations)
    assert len(selected) == 36
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    modes = {}
    for row in rows:
        key = (row["event"], row["sdk"])
        if key in selected:
            name, seen, compatible = selected[key]
            assert not row["wire_cases"] and row["reader_outcomes"] == "no_capture"
            row = dict(row, wire_cases=name, reader_outcomes=" ".join(sorted(seen)),
                       compatible_reader_cases=name if compatible else row["compatible_reader_cases"])
            modes[row["sdk"] + "/" + row["event"]] = sorted(seen)
        writer.writerow(row)
    tags = {r["event"] for r in rows}
    wired = original_wire | {tag for tag, _ in selected}
    remaining = sorted(tags - wired)
    assert remaining == read(SHELL / "coverage.json")["unobserved"] and len(wired) == 55
    summary = dict(declared_types=len(tags), previous_wire_types=len(original_wire), wire_types=len(wired),
                   added_types=sorted(wired - original_wire), remaining_types=remaining, updated_rows=len(selected),
                   source_frames={k:len(v[2]) for k,v in cases.items()}, stock_http_replays=len(cases)*6,
                   model_starts=0, device_reader_receipts_reused=12, stock_reader_outcomes=modes,
                   prior_matrix_sha256=sha((PRIOR / "matrix.csv").read_bytes()),
                   sources_sha256={k:sha(v[1]) for k,v in cases.items()})
    return output.getvalue().encode(), summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-plan", type=Path, help="Capture two original streams using each installed SDK")
    args = parser.parse_args()
    cases = corpus()
    recordings = HERE / "stock-events.json.xz"
    if args.sdk_plan:
        plan = read(args.sdk_plan)
        versions = sorted(read(AUDIO / "readers.json"))
        obs = replay(cases, versions, plan)
        data, summary = matrix(cases, obs)
        recordings.write_bytes(lzma.compress(json.dumps(obs, sort_keys=True, separators=(",", ":")).encode()))
        (HERE / "matrix.csv").write_bytes(data)
        (HERE / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    else:
        data, summary = matrix(cases, json.loads(lzma.decompress(recordings.read_bytes())))
        assert (HERE / "matrix.csv").read_bytes() == data and read(HERE / "summary.json") == summary
    print("55/59 original wire types, 36 updated SDK rows, 12 loopback requests and zero model starts.")
