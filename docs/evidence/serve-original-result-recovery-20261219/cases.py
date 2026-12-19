"""Start from actual successful appends and alter just the relevant fields."""
from copy import deepcopy
import json
import sys


def rows(samples):
    original = samples["explicit"]["reply"]["data"][2:]
    for kind, fixture in samples.items():
        for name in ("ok", "swap", "retarget", "text", "parts", "status", "missing", "type", "duplicate"):
            page = deepcopy(fixture["reply"])
            x, y = sorted(page["data"][2:], key=lambda row: row["id"])
            if name == "swap":
                x["call_id"], y["call_id"] = y["call_id"], x["call_id"]
            if name == "retarget":
                x["call_id"] = "unrelated"
            if name == "text":
                x["output"] = "795"
            if name == "parts":
                y["output"][0]["text"] = "changed"
            if name == "status":
                x["status"] = "incomplete"
            if name == "missing":
                del x["call_id"]
            if name == "type":
                x["type"] = "custom_tool_call_output"
            if name == "duplicate":
                x["call_id"] = y["call_id"]
            yield dict(name=kind + "/" + name, reply=page, body=fixture["body"],
                       local=original, valid=name == "ok", posts=1)
    a, b = original
    for name, records in (("empty", []), ("wrong_id", [dict(a, id="other")]),
                          ("wrong_target", [dict(a, call_id="tests")]),
                          ("changed", [dict(a, output="changed")]), ("repeat", [a, a]),
                          ("null_target", [dict(a, call_id=None)]), ("empty_target", [dict(a, call_id="")]),
                          ("missing_status", [{k: v for k, v in b.items() if k != "status"}]),
                          ("wrong_type", [dict(b, type="custom_tool_call_output")]),
                          ("too_many", [a] * 21)):
        yield dict(name="local/" + name, **samples["explicit"], local=records, valid=False, posts=0)


def fixtures(samples):
    root = "/v1/conversations"
    path = root + "/conv_replay/items?include%5B%5D=message.output_text.logprobs"
    writes = dict(application_state=dict(stored_write_receipts=dict(
        header="Idempotency-Key", match="same_client_key_target_and_body", lookup_field="q4t_replay_only",
        lookup_value=True, missing_receipt="stored_write_outcome_unknown",
        post_paths=[root + "/{conversation_id}/items"])))
    return dict(writes=writes, rows=[dict(row, target=path, key="fixture-lookup") for row in rows(samples)])


if __name__ == "__main__":
    print(json.dumps(fixtures(json.load(sys.stdin))))
