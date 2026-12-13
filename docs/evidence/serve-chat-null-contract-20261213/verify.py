"""Recheck native Chat admission and effective defaults from the frozen requests."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REFERENCE = ROOT / "docs/evidence/serve-tools-stream-release-20261213/issued.json"
PROGRAMS = ROOT / "docs/evidence/serve-observer-mov-release-20261213/programs.json"
SCHEMA = ROOT / "docs/serve-chat-request-v1.schema.json"
BUNDLE = ROOT / "docs/serve-openapi-bundle-v1.json"
PUBLISHED_NULL = set("""
    audio frequency_penalty logit_bias logprobs max_completion_tokens max_tokens
    metadata modalities moderation n prediction presence_penalty prompt_cache_key
    prompt_cache_retention reasoning_effort safety_identifier seed service_tier
    stop store stream stream_options temperature top_p user verbosity
""".split())
EXTRA_NULL = set("function_call functions response_format tools top_logprobs web_search_options".split())
REJECT_NULL = set("messages model parallel_tool_calls prompt_cache_options tool_choice".split())
DEFAULTS = dict(frequency_penalty=0, presence_penalty=0, store=False, stream=False,
                stop=None, logit_bias=None, logprobs=False, n=1, parallel_tool_calls=True)
CONTROLS = dict(frequency_penalty=0.75, presence_penalty=0.5, n=2, logprobs=True,
                temperature=0.25, top_p=0.875, store=True, stream=True,
                parallel_tool_calls=False, logit_bias={"42": 2}, stop="END")
BASE = dict(model="qwen3.8-flash-next", messages=[dict(role="user", content="Reply with 42.")])


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def same(left, right):
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def requests():
    cases = {"standard": BASE}
    for key in ("messages", "model"):
        cases["omit." + key] = {name: v for name, v in BASE.items() if name != key}
    for key in sorted(PUBLISHED_NULL | EXTRA_NULL | REJECT_NULL):
        cases["null." + key] = {**BASE, key: None}
    for key, value in {**DEFAULTS, "temperature": 1, "top_p": 1}.items():
        cases["default." + key] = {**BASE, key: value}
    for name, fields in (("all_published_nulls", PUBLISHED_NULL),
                         ("all_q4t_nulls", PUBLISHED_NULL | EXTRA_NULL)):
        cases[name] = {**BASE, **dict.fromkeys(fields)}
    for field in ("include_usage", "include_obfuscation"):
        for value in (True, False, None):
            name = "stream_options." + field + "." + json.dumps(value)
            cases[name] = dict(BASE, stream=True, stream_options={field: value})
    for key, value in CONTROLS.items():
        cases["control." + key] = {**BASE, key: value}
    return cases


def field_matrix(rows):
    result = io.StringIO()
    writer = csv.writer(result, lineterminator="\n")
    writer.writerow(("field", "official_omitted", "q4t_omitted", "official_null", "q4t_null",
                     "q4t_null_error_param", "effective_plan_matches_omitted", "nondefault_control"))
    for name in sorted(PUBLISHED_NULL | EXTRA_NULL | REJECT_NULL):
        absent = rows.get("omit." + name, rows["standard"])
        present = rows["null." + name]
        has_plans = "projection" in absent and "projection" in present
        writer.writerow((name, absent["official"], absent["native"]["accepted"], present["official"],
                         present["native"]["accepted"], present["native"].get("response", {}).get("error", {}).get("param", ""),
                         same(absent["projection"], present["projection"]) if has_plans else "",
                         json.dumps(CONTROLS[name]) if name in CONTROLS else ""))
    return result.getvalue()


def errors():
    rejected = {"null." + key: key for key in REJECT_NULL}
    rejected["omit.messages"] = "messages"
    for key in ("include_usage", "include_obfuscation"):
        rejected["stream_options." + key + ".null"] = "stream_options." + key
    return rejected


def validate(rows, source):
    assert source["official"] == read(REFERENCE)["method_reference"]["official"]
    assert sha(SCHEMA) == source["request_schema"]
    assert {sha(BUNDLE)} == set(source["sealed_openapi"].values())
    assert set(source["sealed_openapi"]) == {"primary", "fallback"}
    assert source["engine"] == read(PROGRAMS)["primary"]["engine"]
    assert source["planner_source"] == sha(HERE / "planner.cpp")
    assert source["protocol_probe_source"] == sha(ROOT / "tools/serve_protocol/contract_probe.cpp")
    assert len(source["static_libraries"]) == 11
    cases = requests()
    assert set(rows) == set(cases) and len(rows) == 70
    failed = errors()
    published_rejects = set(failed) | {"null." + k for k in EXTRA_NULL} | {"all_q4t_nulls", "omit.model"}
    base = rows["standard"]["projection"]
    assert isinstance(base["prompt"], str) and "Reply with 42." in base["prompt"]
    expected = dict(DEFAULTS, temperature=1, top_p=1, stop=[], logit_bias={}, prompt=base["prompt"])
    assert same(base, expected)
    for name, body in cases.items():
        row = rows[name]
        ok = name not in failed
        assert same(row["request"], body), name
        assert row["official"] is (name not in published_rejects), name
        assert row["q4t_schema"] is ok and row["sealed_schema"] is ok, name
        assert row["native"]["accepted"] is ok, name
        if not ok:
            error = row["native"]["response"]["error"]
            assert error["param"] == failed[name] and error["type"] == "invalid_request_error", name
            assert error["code"] == "invalid_request" and error["message"], name
            assert "projection" not in row, name
            continue
        model_plan = dict(base)
        if name.startswith("control."):
            field = name.split(".", 1)[1]
            model_plan[field] = [body[field]] if field == "stop" else body[field]
        elif name.startswith("stream_options."):
            model_plan["stream"] = True
        assert same(model_plan, row["projection"]), name
    assert len(failed) == 8 and len(PUBLISHED_NULL) == 26


def run_program(path, records):
    payload = "".join(json.dumps(value) + "\n" for value in records)
    output = subprocess.run([path], input=payload, text=True, capture_output=True,
                            check=True, timeout=45).stdout.splitlines()
    return [json.loads(line) for line in output]


def recheck_schemas(official, source, rows):
    from jsonschema import Draft202012Validator as Validator

    assert sha(official) == source["official"]
    published = read(official)
    sealed = read(BUNDLE)

    def chat(doc, path):
        value = doc["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
        return Validator(dict(components=doc["components"], allOf=[value]))

    def object_parts(schema):
        if "$ref" in schema:
            yield from object_parts(published["components"]["schemas"][schema["$ref"].split("/")[-1]])
        yield schema
        for part in schema.get("allOf", []):
            yield from object_parts(part)

    root = published["paths"]["/chat/completions"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    parts = list(object_parts(root))
    fields = {name: value for node in parts for name, value in node.get("properties", {}).items()}
    assert set(fields) == PUBLISHED_NULL | EXTRA_NULL | REJECT_NULL
    assert {name for node in parts for name in node.get("required", [])} == {"model", "messages"}
    defaults = {name: node["default"] for name, value in fields.items()
                for node in object_parts(value) if "default" in node}
    assert same(defaults, DEFAULTS)
    shapes = {"official": chat(published, "/chat/completions"),
              "sealed_schema": chat(sealed, "/v1/chat/completions"), "q4t_schema": Validator(read(SCHEMA))}
    for name, row in rows.items():
        for field, shape in shapes.items():
            assert row[field] is shape.is_valid(row["request"]), (name, field)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--planner", type=Path)
    options = parser.parse_args()
    rows = json.loads(gzip.decompress((HERE / "observations.json.gz").read_bytes()))
    source = read(HERE / "source.json")
    validate(rows, source)
    assert (HERE / "matrix.csv").read_bytes() == field_matrix(rows).encode()
    if options.official:
        recheck_schemas(options.official, source, rows)
    if options.probe:
        inputs = [dict(raw=json.dumps(row["request"]), token_vocab=300000) for row in rows.values()]
        assert same(run_program(options.probe, inputs), [row["native"] for row in rows.values()])
    if options.planner:
        accepted = [row for row in rows.values() if row["native"]["accepted"]]
        values = run_program(options.planner, (row["request"] for row in accepted))
        assert same(values, [row["projection"] for row in accepted])
    print("Verified 37 Chat fields, 70 native requests, 62 effective plans and 8 field errors.")


if __name__ == "__main__":
    main()
