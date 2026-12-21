"""Check stream decisions, SDK routes, provenance, and visible cursor positions offline."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import sys
from urllib.parse import parse_qsl, urlsplit

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here),str(root)]
import cases
from tools.serve_responses import stream_client as reader

BAD = {"wrong_error_sequence","wrong_suffix_sequence","resume_skip","resume_stale",
       "first_malformed","flat_untyped","malformed_message","malformed_code","malformed_param",
       "missing_message","missing_sequence","duplicate_diagnostic"}
PROTOCOL = {"legacy_projection":"Response tool limits differ from request",
            "eof":"Stream ended before a terminal response",
            "partial":"Incomplete recovery event", "after_done":"Event after SSE end marker"}


def load(name):
    return json.loads(gzip.decompress((here/(name+".json.gz")).read_bytes()))


def check_sources():
    proof = json.loads((here/"readback.json").read_bytes())
    previous = json.loads((here.parent/"serve-response-checkpoint-identity-20261221/readback.json").read_bytes())
    assert proof["previous_archive_sha256"] == previous["final_archive_sha256"]
    assert proof["files"].keys() == previous["files"].keys() and len(proof["files"]) == 8
    assert set(proof["changed"]) == {"tools/serve_responses/stream_client."+s for s in ("py","mjs")}
    for name, value in proof["files"].items():
        assert sha256((root/name).read_bytes()).hexdigest() == value
        assert (value != previous["files"][name]) == (name in proof["changed"])
    ref = json.loads((here.parent/"serve-response-sdk-error-index-20261221/host-link.json").read_bytes())
    link = json.loads((here/"host-link.json").read_bytes())
    assert link["inputs"] == {"probe.cpp":sha256((here/"probe.cpp").read_bytes()).hexdigest()}
    assert all(link[k] == ref[k] for k in ("manifest","linked","engine"))
    assert len(link["linked"]) == 14 and len(bytes.fromhex(link["binary"])) == 32
    data = cases.inputs()
    events = cases.events(data["failure"][0])
    assert [e["sequence_number"] for e in events] == list(range(5))
    failed = events[-1]["response"]
    assert failed["status"] == "failed" and failed["store"] is True
    assert failed["output"][0]["arguments"] == "{" and failed["output"][0]["status"] == "incomplete"
    assert events[-1]["type"] == "response.failed" and not any(e["type"].endswith(".done") for e in events)
    assert reader.read_response_terminal(cases.events(data["legacy"][0]))["status"] == "failed"
    partial = cases.events(gzip.decompress((here/"missing-tools.wire.gz").read_bytes()).decode())
    assert "tools" not in partial[0]["response"] and events[0]["response"]["tools"]
    for bound, position in ((False,15),(True,1)):
        cursor = reader.ResponseStreamCursor()
        wire, request = data["stream_error"]
        try:
            reader.read_response_terminal(cases.events(wire), request=request if bound else None, cursor=cursor)
        except reader.ResponseStreamError as exc:
            assert exc.code == "object_commit_unknown" and exc.sequence_number == 16
            assert cursor.sequence_number == position and not cursor.terminal
        else:
            raise AssertionError("lost recorded error")
    assert json.loads((here/"units.json").read_bytes()) == {
        "python":{"exit_code":0,"tests":382},"node":{"exit_code":0,"tests":373}}
    runpy.run_path(str(here.parent/"serve-response-stream-end-20261221/verify.py"))["regression"](load("repeat"))


def expect(name, tag, row, current):
    rid = row["rid"]
    key = name.removeprefix("lookup_")
    sdk_error = tag == "node-7.47.0"
    if key in BAD and current:
        bound = None if name == "lookup_first_malformed" else rid
        return ["ResponseStreamProtocolError","Invalid recovery event",bound]
    if key in PROTOCOL:
        return ["ResponseStreamProtocolError", PROTOCOL[key], rid]
    if key in ("drop","late_drop"):
        kind = "TypeError" if tag.startswith("node") else "ReadError" if tag.startswith("python-2") else "APIConnectionError"
        return ["lost",kind]
    if key in ("complete","resume_complete"):
        return ["completed",["call_" + rid + "_0"],None,None,None]
    if key in ("failed","resume_failed"):
        return ["failed",[],"server_error","explicit_cancel",None]
    if key == "incomplete":
        return ["incomplete",[],None,None,"max_output_tokens"]
    if key in ("duplicate_diagnostic","legacy_nested"):
        msg = "legacy" if key == "legacy_nested" else "conflicting"
        return ["APIError",None,msg,None,None,None]
    if key == "flat_untyped" and not sdk_error:
        return ["ResponseStreamProtocolError","Missing response event type",rid]
    last = cases.events(row["wire"])[-1]
    msg = str(last.get("message", json.dumps(last,separators=(",",":")) if sdk_error else "Responses stream error"))
    bound = None if sdk_error or name == "lookup_first_malformed" else rid
    return ["APIError" if sdk_error else "ResponseStreamError",last.get("code"),msg,
            last.get("param"),last.get("sequence_number"),bound]


def check_review():
    before, after = load("review-first"), load("review-after")
    assert before.keys() == after.keys() == cases.sdks()
    data = dict(cases.review())
    assert len(data) == 90
    nested = {"message_bad","message_mixed","unnamed_bad","unnamed_mixed","mixed_progress"}
    identity = {"wrong_id","long_id"}
    initial = identity | {"wrong_status","wrong_sequence","wrong_object","wrong_metadata"}
    known = {"wrong_status":"Progress event and resource status differ",
             "wrong_sequence":"Unexpected response event sequence",
             "wrong_object":"Invalid progress response snapshot",
             "wrong_metadata":"Response metadata differs from original operation",
             "later_mismatch":"Response ID changed in stream"}
    counts = Counter()
    for tag, modes in after.items():
        assert modes.keys() == before[tag].keys() == ({"node"} if tag.startswith("node-") else {"sync","asynchronous"})
        for mode, results in modes.items():
            assert data.keys() == results.keys() == before[tag][mode].keys()
            for label, row in data.items():
                name, entry, selector = label.split("/")
                rid = row["rid"]
                old = before[tag][mode][label]
                target, info, seq, terminal, closed = results[label]
                path = urlsplit(target)
                params = {"beta":"true"} if selector == "beta" else {}
                by_id = entry == "by_id"
                if by_id:
                    params["stream"] = "true"
                assert path.path == "/v1/responses" + ("/" + rid if by_id else "")
                assert not path.scheme and not path.netloc and not path.fragment
                assert sorted(parse_qsl(path.query,keep_blank_values=True)) == sorted(params.items())
                if by_id:
                    assert seq == (None if name in initial else 0 if name in {"mixed_progress","later_mismatch"} else 1)
                    assert terminal is False
                else:
                    assert seq is terminal is None
                assert closed == 1 and old[0] == target and old[2:] == [seq,terminal,closed]
                unknown = entry == "by_key"
                if name.endswith("_valid"):
                    assert info == old[1] == ["APIError","server_error","legacy",None,None,None]
                    counts["legacy"] += 1
                    continue
                reason = "Invalid stored Response identity" if name in identity else known.get(name,"Invalid recovery event")
                assert info == ["ResponseStreamProtocolError",reason,None if unknown and name in initial else rid]
                if name in nested:
                    assert old[1][0] == "APIError" and old[1][3:] == [None,None,None]
                    if name.endswith("_bad"):
                        assert old[1][1] == ("[]" if tag.startswith("python-3") else [])
                        assert old[1][2] == ("123" if tag.startswith("node") else "An error occurred during streaming")
                    else:
                        assert old[1][1:3] == ["server_error","legacy"]
                    counts["nested"] += 1
                elif unknown and name in initial - {"wrong_metadata"}:
                    first = cases.events(row["wire"])[0]["response"]
                    assert old[1][0] == "ResponseStreamProtocolError" and old[1][-1] == first["id"]
                    counts["removed"] += 1
                elif name in identity:
                    assert old[1] == ["ResponseStreamProtocolError","Response ID changed in stream",rid]
                    counts["earlier"] += 1
                else:
                    assert old[1] == info
                    counts["same"] += 1
    assert counts == dict(nested=300,removed=100,earlier=80,legacy=120,same=300)
    print("900 review pairs, 300 nested rejections and 100 untrusted IDs removed")


def check_late():
    before, after = load("late-first"), load("late-after")
    assert before.keys() == after.keys() == cases.sdks()
    data = dict(cases.late())
    assert len(data) == 12
    changed = total = 0
    for tag, modes in after.items():
        assert modes.keys() == before[tag].keys() == ({"node"} if tag.startswith("node-") else {"sync","asynchronous"})
        for mode, results in modes.items():
            assert data.keys() == results.keys() == before[tag][mode].keys()
            for key, result in results.items():
                name,selector = key.split("/")
                old = before[tag][mode][key]
                path = "/v1/responses" + ("?beta=true" if selector=="beta" else "")
                assert result[0] == old[0] == path and result[2:] == old[2:] == [None,None,1]
                if name == "invalid":
                    assert result[1] == old[1] == ["ResponseStreamProtocolError","Invalid response failure details",None]
                else:
                    raw = tag == "node-7.47.0"
                    rid = {"same_known":"resp_unverified","after_progress":"resp_failure"}.get(name)
                    if raw:
                        rid = None
                    expected = ["APIError" if raw else "ResponseStreamError","object_commit_unknown",
                                "read previous response",None,0 if name=="no_progress" else 1,rid]
                    assert result[1] == expected
                    if not raw and name in ("unconfirmed","before_eof"):
                        expected[-1] = "resp_unverified"
                        changed += 1
                    assert old[1] == expected
                total += 1
    assert total == 120 and changed == 36
    print("120 late error pairs, 36 unconfirmed IDs removed")


def matrix():
    old, new = load("before"), load("after")
    rows = dict(cases.rows())
    assert len(rows) == 88 and old.keys() == new.keys() == cases.sdks()
    totals, output = Counter(), []
    for tag in sorted(new):
        modes = ["node"] if tag.startswith("node-") else ["sync","asynchronous"]
        for side in (old,new):
            assert set(modes) == side[tag].keys()
            assert side[tag][modes[0]] == side[tag][modes[-1]]
            assert side[tag][modes[0]].keys() == rows.keys()
        for sample,row in rows.items():
            name, selector = sample.split("/")
            key = name.removeprefix("lookup_")
            lookup = name != key
            sent = old[tag][modes[0]][sample]
            result = new[tag][modes[0]][sample]
            target = urlsplit(result[0])
            query = {"beta":"true"} if row["beta"] else {}
            if not lookup:
                query["stream"] = "true"
            if row["prefix"]:
                query["starting_after"] = "1"
            assert target.path == "/v1/responses" + ("" if lookup else "/" + row["rid"])
            assert not target.scheme and not target.netloc and not target.fragment
            assert sorted(parse_qsl(target.query,keep_blank_values=True)) == sorted(query.items())
            position = {"complete":126,"resume_complete":126,"failed":4,"resume_failed":4,"incomplete":8,
                        "early_error":None,"first_malformed":None,"legacy_projection":None}.get(key,1)
            terminal = position in (126,4,8)
            if lookup:
                position = terminal = None
            for current,entry in enumerate((sent,result)):
                expected = [result[0],expect(name,tag,row,current),position,terminal,1]
                assert json.dumps(entry) == json.dumps(expected), (sample,tag,entry,expected)
            assert (sent != result) == (key in BAD)
            source, outcome = sent[1][0], result[1][0]
            totals["changed" if sent != result else "same"] += len(modes)
            if outcome == "ResponseStreamProtocolError" and source in ("ResponseStreamError","APIError"):
                totals["reclassified"] += len(modes)
            if lookup:
                totals["lookup"] += len(modes)
            output.append(dict(scenario=key,method="POST lookup only" if lookup else "GET",
                               selector=selector,sdk=tag,modes=" ".join(modes),before=source,after=outcome,
                               changed="yes" if sent != result else "no",cursor=position,terminal=terminal,
                               client_calls=len(result[1][1]) if outcome == "completed" else 0))
    assert totals == {"changed":340,"same":540,"reclassified":304,"lookup":220}
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(output[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(output)
    return stream.getvalue()


if __name__ == "__main__":
    check_sources()
    check_review()
    check_late()
    assert matrix().encode() == (here/"matrix.csv").read_bytes()
    print("880 pairs, 304 reclassified, 36 diagnostic differences, 540 identical, 755 reader tests")
