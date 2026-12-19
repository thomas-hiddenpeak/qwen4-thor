"""Verify saved native pages, SDK bodies and local preflight without a device."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "serve-audio-source-routing-20261218"
TAGS = ("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0")
ROUTES = ("responses", "input_tokens", "response_compact",
          "conversation_create", "conversation_items_create")
GOOD = {"explicit", "omitted", "null", "reversed", "first", "last", "nullable", "default"}
CONFLICT = {"text", "parts", "selector", "explicit_text", "rebound"}
LATE = {"explicit_text", "rebound"}


def check_native(native, data, batches):
    assert native["null_get"] == dict(status=400, code="invalid_request", value=dict(param="body"))
    assert native["other"] == dict(status=400, code="invalid_request", value=dict(param="input[2].call_id"))

    def page(items):
        return dict(status=200, code="", value=dict(object="list", has_more=False,
                    data=items, first_id=items[0]["id"], last_id=items[-1]["id"]))

    assert native["pages"] == dict(input=page(data), conversation=page(data))
    assert set(native["rows"]) == set(batches)
    for name, (prepared, published, count) in native["rows"].items():
        assert prepared == count, name
        if name in GOOD or name == "new_unique":
            expected = data[:]
            if name == "reversed":
                expected[2:] = reversed(expected[2:])
            if name == "new_unique":
                expected = [data[0], dict(data[2], id="only_one")]
            assert prepared == dict(status=200, code="", value=expected), name
            assert published == page(expected), name
        elif name in CONFLICT:
            assert published["status"] == 409 and published["code"] == "item_identity_conflict"
            if name in LATE:
                assert prepared == dict(status=200, code="", value=batches[name])
            else:
                assert prepared == published
        else:
            assert prepared == published and published["status"] == 400
            assert published["code"] == "invalid_request"


def check_preflight(record, batches):
    for stage in ("bare", "retained"):
        rows = dict(record[stage])
        assert tuple(rows) == ROUTES and len(record[stage]) == len(ROUTES)
        for route, actual in rows.items():
            assert set(actual) == set(batches)
            accepted = {k for k, v in actual.items() if v == "ok"}
            pending = {k for k, v in actual.items() if v == "unresolved"}
            direct = route in ROUTES[:2]
            if stage == "bare":
                expected = GOOD | CONFLICT | {"new_unique", "new_ambiguous", "wrong_target", "empty_target"}
                if direct:
                    expected = {"explicit", "last", "new_unique"} | LATE
                if route == "response_compact":
                    expected |= {"missing_ids"}
                assert not pending and accepted == expected, route
            else:
                assert accepted == GOOD
                assert pending == ({"new_unique"} if direct else {"new_unique", "new_ambiguous"})
                field = "items" if route.startswith("conversation") else "input"
                for name in CONFLICT:
                    assert actual[name] == ["reject", [field, 3 if name == "parts" else 2, "id"]]
            for name in batches.keys() - accepted - pending:
                assert actual[name][0] == "reject"
    assert dict(record["retained"])["conversation_items_create"]["repeated"] == [
        "reject", ["items", 3, "id"]]


def check_presence(proof, data):
    samples = runpy.run_path(HERE / "presence.py")["samples"]
    assert len(proof["native"]) == len(proof["before"]) == len(proof["after"]) == 8
    for tag, prior, _ in samples():
        seed, prepared, counted = proof["native"][tag]
        expected = [dict(data[0], **prior), *data[1:]]
        assert seed["status"] == 200 and seed["value"]["data"] == expected
        assert prepared == counted
        valid = tag in ("default", "reference")
        if valid:
            assert prepared == dict(status=200, code="", value=expected)
        else:
            assert prepared["status"] == 409 and prepared["code"] == "item_identity_conflict"
        for route in ROUTES:
            assert proof["before"][tag][route] is True
            field = "items" if route.startswith("conversation") else "input"
            assert proof["after"][tag][route] == (True if valid else [field, 0, "id"])


def check(record):
    reference = json.loads((LIB / "after-link.json").read_bytes())
    for key in ("manifest", "linked"):
        assert record["link"][key] == reference[key]
    assert record["link"]["inputs"]["probe.cpp"] == hashlib.sha256((HERE/"probe.cpp").read_bytes()).hexdigest()
    spec = runpy.run_path(HERE / "cases.py")
    data = [dict(row, status="completed") for row in spec["initial"]()]
    batches = dict(spec["cases"](data))
    assert len(batches) == 22
    check_native(record["native"], data, batches)
    check_preflight(record, batches)
    check_presence(record["presence"], data)
    assert set(record["sdk"]) == set(TAGS)
    for tag, sdk in record["sdk"].items():
        assert tag.split("-")[1] == sdk["version"]
        assert set(sdk["observed"]) == {"input", "conversation"}
        for page in sdk["observed"].values():
            wire = [dict(input=batches[name], model="cpu") for name in ("explicit", "omitted", "null", "reversed")]
            assert page == dict(saved=data, wire=wire), tag
    first = record["first"]
    assert first["new_ambiguous"][0]["status"] == first["new_ambiguous"][1]["status"] == 200
    assert first["new_unique"][1]["value"]["data"][1]["id"] == "other"
    assert first["new_ambiguous"][0]["value"][2]["id"] == "other"
    assert first["append_repeated"] == ["reject", ["items", 3, "call_id"]]


if __name__ == "__main__":
    with gzip.open(HERE / "observations.json.gz") as stream:
        record = json.load(stream)
    check(record)
    if len(sys.argv) > 1:
        assert json.loads(Path(sys.argv[1]).read_bytes()) == record["native"]
        for path, mode in zip(sys.argv[2:], ("bare", "retained"), strict=True):
            assert [json.loads(line) for line in Path(path).read_text().splitlines()] == record[mode]
    print("22 native cases at preparation, count and publication, 12 SDK page reads, "
          "48 submissions, 110 checks per mode, 40 accepted, 62 rejected, 8 deferred. "
          "8 additional call identity cases, 30 false accepts fixed, 10 valid decisions preserved")
