"""Project captured media recovery and its trusted pre-write page onto the input list."""
import json
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent


def fixture():
    root = HERE.parent / "serve-tool-followup-recovery-20261221"
    original = runpy.run_path(str(root / "cases.py"))
    rec = runpy.run_path(str(original["BUILDER"] / "cases.py"))["record"]
    wire = rec("serve-tool-video-20261220", "device")["messages"]
    row = original["cases"]()["rows"]["video/get"]
    before = json.loads(wire["before"][1])
    after = json.loads(wire["page"][1])
    assert not before["has_more"] and not after["has_more"]
    assert after["data"][:4] == before["data"] == row["source"]["request"]["input"] + row["source"]["resource"]["output"]
    assert after["data"][6]["id"] == row["reply"]["output"][0]["id"]
    captured = after["data"][:6]
    assert [r["call_id"] for r in row["body"]["input"]] == [r["call_id"] for r in captured[4:]]
    return dict(source=row["source"], body=row["body"], reply=row["reply"], rid=row["rid"],
                proof=dict(call_ids=[r["call_id"] for r in row["body"]["input"]]),
                before=dict(conversation=row["body"]["conversation"], items=before["data"]),
                captured=captured, answer=row["answer"])


def cases():
    original = fixture()
    rows = {}

    def add(name, outcome="answer", calls=4, limit=2):
        case = deepcopy(original)
        captured = case.pop('captured')
        pages = []
        for pos in range(0, len(captured), limit):
            chunk = captured[pos:pos+limit]
            pages.append(dict(object='list', first_id=chunk[0]['id'], last_id=chunk[-1]['id'],
                              data=chunk, has_more=pos+limit < len(captured)))
        case.update(pages=pages, limit=limit, budget=len(pages), outcome=outcome, calls=calls)
        rows[name] = case
        return case

    add("capture")
    add("snapshot")
    add("single-page", calls=2, limit=100)
    add("across-results", calls=3, limit=5)
    for name in ("omitted", "null", "target-moved", "submission-order", "wrong-value"):
        c = add(name, "answer" if name in ("omitted", "null") else "rejected")
        submitted = c["body"]["input"]
        returned = c["pages"][-1]["data"]
        for item, saved, ident in zip(submitted, returned, ("video", "version"), strict=True):
            del item["call_id"]
            if name == "null":
                item["call_id"] = None
            item["name"] = saved["name"] = ident
        if name == "target-moved":
            returned[0]["call_id"] = "other"
        if name == "submission-order":
            c["proof"]["call_ids"].reverse()
        if name == "wrong-value":
            returned[1]["output"] += " "

    add("foreign-response", "rejected", 1)["reply"]["id"] = "resp_other"
    add("foreign-owner", "rejected", 1)["reply"]["conversation"]["id"] = "conv_other"
    add("foreign-prefix", "rejected", 0)["before"]["conversation"] = "conv_other"
    add("local-binding", "rejected", 0)["before"]["items"][-1]["call_id"] = "changed"
    add("budget", "rejected", 0)["budget"] = 2
    add("bad-id", "rejected", 0)["rid"] = "resp_a?beta=false"
    add("injected", "rejected", 0)["proof"]["resolved_items"] = []
    add("early-end", "rejected", 2)["pages"][0]["has_more"] = False
    add("extra", "rejected")["pages"][-1]["has_more"] = True
    add("bad-cursor", "rejected", 3)["pages"][1]["last_id"] = "item_mismatch"
    c = add("prior-changed", "rejected", 3)
    c["pages"][1]["data"][0]["arguments"] = '{"different":true}'
    c = add("concurrent-insert", "rejected")
    first, last = c["pages"][-1]["data"]
    middle = dict(first, id="other_item")
    c["pages"][-1].update(data=[middle, first], first_id=middle["id"], last_id=first["id"], has_more=True)
    c = add("repeated-page", "rejected", 3)
    c["pages"][1] = deepcopy(c["pages"][0])
    c = add("missing-page", "rejected", 3)
    del c["pages"][1]
    c = add("swapped", "rejected")
    end = c["pages"][-1]
    end["data"].reverse()
    end["first_id"], end["last_id"] = end["last_id"], end["first_id"]
    c = add("old-item", "rejected")
    end = c["pages"][-1]
    end["first_id"] = end["data"][0]["id"] = c["before"]["items"][0]["id"]
    add("disconnect", "disconnect", 3)["pages"][1] = "disconnect"
    add("explicit-retry")
    return rows
