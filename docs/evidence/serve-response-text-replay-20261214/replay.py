"""Compare the same native SSE through source readers and SDK deserializers."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TOOLS = HERE.parent / "serve-response-call-identity-20261214"
TLS = HERE.parent / "serve-response-result-binding-20261214"
AUDIO = HERE.parent / "serve-responses-audio-20261212"
sys.path.insert(0, str(TOOLS))
import reader
sys.path.insert(0, str(HERE))
import transport as clients


def matrix():
    rows = {}

    def original(name, wire, request):
        events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: {")]
        assert [ev['sequence_number'] for ev in events] == list(range(len(events)))
        assert events[-1]["type"] == "response.completed" and request["stream"] is True
        rows[name] = dict(events=events, resource=events[-1]['response'], wire=wire, request=request,
                          start=None, lookup=False, valid=True)

    def unpack(path, name):
        return json.loads(gzip.decompress(path.read_bytes()))[name]

    original("project", unpack(TLS / 'http.json.gz', 'nullable'),
             json.loads(unpack(TLS / 'requests.json.gz', 'nullable')))
    original("speech", unpack(AUDIO / 'wire.json.gz', 'replay'),
             dict(stream=True, q4t_audio=dict(format="pcm16", voice="Ryan")))
    assert " MODEL" == rows["project"]["events"][8]["delta"]

    def copy(name, source="project", *, valid=False, start=None, stop=None):
        row = rows[name] = deepcopy(rows[source])
        row.pop("wire", None)
        row.update(valid=valid, start=start, lookup=stop is not None)
        row["events"] = row["events"][0 if start is None else start+1:stop]
        return row

    def event(name, index, source="project"):
        return copy(name, source)["events"][index]

    event("visible-title", 8)["delta"] = " OTHER"
    event("wrong-item", 8)["item_id"] = "msg_other"
    event("wrong-output", 8)["output_index"] = 1
    event("wrong-part", 8)["content_index"] = 1
    event("other-family", 8)["type"] = "response.refusal.delta"
    event("wrong-text-end", 44)["text"] = "other"
    event("wrong-part-end", 45)["part"]["text"] = "other"
    event("wrong-message-end", 46)["item"]["content"][0]["text"] = "other"
    event("wrong-message-id", 46)["item"]["id"] = "msg_other"
    event("changed-start", 3)["part"]["text"] = "prefix"
    event("changed-role", 2)["item"]["role"] = "user"
    event("changed-terminal", 47)["response"]["output"][0]["content"][0]["text"] = "other"
    event("vanished-message", 47)["response"]["output"].clear()
    event("speech-wrong-caption", 4, "speech")["delta"] = "wrong"
    for name, indices in (("no-delta", [8]), ("no-part-start", [3]), ("no-text-done", [44]),
                          ("no-item-done", [46]), ("no-message", list(range(2, 47)))):
        events = copy(name)["events"]
        events[:] = [e for i, e in enumerate(events) if i not in indices]
        for i, ev in enumerate(events):
            ev["sequence_number"] = i
    for label, start, stop in (("lookup", None, 12), ("suffix", 6, None), ("middle", 6, 12)):
        copy(label, start=start, stop=stop, valid=True)
        row = copy(label + "-mismatch", start=start, stop=stop)
        next(ev for ev in row["events"] if ev["sequence_number"] == 8)["delta"] = " OTHER"
    # Keep the wire events distinct from the received terminal and from each other.
    row = copy("refusal", valid=True)
    for ev in row["events"]:
        ev["type"] = ev["type"].replace(".output_text.", ".refusal.")
        if ev["type"].startswith("response.refusal."):
            ev.pop("logprobs", None)
            if "text" in ev:
                ev["refusal"] = ev.pop("text")
        for part in ([ev["part"]] if "part" in ev else ev.get("item", {}).get("content", [])):
            part.update(type="refusal", refusal=part.pop("text"))
            del part["annotations"], part["logprobs"]
    part = row["resource"]["output"][0]["content"][0]
    part.update(type="refusal", refusal=part.pop("text"))
    del part["annotations"], part["logprobs"]
    event("refusal-mismatch", 8, "refusal")["delta"] = " OTHER"
    event("refusal-switched", 44, "refusal").update(type="response.output_text.done", text="other")
    return rows


def read(directory, mode):
    with patch.object(reader, "cases", matrix):
        return reader.read(directory, mode)


def transport():
    rows = matrix()
    for row in rows.values():
        if "wire" not in row:
            row["wire"] = "".join("event: " + ev["type"] + "\r\ndata: " + json.dumps(ev) + "\r\n\r\n"
                                  for ev in row["events"])
        part = next(iter(row["resource"]["output"]), {}).get("content", [{}])[0]
        field = "refusal" if part.get("type") == "refusal" else "text"
        row.update(id=row["resource"]["id"], field=field, text=part.get(field),
                   checkpoint=(row["events"][-1]["sequence_number"] if row["valid"] and not row["lookup"]
                               else row["start"] if row["start"] is not None else 1),
                   lookup=json.dumps(row["resource"]) if row["lookup"] else None)
        del row["resource"], row["events"]
    return rows


if __name__ == "__main__":
    if sys.argv[1] == "sdk":
        result = clients.run(json.loads(Path(sys.argv[2]).read_bytes()), transport())
    else:
        result = read(Path(sys.argv[2]), sys.argv[1])
    print(json.dumps(result, indent=2))
