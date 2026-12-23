"""Check the full standard success set and the two keyed-receipt extensions separately."""
from copy import deepcopy

CREATES = {"/evals": "eval_create", "/evals/{eval_id}/runs": "eval_run_create"}


def check(rows, operations, definitions, replay):
    assert len(rows) == len({(r["method"], r["path"]) for r in rows}) == 231
    declared = [r for r in rows if r["declared"]]
    assert len(declared) == 219
    assert all(not r["issued_success"] for r in rows if not r["declared"])
    extra = [r for r in declared if r["expected_success"] != r["issued_success"]]
    assert sorted((r["method"], r["path"]) for r in extra) == [("POST", p) for p in CREATES]
    for row in extra:
        path = row["path"]
        assert row["expected_success"] == ["201"] and row["issued_success"] == ["200", "201"]
        op = operations[path]
        replies = op["responses"]
        assert replies["200"] == dict(replies["201"], description="Current resource for an existing receipt")
        assert "409" in replies
        key, = [h for h in op["parameters"] if h["name"] == "Idempotency-Key"]
        assert key["in"] == "header" and key["required"] is False
        retry, = [h for h in op["parameters"] if h["name"] == "X-Stainless-Retry-Count"]
        assert retry["in"] == "header" and retry["required"] is False
        assert retry["schema"] == {"type":"integer","minimum":0,"maximum":4294967295}
        assert replies["409"]["headers"]["X-Should-Retry"]["schema"]["enum"] == ["false"]
        assert "q4t_replay_only=true" in key["description"]
        request = op["requestBody"]
        prefix = "#/components/schemas/serve-application-v1.schema.json/$defs/"
        ref = request["content"]["application/json"]["schema"]["$ref"]
        assert request["required"] and ref == prefix + CREATES[path]
        target = definitions[CREATES[path]]["$ref"]
        assert target.startswith(prefix)
        schema = definitions[target[len(prefix):]]
        assert schema["properties"]["q4t_replay_only"]["const"] is True
        assert "q4t_replay_only" not in schema.get("required", [])
        # Check the ordinary create contract after accounting for the sole
        # receipt response. Keep the unmodified raw comparison in the report.
        assert sorted(k for k in replies if k.startswith("2") and k != "200") == row["expected_success"]
    first, resumed, checked = replay
    assert first["definition"] and first["run"] and first["other"] == 409
    assert first["status"] == 201 and first["count"] == 1
    assert resumed == checked == dict(first, status=200)
    return extra


def negatives(rows, operations, definitions, replay):
    def check_rejected(change):
        args = deepcopy([rows, operations, definitions, replay])
        change(*args)
        try:
            check(*args)
        except (AssertionError, KeyError, ValueError):
            return
        raise AssertionError("Mutated create/receipt contract accepted")

    for path in CREATES:
        check_rejected(lambda r, o, d, t: o[path]["responses"].pop("201"))
        check_rejected(lambda r, o, d, t: o[path]["responses"]["200"].update(content={}))
        check_rejected(lambda r, o, d, t: o[path]["responses"].update({"202": {}}))
        for header in ("Idempotency-Key", "X-Stainless-Retry-Count"):
            check_rejected(lambda r, o, d, t: next(
                h for h in o[path]["parameters"] if h["name"] == header).update(required=True))
        check_rejected(lambda r, o, d, t: next(
            h for h in o[path]["parameters"] if h["name"] == "X-Stainless-Retry-Count")["schema"].update(minimum=-1))
        check_rejected(lambda r, o, d, t: o[path]["responses"]["409"]["headers"]["X-Should-Retry"]["schema"].update(enum=["true"]))
        check_rejected(lambda r, o, d, t: d[CREATES[path]].update({"$ref": "#/unreviewed"}))
    check_rejected(lambda r, o, d, t: r[0].update(issued_success=["299"]))
    check_rejected(lambda r, o, d, t: t[0].update(status=200))
    check_rejected(lambda r, o, d, t: t[1].update(run="another"))
    check_rejected(lambda r, o, d, t: t[2].update(other=200))
    return 20
