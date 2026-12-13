"""Check the evidence using the standard library. Add --validate for the pinned schema toolchain."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from media_cases import fixtures
from tools.serve_protocol.cases import cases


def load(name):
    return json.loads(gzip.decompress((HERE / (name + ".json.gz")).read_bytes()))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def native_cases(record):
    before, after = record["before"], record["after"]
    names = (HERE / "cases.txt").read_text().splitlines()
    assert len(set(names)) == len(names) == 24
    assert digest(HERE / "cases.txt") == before["result"]["selection"]["sha256"]
    assert before["result"]["probe_sha256"] == after["result"]["probe_sha256"] == record["probe"]
    assert record["original"] == after["result"]["prior_result"]["sha256"]
    assert not before["result"]["passed"] and after["result"]["passed"]
    assert after["result"]["prior_result"]["unchanged_native_passes_reused"] == 14
    source = {r["id"]: r for r in cases() if r["id"] in names}
    assert before["cases"] == list(source.values())
    failed = {r["id"] for r in before["result"]["failures"]}
    assert len(failed) == 10 and {r["id"] for r in after["cases"]} == failed
    pairs = {}
    for attempt in (before, after):
        for case, row in zip(attempt["cases"], attempt["comparisons"], strict=True):
            key, expected = case["id"], case["expected"]
            assert row["id"] == key and row["native"]["accepted"] == expected
            assert case == source[key] and row["passed"] == (attempt is after or key not in failed)
            assert row["shape_accepted"] == (expected and row["passed"])
            body = json.loads(case["fixture"]["raw"])
            if key.startswith("preflight-"):
                assert (body, expected) == ({"request": pairs[key[10:]][0]}, pairs[key[10:]][1])
            else:
                pairs[key] = body, expected
    assert len(pairs) == 12
    assert digest(HERE / "media.cpp") == record["sources"]["media"]
    no_asr = (HERE / "media.cpp").read_bytes().replace(b"  config.native_asr_enabled = true;\n", b"")
    assert sha256(no_asr).hexdigest() == record["sources"]["no_asr"]
    for (name, request, want), row in zip(fixtures(ROOT), record["media"], strict=True):
        assert (name, request, want) == (row["name"], row["request"], row["want"])
        assert row["configured"] == ("accepted" if want else "rejected parse_response")
        initial = "rejected messages" if want and "audio" in name else row["configured"]
        assert row["initial"] == initial
        pairs[name] = request, want
    assert len(pairs) == 32 and "Ran 4 tests" in record["tests"] and record["tests"].endswith("OK\n")
    return pairs


def check(validate):
    before, after, native = load("before"), load("after")["after"], load("native")
    cases_by_name = native_cases(native)
    release = HERE.parent / "serve-observer-mov-release-20261213/registration/packages.json"
    for role, row in json.loads(release.read_bytes()).items():
        assert row["manifest_sha256"] == before[role]["manifest"]
        assert row["engine_manifest_sha256"] == before[role]["engine_manifest"]
    assert set(before) == {"primary", "fallback", "before"}
    assert before["before"]["sha256"] == native["original_contract_sha256"]["serve-openapi-bundle-v1.json"]
    spec_path = ROOT / "docs/serve-openapi-bundle-v1.json"
    assert digest(spec_path) == after["sha256"]
    current = json.loads(spec_path.read_bytes())
    for item in ("serve-chat-request-v1.schema.json", "serve-vision-request-v1.schema.json"):
        text = json.loads((ROOT / "docs" / item).read_bytes())
        for doc in (text, current["components"]["schemas"][item]):
            guard, = [clause["if"]["anyOf"][0] for clause in doc["allOf"]
                      if clause.get("if", {}).get("anyOf") and
                      "response_format" in clause["if"]["anyOf"][0].get("properties", {})]
            assert guard["required"] == ["response_format"]
            condition = guard["properties"]["response_format"]
            assert condition["type"] == "object" and condition["required"] == ["type"]
            assert condition["properties"]["type"]["enum"] == ["json_object", "json_schema"]
    if validate:
        from jsonschema import Draft202012Validator as Validator
        validators = [Validator({"$ref": "#/paths/~1v1~1chat~1" + op +
                                 "/post/requestBody/content/application~1json/schema",
                                 "components": current["components"], "paths": current["paths"]})
                      for op in ("completions", "preflight")]
    changed = 0
    assert all(set(r["results"]) == set(cases_by_name) for r in (*before.values(), after))
    for label, (req, want) in cases_by_name.items():
        previous = want and req.get("response_format", "omitted") is not None
        for row in before.values():
            assert row["results"][label] == [previous, previous]
        assert after["results"][label] == [want, want]
        changed += int(previous != want) * 2
        if validate:
            assert validators[0].is_valid(req) == validators[1].is_valid({"request": req}) == want
    assert changed == 20
    print("Verified 32 request bodies, 64 route combinations, 20 fixed false rejections and both installed declarations.")


if __name__ == "__main__":
    check("--validate" in sys.argv)
