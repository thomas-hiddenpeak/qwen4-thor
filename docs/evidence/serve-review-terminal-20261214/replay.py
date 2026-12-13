"""Compare captured Q4T Chat review receipts with damaged derivatives, offline."""
from copy import deepcopy
from email.message import Message
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = HERE.parent / "serve-chat-moderation-business-20261117"
REPORT = "moderation"
COST = "q4t_moderation_usage"


def cases():
    path = ARCHIVE / "business.tar.gz"
    assert sha256(path.read_bytes()).hexdigest() == json.loads(
        (ARCHIVE / "acceptance.json").read_bytes())["archive_sha256"]
    rows = {}
    with tarfile.open(path) as archive:
        root = "modern-business-01/execution/"

        def capture(name):
            return archive.extractfile(name + ".wire").read().decode()

        def request(name):
            return json.load(archive.extractfile(root + name + "-request.json"))

        plain, stream = request("scored-choices"), request("approved-sse")
        blocked = request("blocked-input")
        assert not plain["stream"] and stream["stream"]
        for prefix, names in [
            (root, ["scored-choices", "approved-sse", "stored-approved", "blocked-input"]),
            ("retained-business-01/execution/", ["approved-sse", "stored-approved"]),
            ("profiles-01/", ["primary-blocked", "primary-blocked-stored",
                              "restart-primary-blocked-stored"])]:
            for name in names:
                raw = capture(prefix + name)
                if name == "approved-sse":
                    body = stream
                    event, = [json.loads(line[6:]) for line in raw.splitlines()
                              if line.startswith("data: {") and '"moderation"' in line]
                else:
                    body = (plain if name == "scored-choices" else blocked if "blocked" in name
                            else dict(stream, stream=False))
                    if name == "stored-approved":
                        body.pop("stream_options")
                    event = json.loads(raw)
                rows[prefix + name] = dict(body=body, wire=raw, reports=event[REPORT],
                    usage=event[COST], valid=True, original=True)
        good = json.loads(capture(root + "scored-choices"))
        filtered = json.loads(capture(root + "blocked-input"))
        seq = [json.loads(line[6:]) for line in capture(root + "approved-sse").splitlines()
               if line.startswith("data: {")]
    choices, terminal, counts = seq[:-2], seq[-2], seq[-1]
    assert terminal["choices"] == [] and terminal[COST]["model_steps"] == 2

    def add(name, value, body=plain, valid=False):
        if isinstance(value, list):
            raw = "".join("data: " + json.dumps(item) + "\r\n\r\n" for item in value)
            raw += "data: [DONE]\r\n\r\n"
        else:
            raw = json.dumps(value)
        rows[name] = dict(body=body, wire=raw, valid=valid, original=False)

    for label, original in [("json", good), ("sse", terminal)]:
        def change(name, obj):
            if label == "json":
                add(label + "-" + name, obj)
            else:
                add(label + "-" + name, choices + [obj, counts], stream)
        for key in [COST, REPORT]:
            change("no-" + key, {k: v for k, v in original.items() if k != key})
        for key, value in [("output_tokens", 1025), ("model_steps", 3), ("model_steps", 1),
                           ("input_tokens", 0), ("output_tokens", 0), ("input_tokens", -1)]:
            change(key + str(value), dict(original, q4t_moderation_usage=dict(
                original[COST], **{key: value})))
        for mutation in ["partial", "duplicate", "false-summary", "unexpected-category", "mixed-model"]:
            broken = deepcopy(original)
            out = broken[REPORT]["output"]
            hit = out["results"][0]
            if mutation == "partial":
                for k in ["categories", "category_scores", "category_applied_input_types"]:
                    del hit[k]["violence"]
            elif mutation == "duplicate":
                out["results"].append(deepcopy(hit))
            elif mutation == "false-summary":
                hit["flagged"] = not hit["flagged"]
            elif mutation == "unexpected-category":
                for k in ["categories", "category_scores", "category_applied_input_types"]:
                    hit[k]["unknown"] = hit[k].pop("violence")
            else:
                out["model"] = hit["model"] = "other"
            change(mutation, broken)
    clean = {k: v for k, v in good.items() if k not in (REPORT, COST)}
    add("json-dropped", clean)
    add("json-unrequested", clean, dict(plain, moderation=None), True)
    add("sse-dropped", choices + [counts], stream)
    add("sse-unrequested", choices + [counts], dict(stream, moderation=None), True)
    add("sse-review-on-choice", choices[:-1] + [dict(choices[-1],
        moderation=terminal[REPORT], q4t_moderation_usage=terminal[COST]), counts], stream)
    add("sse-extra-cost", choices + [terminal, dict(counts, q4t_moderation_usage=terminal[COST])], stream)
    add("sse-duplicate-terminal", choices + [terminal, terminal, counts], stream)
    add("sse-combined", choices + [dict(terminal, usage=counts["usage"])], stream, True)
    silent = dict(stream, stream_options=dict(include_usage=False))
    add("sse-no-usage", choices + [terminal], silent, True)
    extra = deepcopy(choices)
    for chunk in extra:
        chunk["choices"][0]["index"] = 1
    add("sse-late-choice", choices + [terminal] + extra, dict(silent, n=2))
    add("sse-early-terminal", choices[:-1] + [terminal, choices[-1], counts], stream)
    add("json-unfiltered", dict(filtered, choices=good["choices"]), blocked)
    leak = deepcopy(filtered)
    leak["choices"][0]["message"]["content"] = "unexpected"
    add("json-leak", leak, blocked)
    error = dict(type="error", code="unavailable", message="Unavailable")
    failed = dict(good, moderation=dict(good[REPORT], output=error))
    add("json-score-error", failed, plain, True)
    add("json-block-error", failed, dict(plain, moderation=blocked[REPORT]))
    add("json-empty-error", dict(failed, moderation=dict(failed[REPORT],
        output=dict(error, message=""))))
    return rows


def python(rows):
    import chat_client as chat
    result = {}
    for name, row in rows.items():
        body = row["body"]
        value = row["wire"].encode()
        raw = io.BytesIO(value)
        raw.status = 200
        raw.headers = Message()
        raw.headers["Content-Type"] = "text/event-stream" if body.get("stream") else "application/json"
        client = chat.ChatClient("http://127.0.0.1/v1")
        out = io.BytesIO()
        with patch.object(client, "_post", return_value=raw) as post:
            try:
                response = client.complete(body, sink=out.write)
            except chat.ProtocolError:
                result[name] = "rejected"
            else:
                if row.get("reports"):
                    assert response.moderation == row["reports"] and response.q4t_moderation_usage == row["usage"]
                result[name] = "accepted"
        post.assert_called_once()
        assert value.startswith(out.getvalue()) and out.tell() > 0
        if row["valid"]:
            assert out.getvalue() == value
    return result


def main():
    root = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(root / "tools/examples"))
    rows = cases()
    outcomes = dict(python=python(rows))
    for sdk, version in zip(sys.argv[2:], ["7.47.0", "6.34.0"]):
        raw = subprocess.check_output(["node", HERE / "reader.mjs", root, sdk, version],
                                      input=json.dumps(rows).encode(), timeout=45)
        outcomes["node-" + version] = json.loads(raw)
    print(json.dumps(dict(clients=outcomes, expected={k: "accepted" if v["valid"]
        else "rejected" for k, v in rows.items()}, originals={k: sha256(v["wire"].encode()).hexdigest()
        for k, v in rows.items() if v["original"]}), indent=2))


if __name__ == "__main__":
    main()
