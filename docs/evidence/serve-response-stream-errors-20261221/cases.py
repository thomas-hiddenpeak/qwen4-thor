"""Assemble immutable native recordings and separately identified stream variants."""
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path("docs/evidence")
COVERAGE = BASE / "serve-responses-event-coverage-20261209"
CAPTURES = BASE / "serve-responses-errors-20261126/cpu-captures.json"
HISTORY = BASE / "serve-historical-event-types-20261209/http.json"


def events(raw):
    return [json.loads(s[6:]) for s in raw.splitlines() if s.startswith("data: ")]


def render(obj):
    return "event: " + obj["type"] + "\r\ndata: " + json.dumps(obj) + "\r\n\r\n"


def inputs():
    spec = (COVERAGE / "sources.json").read_bytes()
    assert sha256(spec).hexdigest() == json.loads((COVERAGE/"receipt.json").read_bytes())["sources_sha256"]
    selected = {}
    for capture in json.loads(spec)["captures"]:
        key = capture["name"]
        if key not in {"stream_error", "function_reasoning", "incomplete"}:
            continue
        path = BASE / capture["path"]
        wire = path.read_bytes()
        assert sha256(wire).hexdigest() == capture["sse_sha256"] == capture["sha256"]
        body = json.loads(path.with_suffix(".request.json").read_bytes())
        selected[key] = wire.decode(), body.get("request", body)
    raw = json.loads(CAPTURES.read_bytes())["sse"]
    assert sha256(raw.encode()).hexdigest() == json.loads(HISTORY.read_bytes())["captures"]["public_failure"]["wire_sha256"]
    selected["legacy"] = raw, dict(model="org/alias", input="fixture", store=True, stream=True)
    selected["failure"] = gzip.decompress((HERE / "failure.wire.gz").read_bytes()).decode(), json.loads((HERE/"failure.request.json").read_bytes())
    return selected


def rows():
    data = inputs()
    tool = data["function_reasoning"][0]
    fault = data["stream_error"][0]
    failure = data["legacy"][0]
    last = events(fault)[-1]
    assert last["code"] == "object_commit_unknown" and last["sequence_number"] == 16
    assert events(tool)[-1]["type"] == "response.completed"
    prefix = tool[:tool.index("event: response.completed")]
    early = dict(type="error", code="server_error", message="subscriber failed", param=None, sequence_number=0)
    before = dict(early, sequence_number=126)
    late = dict(early, sequence_number=127)
    # The CPU recording was never stored. Keep the original as a direct
    # reader control. Change only store for the simulated GET resource.
    frames = events(failure)
    assert frames[-1]["response"]["store"] is False
    for frame in frames:
        if "response" in frame:
            frame["response"]["store"] = True
    variants = {
        "ordinary_error": ("stream_error", fault),
        "resume_error": ("stream_error", fault.split("\r\n\r\n", 2)[2]),
        "early_error": ("stream_error", render(early)),
        "legacy_projection": ("legacy", "".join(map(render, frames))),
        "failed": ("failure", data["failure"][0]),
        "resume_failed": ("failure", data["failure"][0].split("\r\n\r\n", 2)[2]),
        "incomplete": ("incomplete", data["incomplete"][0]),
        "complete": ("function_reasoning", tool),
        "resume_complete": ("function_reasoning", tool.split("\r\n\r\n", 2)[2]),
        "eof": ("function_reasoning", prefix),
        "partial": ("function_reasoning", tool[:-3]),
        "drop": ("function_reasoning", prefix),
        "late_drop": ("function_reasoning", tool),
        "pending_error": ("function_reasoning", prefix + render(before)),
        "late_error": ("function_reasoning", tool + render(late)),
        "after_done": ("function_reasoning", tool + "data: [DONE]\r\n\r\n" + render(late)),
        "subscriber_error": ("function_reasoning", prefix + render(dict(before, sequence_number=125))),
        "wrong_error_sequence": ("function_reasoning", prefix + render(late)),
        "wrong_suffix_sequence": ("function_reasoning", prefix + render(dict(before, sequence_number=124))),
        "resume_subscriber": ("function_reasoning", render(dict(before, sequence_number=1))),
        "resume_stale": ("function_reasoning", render(dict(before, sequence_number=0))),
        "resume_skip": ("function_reasoning", render(dict(before, sequence_number=3))),
        "duplicate_diagnostic": ("function_reasoning", prefix + render(dict(before, error={"message":"conflicting"}))),
        "first_malformed": ("function_reasoning", render(dict(early, code=False, response_id="resp_wrong"))),
        "flat_untyped": ("function_reasoning", prefix + "event: error\r\ndata: " +
                         json.dumps({k:v for k,v in before.items() if k!="type"}) + "\r\n\r\n"),
        "legacy_nested": ("function_reasoning", prefix + 'event: error\r\ndata: {"error":{"message":"legacy"}}\r\n\r\n'),
        "malformed_code": ("function_reasoning", prefix + render(dict(before, code=[]))),
        "malformed_message": ("function_reasoning", prefix + render(dict(before, message=7))),
        "malformed_param": ("function_reasoning", prefix + render(dict(before, param=False))),
        "missing_message": ("function_reasoning", prefix + render({k:v for k,v in before.items() if k!="message"})),
        "missing_sequence": ("function_reasoning", prefix + render({k:v for k,v in before.items() if k!="sequence_number"})),
        "nullable": ("function_reasoning", prefix + render(dict(before,code=None))),
        "optional": ("function_reasoning", prefix + render({k:v for k,v in before.items() if k not in ("code","param")})),
    }
    for name, (key, raw) in variants.items():
        source, body = data[key]
        head = events(source)
        for beta in (False, True):
            yield name + ("/beta" if beta else "/ordinary"), dict(
                rid=head[0]["response"]["id"], body=body, wire=raw, beta=beta,
                prefix=head[:2] if name.startswith("resume_") else [],
                drop=name in ("drop","late_drop"))

    for name in ("ordinary_error", "failed", "complete", "late_drop", "malformed_message", "duplicate_diagnostic",
                 "malformed_code", "late_error", "first_malformed", "flat_untyped", "legacy_nested"):
        key, raw = variants[name]
        source, body = data[key]
        for beta in (False, True):
            yield "lookup_" + name + ("/beta" if beta else "/ordinary"), dict(
                rid=events(source)[0]["response"]["id"], body=body, wire=raw, beta=beta,
                prefix=[], drop=name=="late_drop", lookup=True,
                capabilities={"responses":{"creation_receipt":dict(header="Idempotency-Key", requires_store=True,
                    lookup_field="q4t_replay_only", lookup_value=True,
                    recovery="retrieve_original_resource_or_stream", missing_receipt="stored_write_outcome_unknown")}})


def sdks():
    return set(json.loads((COVERAGE / "sources.json").read_bytes())["sdk_versions"])

def review():
    source, body = inputs()["function_reasoning"]
    initial, active = events(source)[:2]
    rid = initial["response"]["id"]
    wire = render(initial) + render(active)
    bad = render(dict(type="error", message=7, sequence_number=2))
    nested = {"error":{"message":"legacy","code":"server_error","param":None}}
    cases = {}
    for tag, name in [("unnamed",""), ("message","event: message\r\n")]:
        for label, item in [("valid",nested), ("bad",{"error":{"code":[],"message":123}}),
                            ("mixed",dict(nested, message="conflict"))]:
            cases[tag+"_"+label] = wire + name + "data: " + json.dumps(item) + "\r\n\r\n"
    cases["mixed_progress"] = render(initial) + render(dict(active, **nested))
    cases["wrong_id"] = render(dict(initial, response=dict(initial["response"], id="msg_other"))) + render(
        dict(type="error", sequence_number=1, message=7))
    cases["long_id"] = render(dict(initial, response=dict(initial["response"], id="resp_"+"a"*124))) + bad
    cases["wrong_object"] = render(dict(initial, response=dict(initial["response"], object="message")))
    cases["wrong_sequence"] = render(dict(initial, sequence_number=1))
    cases["wrong_status"] = render(dict(initial, response=dict(initial["response"], status="completed")))
    cases["wrong_metadata"] = render(dict(initial, response=dict(initial["response"], metadata={"test":"other"})))
    cases["second_bad"] = wire + bad
    cases["later_mismatch"] = render(initial) + render(dict(active,response=dict(active["response"],id="resp_other")))
    for name,row in rows():
        if name.split("/")[0] not in ("ordinary_error","lookup_ordinary_error"):
            continue
        lookup = bool(row.get("lookup"))
        for label, exchange in cases.items():
            for known in ((True,False) if lookup else (True,)):
                key = ("by_key_known" if known else "by_key") if lookup else "by_id"
                yield "/".join((label,key,name.split("/")[-1])),dict(row,rid=rid,body=body,wire=exchange,known=known)

def late():
    for name,row in rows():
        if not name.startswith("lookup_failed/"):
            continue
        frames = events(row["wire"])
        resource = dict(frames[-1]["response"], id="resp_unverified")
        invalid = dict(resource, error=None)
        diagnostic = render(dict(type="error", sequence_number=1, code="object_commit_unknown",
                                 message="read previous response", param=None))
        terminal = dict(frames[-1], sequence_number=0)
        missing = render(dict(terminal,response=invalid))
        for label,raw,known in (
            ("invalid",missing,False),
            ("unconfirmed",missing+diagnostic,False),
            ("same_known",missing+diagnostic,True),
            ("before_eof",render(dict(terminal,response=resource))+diagnostic,False),
            ("after_progress",render(frames[0])+diagnostic,False),
            ("no_progress",render(dict(type="error", sequence_number=0, code="object_commit_unknown",
                                        message="read previous response", param=None)), False),
        ):
            yield label+"/"+name.split("/")[-1],dict(row,wire=raw,known=known,
                rid=resource["id"] if known else row["rid"])
