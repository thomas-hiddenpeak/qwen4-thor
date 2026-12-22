"""Derive acknowledgement loss and local edits from the #1081 fixtures."""
from copy import deepcopy
import json


def cases(source):
    rows = source["rows"]
    sample = {}

    # Keep the recorded answer, query and result. Check one optional field at a time.
    for key, value in (("status", "completed"), ("name", "read_release_record"),
                       ("id", None), ("namespace", None), ("caller", {"type": "direct"})):
        item = deepcopy(rows["release/key"])
        item["body"]["input"][0][key] = value
        sample["declared-" + key] = item

    # A rejected read cannot supply a revision. Give the parent a matching
    # error contract and generate a typed denial instead of the recorded value.
    schema = dict(type="object", properties={"error": {"type": "string"}},
                  required=["error"], additionalProperties=False)
    for mode in ("get", "key"):
        denied = deepcopy(rows["release/" + mode])
        p, body, reply = denied["source"], denied["body"], denied["reply"]
        first = json.loads(denied["first"].split("data: ")[1])
        for obj in (p["request"], p["resource"], body, reply, first["response"]):
            obj["tools"][0]["output_schema"] = schema
        for obj in (body, reply, first["response"]):
            obj["text"]["format"].update(name="decision", schema=schema)
            obj["instructions"] = "Report the tool error as JSON."
        denied["first"] = "event: response.created\r\ndata: " + json.dumps(first) + "\r\n\r\n"
        denied["answer"] = {"error": "denied"}
        result = ' {"error":"denied"} '
        p["expected"][0]["output"] = result
        target = body["input"][0]
        p["results"][target["call_id"]] = result
        target.update(output=result, name="read_release_record", namespace=None,
                      caller={"type": "direct"}, id=None, status=None)
        reply["output"][0]["content"][0]["text"] = json.dumps(denied["answer"])
        sample["denied-" + mode] = denied
        wrong = deepcopy(denied)
        wrong["reply"]["output"][0]["content"][0]["text"] = '{"error":true}'
        sample["wrong-type-" + mode] = dict(wrong, expected="protocol")
        for key, value in (("name", "other"), ("namespace", "wrong"), ("id", "stored"),
                           ("caller", {"type": "direct", "caller_id": "p"}),
                           ("status", "failed"), ("output", result.strip()),
                           ("call_id", None), ("extra", None)):
            changed = deepcopy(body)
            changed["input"][0][key] = value
            sample["changed-" + mode + "-" + key] = dict(denied, changed=changed, expected="local")

    # The two original video results are in reverse order. Resume at the
    # saved first event or recover by key. Do not rebuild the submitted list.
    for mode in ("resume", "key"):
        item = deepcopy(rows["video/" + mode])
        for part, name in zip(item["body"]["input"], ("video", "version"), strict=True):
            part.update(name=name, status="completed", caller=None)
        sample["video-" + mode] = item
        changed = deepcopy(item["body"])
        changed["input"][0]["name"] = "version"
        sample["swapped-" + mode] = dict(item, changed=changed, expected="local")

    for key, fields, wrong in (
        ("docs", dict(name="read_project_record", namespace="project", id=None, caller=None),
         dict(namespace="other")),
        ("later-async", dict(caller={"type": "direct"}), dict(id=None)),
        ("program", dict(name="read", namespace="docs", status="completed"), dict(caller=None)),
        ("parallel", dict(name="read", namespace=None, status=None), dict(name="other")),
    ):
        item = deepcopy(rows["append/" + key])
        if key == "docs":
            # The old projected fixture copied only the requested effort.
            # Reuse the full native echo for that same effort on this variant.
            model = item["source"]["resource"]
            settings = rows["release/get"]["source"]["resource"]["reasoning"]
            assert model["reasoning"] == {"effort": settings["effort"]}
            model["reasoning"] = deepcopy(settings)
        target = item["body"]["items"][0]
        target.update(fields)
        stored = item["reply"]["data"][0]
        stored.update({k: v for k, v in fields.items() if v is not None or k == "caller"})
        sample["append-" + key] = item
        changed = deepcopy(item["body"])
        changed["items"][0].update(wrong)
        sample["changed-append-" + key] = dict(item, changed=changed, expected="local")
        altered = deepcopy(item)
        altered["reply"]["data"][0]["call_id"] = "unrelated"
        sample["mismatch-append-" + key] = dict(altered, expected="protocol")
    return dict(source, rows=sample)
