"""Reuse known cut points and raw project records. No live service."""
import json
from copy import deepcopy
from pathlib import Path
import sys

root = Path("docs/evidence")
base = root / "serve-constrained-function-arguments-20261221"
sys.path.insert(0, str(base))
import cases
import ordering


def wire(events):
    return "".join("event: " + e["type"] + "\r\ndata: " + json.dumps(e) + "\r\n\r\n" for e in events)


def scenarios():
    streams = {row["name"]:ordering.setup(row)[2] for row in ordering.rows()}
    result = ordering.cuts()
    for name, item in result.items():
        item["full"] = wire(streams[name.split("/")[0]])
    # Exact GET event data and only the original application request. No
    # deployment settings or original HTTP headers enter a client.
    p = root / "serve-prompts-business-20261110"
    saved = (p/"background-replay.wire").read_bytes().decode()
    request = json.loads((p/"background-tool.request.json").read_bytes())["request"]
    dispatch = [json.loads(line[5:]) for line in saved.splitlines() if line.startswith("data:")]
    answer = dispatch[-1]["response"]
    call, = answer["output"]
    assert len(dispatch) == 31 and call["type"] == "function_call"
    for beta in (False, True):
        mode = "beta" if beta else "ordinary"
        item = cases.project_cases()["answer-numeric-" + mode]
        item["full"] = cases.project_cases()["answer-stream-" + mode]["wire"]
        result["project-answer-" + mode] = item
        result["project-call-" + mode] = dict(body=request, beta=beta, mode="numeric",
            rid=answer["id"], wire=wire(dispatch[-1:]), full=saved, saved=json.dumps(answer),
            after=dispatch[-2]["sequence_number"], calls=[call["call_id"]])
        # First read a valid suffix. Then reply to a separate full GET with
        # altered records, including a valid stream for a different call.
        valid = "file-next-ok-" + mode
        row = next(x for x in ordering.rows() if x["name"] == valid)
        body, reply, events, _ = ordering.setup(row)
        last = len(events)-1
        for tag in ("gap", "other-id", "call", "arguments", "suffix", "cut", "late", "short"):
            changed = deepcopy(events)
            if tag == "gap":
                del changed[3]
            elif tag == "other-id":
                for event in changed:
                    if "response" in event:
                        event["response"]["id"] = "resp_other"
            elif tag == "call":
                for event in changed:
                    if event.get("item", {}).get("call_id") == "call_docs":
                        event["item"]["call_id"] = "call_other"
                changed[-1]["response"]["output"][-1]["call_id"] = "call_other"
            elif tag == "arguments":
                changed = streams["file-next-missing-" + mode]
            elif tag == "suffix":
                changed = [changed[-1]]
            elif tag == "cut":
                changed.pop()
            elif tag == "late":
                changed.append(changed[-1])
            elif tag == "short":
                del changed[1]
                changed = [dict(e,sequence_number=i) for i,e in enumerate(changed)]
            result["invalid-" + tag + "-" + mode] = dict(body=dict(body, model=reply["model"], stream=True,store=True),
                mode="numeric", rid=reply["id"], after=last-1, beta=beta, full=wire(changed),
                wire=wire(events[-1:]), saved=json.dumps(reply), calls=["call_docs"])
    return result


def indexed():
    """Capture transport details at the last cut, plus recorded and altered results."""
    out = {}
    for name, item in scenarios().items():
        case = name.split("/")[0]
        if "/" in name:
            if item["mode"] != "numeric" or item["after"] != item["last"] - 1 or "-missing-" not in case:
                continue
        elif case.startswith("invalid-") and not case.startswith(("invalid-call-", "invalid-arguments-")):
            continue
        assert case not in out
        out[case] = dict(item, trace=True)
    assert len(out)==16
    return out


def review():
    """Check prompt auto, terminal-only echoes, and progress at an earlier cut."""
    source = scenarios()
    result = {}
    for mode in ("ordinary", "beta"):
        item = source["project-call-"+mode]
        frames = [json.loads(line[5:]) for line in item["full"].splitlines() if line.startswith("data:")]
        for event in frames:
            if "response" in event:
                event["response"]["tool_choice"] = "auto"
        for label in ("good", "no-events", "other-parent", "other-conversation", "other-model",
                      "other-time", "good-progress", "shifted", "projected"):
            full = deepcopy(frames)
            prefix = label in ("good-progress","shifted","projected")
            if label == "no-events":
                full[3:-1] = [dict(type="response.aux", sequence_number=i) for i in range(3,30)]
            elif label == "shifted":
                del full[1]
                full = [dict(e,sequence_number=i) for i,e in enumerate(full)]
            elif label == "projected":
                full = [*full[:3],dict(full[-1],sequence_number=3)]
            elif label in ("other-parent","other-conversation"):
                for event in full:
                    if "response" in event:
                        if label == "other-parent":
                            event["response"]["previous_response_id"] = "resp_other"
                        else:
                            event["response"]["conversation"] = dict(id="conv_other")
            elif label == "other-time":
                full[0]["response"]["created_at"] = 0
            elif label == "other-model":
                full[0]["response"]["model"] = "other"
            original = frames[:3] if prefix else frames[-1:]
            result[label+"-"+mode] = dict(item,wire=wire(original),full=wire(full),after=None if prefix else 29)
    return result
