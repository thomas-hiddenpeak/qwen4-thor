"""Check the captured before/after observations without opening a socket."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SELECTED = "responses_multi_agent=v1"
PROMPTS = "/v1/prompts"


def raw(name):
    data = (HERE / name).read_bytes()
    return gzip.decompress(data) if name.endswith(".gz") else data


def read(name):
    return json.loads(raw(name))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_gateways():
    proxy = read("proxy.json")
    assert proxy["before"] == "dc751f3af2a7c78f0d21e4cd9b645de0820d31859a62cc851d8309ad8fd9529e"
    assert proxy["nginx"] == "38c84d74ea5e54b177afba3926a4a60d9597e648e01e5c11401791d6f8a64ace"
    assert proxy["after"] == sha((ROOT / "tools/serve_gateway/gateway.py").read_bytes())
    for name in ("before-lease", "after-lease", "lease", "initial-lease",
                 "discovery-lease", "headers-lease"):
        record = read(name + ".json")
        session = record["nvml_session"]
        assert record["compute_backend"] == "nvml" and session["status"] == "OK"
        assert session["worker_reaped"] is True and session["completed_queries"] > 0
        if name == "initial-lease":
            assert record["status"] == "COMMAND_FAILED" and record["child_returncode"] != 0
        else:
            assert record["status"] == "COMPLETED" and record["child_returncode"] == 0
    for tag, count in (("discovery", 24), ("headers", 14)):
        log = raw(tag + ".log.gz").decode()
        assert f"Ran {count} tests" in log and log.rstrip().endswith("\nOK")
    portable = raw("portable.log.gz").decode()
    assert "test_prompt_selection_in_both_renderers" in portable
    assert "Ran 25 tests" in portable and portable.rstrip().endswith("OK (skipped=24)")
    for kind in ("native", "nginx"):
        before = raw("before-" + kind + ".txt.gz").decode()
        failures = [s for s in before.splitlines() if s.startswith("FAIL: ")]
        assert len(failures) == 3 and "FAILED (failures=3)" in before
        for suffix, line in zip(("", "/prompt_a", "/prompt_a/versions"), failures):
            assert f"method='POST', path='{PROMPTS}{suffix}'" in line
        after = raw("after-" + kind + ".txt.gz").decode()
        assert after.rstrip().endswith("\nOK") and "Ran 2 tests" in after
        assert "test_prompt_writes_preserve_only_selected_multi_agent_history" in after
        for log in (before, after):
            assert any("test_responses_beta_selection" in s and s.endswith(" ok")
                       for s in log.splitlines())


def check_run():
    plan, result, build = map(read, ("plan.json", "result.json", "build.json"))
    packages = read("../serve-registered-continuity-20261223/packages.json")
    assert plan["packages"] == packages
    assert plan["registered"] == 794 and plan["issued_sha256"] == sha(
        raw("../serve-combined-delivery-20261217/issued.json"))
    assert len(plan["protected"]) == 20 and plan["protected"] == result["protected"]
    assert set(plan["drivers"]) == {"business.py", "driver.py"}
    for name, digest in plan["drivers"].items():
        assert digest == sha(raw(name + ".gz"))
    assert build["commands"] == sha(raw("commands.gz"))
    assert len(build["objects"]) == 22 and build["sources"].keys() == build["objects"].keys()
    for path, digest in build["sources"].items():
        assert digest == sha((ROOT / path).read_bytes())
    run = result["entry"]
    assert result["status"] == run["status"] == "PASS" and run["role"] == "primary"
    assert run["profile"] == "light" and run["starts"] == plan["maximum_starts"] == 1
    assert run["source_manifest"] == packages["primary"]["manifest_sha256"]
    assert run["source_ingress"] == packages["primary"]["ingress_sha256"]
    assert run["engine"] == packages["primary"]["binary"]
    assert run["ingress"] == plan["ingress"] == build["binary"] != run["source_ingress"]
    assert run["wire_sha256"] == sha((HERE / "wire.json.gz").read_bytes())
    assert run["capabilities"] == sha(raw("capabilities.wire.gz"))
    assert run["configuration"] == sha(raw("settings.wire.gz"))
    assert run["protocol"] == read("capabilities.wire.gz")["protocol_source_sha256"]
    assert run["registered_unchanged"] and run["ports_free"] and run["model_exit"] == 0
    assert run["http_calls"] == 27 and run["model_requests"] == 2
    assert run["business"] == dict(requests=26, controls=6, generations=2)
    quota = run["quota"]
    assert quota["enabled"] and not quota["poisoned"] and quota["peak_bytes"] > 0
    for key in ("charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes",
                "entries", "byte_rejections", "entry_rejections", "stream_rejections",
                "contract_failures", "backend_failures"):
        assert quota[key] == 0
    return packages


def responses(rows, statuses):
    assert [r["status"] for r in rows] == statuses
    assert len({r["name"] for r in rows}) == len(rows)
    return {r["name"]: json.loads(r["wire"]) for r in rows}


def check_business(packets, packages):
    controls, tls = packets["direct"], packets["tls"]
    direct = responses(controls, [400, 200, 200, 200, 200, 200])
    doc = responses(tls, [400] * 5 + [200, 200, 404, 400, 200, 409, 200, 200,
                    400, 400, 400, 200, 200, 400, 200, 200, 200, 404, 404, 200, 200])
    by_name = {r["name"]: r for r in controls + tls}
    for name in ("direct-new", "new", "direct-append", "append"):
        row = by_name[name]
        assert row["method"] == "POST" and row["tenant"] == "alpha"
        assert row["selector"] == ("other, " if name == "append" else "") + SELECTED
    new = by_name["new"]["request"]
    assert by_name["direct-new"]["request"] == new
    assert by_name["direct-new"]["path"] == by_name["new"]["path"] == PROMPTS
    denied = direct["direct-none"]["error"]
    assert denied["code"] == "invalid_prompt" and denied["param"] == "input[1].type"
    for role, first in read("initial.json").items():
        entry, fragment = first["entry"], first["prompts"]
        assert entry["manifest"] == packages[role]["manifest_sha256"]
        assert entry["ingress"] == packages[role]["ingress_sha256"]
        assert entry["engine"] == packages[role]["binary"]
        assert "prompts" in entry["business"]["failed"]
        assert fragment["status"] == "INCOMPLETE" and len(fragment["requests"]) == 5
        old = fragment["requests"][-1]
        assert old["headers"]["OpenAI-Beta"] == SELECTED and old["status"] == 400
        assert old["path"] == PROMPTS and old["method"] == "POST"
        assert old["request"] == new and old["body"]["error"] == denied
    assert set(read("initial.json")) == {"primary", "fallback"}
    for name, selector in (("unselected-new", None), ("unrelated", "assistants=v2"),
                           ("suffix", SELECTED + "0")):
        assert by_name[name]["request"] == new and by_name[name]["selector"] == selector
        assert doc[name]["error"] == denied
    assert doc["no-authority"]["error"]["param"] == "definition.request.multi_agent"
    assert doc["no-realtime"]["error"]["param"] == "input[1].type"
    key = doc["new"]["id"]
    assert key != direct["direct-new"]["id"] and doc["new"]["revision"] == 1
    assert doc["version-1"] == doc["version-1-again"]
    assert doc["version-1"]["definition"] == direct["direct-1"]["definition"] == new["definition"]
    edit = by_name["append"]["request"]
    for name in ("direct-append", "stale", "unselected-append"):
        assert by_name[name]["request"] == edit
    assert by_name["append"]["path"] == PROMPTS + "/" + key + "/versions"
    assert by_name["unselected-append"]["selector"] is None
    assert doc["stale"]["error"]["code"] == "prompt_revision_conflict"
    assert doc["append"]["revision"] == 2 and doc["append"]["default_version"] == "2"
    assert doc["version-2"]["definition"] == direct["direct-2"]["definition"] == edit["definition"]
    assert by_name["query-only"]["selector"] is None
    assert doc["query-only"]["error"]["param"] == "input[1].type"
    assert doc["prompt-count"]["error"]["param"] == "prompt"
    assert doc["duplicate"]["error"]["param"] == "input[4].call_id"
    assert doc["v1-count"]["input_tokens"] == doc["v2-count"]["input_tokens"] == 187
    for name in ("foreign-before", "other-tenant"):
        assert by_name[name]["tenant"] == "beta"
        assert doc[name]["error"]["code"] == "object_not_found"
    ends = raw("ends.log").decode().splitlines()
    assert len(ends) == 3 and "id=unregistered" in ends[0] and "outcome=error" in ends[0]
    for version, name in enumerate(("pinned", "stored"), 1):
        body = doc[name]
        assert body["status"] == "completed" and body["usage"]["input_tokens"] == 187
        assert not body.get("multi_agent") and body["prompt"]["id"] == key
        assert body["prompt"]["version"] == str(version)
        assert not any(x["type"].startswith("multi_agent") for x in body["output"])
        assert "".join(p["text"] for x in body["output"] if x["type"] == "message"
                       for p in x["content"] if p["type"] == "output_text").strip() == "794"
        assert "id=" + body["id"] + " " in ends[version] and "outcome=success" in ends[version]
    assert doc["delete-template"]["deleted"] is True
    stored = doc["stored"]
    assert stored["prompt"] == dict(by_name["stored"]["request"]["prompt"], version="2")
    for field in ("id", "output", "prompt"):
        assert doc["stored-after-delete"][field] == stored[field]
    page = doc["input-after-delete"]
    rows = page["data"]
    assert len(rows) == len({x["id"] for x in rows if x["id"]}) == 5 and not page["has_more"]
    assert rows[1]["call_id"] == rows[3]["call_id"] == "read_revision"
    child = new["definition"]["request"]["input"][2]
    assert rows[2]["agent"] == child["agent"] and rows[2]["id"] == child["id"]
    assert rows[-1]["content"][0]["text"] == stored["prompt"]["variables"]["query"]


if __name__ == "__main__":
    check_gateways()
    pair = check_run()
    check_business(read("wire.json.gz"), pair)
    for name, field, value in (
            ("new", "selector", None),
            ("append", "selector", "responses_multi_agent=v10"),
            ("foreign-before", "tenant", "alpha"),
            ("stale", "status", 200),
            ("stored", "wire", '{"status":"completed","usage":{"input_tokens":186}}'),
            ("input-after-delete", "wire", '{"data":[],"has_more":false}')):
        changed = read("wire.json.gz")
        next(r for r in changed["tls"] if r["name"] == name)[field] = value
        try:
            check_business(changed, pair)
        except AssertionError:
            continue
        raise AssertionError("Unexpected acceptance of " + name)
    print("Both proxy routes checked, both old failures preserved, 6 direct and 26 TLS requests verified.")
