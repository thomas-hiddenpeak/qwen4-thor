"""Start from actual successful appends and alter just the relevant fields."""
from copy import deepcopy
import json
import sys


def rows(samples):
    original = samples["explicit"]["reply"]["data"][2:]
    for kind in ("explicit", "omitted", "null", "reference", "implicit", "reversed"):
        fixture = samples[kind]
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

    tools = samples["tools"]["reply"]["data"]
    for name, change in (("wrong-function", dict(name="write")),
                         ("wrong-family", dict(call_id=tools[4]["call_id"]))):
        local = [*tools[:-1], dict(tools[-1], **change)]
        yield dict(name="local/" + name, **samples["ids"], local=local, valid=False, posts=0)
    changes = (
        ("ok", 0, {}),
        ("ask", 0, dict(name="other")),
        ("arguments", 0, dict(arguments='{"limit":2}')),
        ("server", 2, dict(server_label="other")),
        ("allow", 1, dict(approve=True)),
        ("deny", 3, dict(approve=False)),
        ("reason", 1, dict(reason=None)),
        ("target", 1, dict(approval_request_id="ask_b", request_id="ask_b")),
        ("alias", 1, dict(request_id="ask_b")),
        ("number", 3, dict(approve=1)),
        ("input", 4, dict(input="tests")),
        ("tool-name", 4, dict(name="other")),
        ("custom", 5, dict(output="795")),
        ("custom-target", 5, dict(call_id="other")),
        ("custom-status", 5, dict(status="completed")),
        ("function", 6, dict(arguments='{"key":1}')),
        ("async", 6, {"async": True}),
        ("result", 7, dict(output=[dict(type="input_text", text="变更")])),
        ("identity", 7, dict(id="other")),
        ("conflicting-pair", 7, dict(call_id=tools[4]["call_id"])),
    )
    for kind in ("tools", "refs", "ids", "mixed"):
        fixture = samples[kind]
        for name, index, update in changes:
            page = deepcopy(fixture["reply"])
            page["data"][index].update(update)
            yield dict(name=kind + "/" + name, reply=page, body=fixture["body"],
                       local=tools[::-1], valid=name == "ok", posts=1)
    for name, item in (("missing-alias", {k: v for k, v in tools[1].items() if k != "request_id"}),
                       ("foreign-alias", dict(tools[1], request_id="other")),
                       ("approve-number", dict(tools[1], approve=0)),
                       ("empty-approval", dict(tools[1], request_id="", approval_request_id="")),
                       ("proposal", dict(tools[0], arguments={})),
                       ("flipped", dict(tools[1], approve=True)),
                       ("private-status", dict(tools[5], status="completed")),
                       ("missing-input", {k: v for k, v in tools[4].items() if k != "input"}),
                       ("different-input", dict(tools[4], input="changed")),
                       ("missing-name", {k: v for k, v in tools[6].items() if k != "name"})):
        fixture = samples["tools"]
        yield dict(name="local/" + name, body=fixture["body"], reply=fixture["reply"],
                   local=[item], valid=False, posts=0)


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
