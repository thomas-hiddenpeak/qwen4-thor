"""Verify both attempts from immutable local observations without starting a model."""
from hashlib import sha256
from pathlib import Path
import gzip
import json
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / "serve-native-computer-20261221"
BASE = HERE.parent / "serve-public-tool-choice-20261221"
REVIEW = HERE.parent / "serve-program-tool-choice-20261221"


def raw(path):
    data = path.read_bytes()
    return gzip.decompress(data) if path.suffix == ".gz" else data


def read(path):
    return json.loads(raw(path))


def native(final):
    prefix = 'final-' if final else ''
    old = read(PRIOR / "revised-native.json.gz")
    new = read(HERE / (prefix + "native.json.gz"))
    for k in ("engine", "server", "protocol"):
        assert new["prior" if k == "engine" else "prior_" + k] == old[k] != new[k]
    orig = read(PRIOR / "revised-sources.json.gz")
    data = raw(HERE / (prefix + "sources.json.gz"))
    now = json.loads(data)
    assert sha256(data).hexdigest() == new["source_manifest"]
    assert now.keys() == orig.keys() and len(now) == new["sources"]
    assert new["changed"] == {k: [orig[k], h] for k, h in now.items() if orig[k] != h}
    expected = {
        "include/q4t/server/responses_python.h", "src/server/responses_input.cpp",
        "src/server/responses_python.cpp", "src/server/shell_authority.cpp"}
    if final:
        expected.update({"src/server/responses_tool_catalog_history.cpp",
                         "include/q4t/server/responses_tool_search.h"})
    assert set(new["changed"]) == expected
    for name in new["changed"]:
        text = (ROOT/name).read_bytes()
        if not final and name == "src/server/responses_input.cpp":
            text = raw(HERE/"http-responses-input.cpp.gz")
        if not final and name == "src/server/shell_authority.cpp":
            text = raw(HERE/"http-shell-authority.cpp.gz")
        assert sha256(text).hexdigest() == now[name]
        if name.endswith(".cpp"):
            assert "CMakeFiles/q4t_server.dir/" + name + ".o" in new["objects"]
    for folder, filename, build in ((BASE, "preparation-link.json", old),
                                    (HERE, "after-link.json", new), (HERE, "units-link.json", new)):
        link = read(folder / ((prefix if folder == HERE else "") + filename))
        assert link["manifest"] == build["source_manifest"] and link["engine"] == build["engine"]
        assert link["linked"]["libq4t_server.a"] == build["server"]
        assert all(build["retained"][k] == v for k, v in link["linked"].items())
        for path, digest in link["inputs"].items():
            data = ((ROOT if "/" in path else folder)/path).read_bytes()
            if not final and path == "tests/server_responses_program_test.cpp":
                data = raw(HERE/"http-program-test.cpp.gz")
            assert sha256(data).hexdigest() == digest
    assert (HERE/"probe.cpp").read_bytes() == (BASE/"probe.cpp").read_bytes()
    units = (HERE / (prefix + "units.txt")).read_text().splitlines()
    required = (HERE / (prefix + "required.txt")).read_text().splitlines()
    total = 13 if final else 12
    assert len(set(required)) == len(required) == len(units)-1 == total
    assert units[-1] == f"{total} tests, {total} passed, 0 failed, 0 skipped"
    if final:
        added = "responses_python_history_caller_errors_survive_authority_capture"
        prior = read(HERE/"repro-native.json.gz")
        original = raw(HERE/"repro-sources.json.gz")
        assert sha256(original).hexdigest() == prior["source_manifest"]
        assert {k for k, v in json.loads(original).items() if v != now[k]} == {
            "src/server/responses_tool_catalog_history.cpp", "src/server/shell_authority.cpp",
            "include/q4t/server/responses_tool_search.h"}
        fail_link = read(HERE/"repro-link.json")
        assert fail_link["inputs"] == link["inputs"]
        assert fail_link["engine"] == prior["engine"] and fail_link["manifest"] == prior["source_manifest"]
        assert fail_link["linked"]["libq4t_server.a"] == prior["server"]
        assert (HERE/"repro.txt").read_text().splitlines()[-2:] == [
            "[FAIL] " + added, "1 tests, 0 passed, 1 failed, 0 skipped"]
        assert added in required
    assert sorted(units[:-1]) == sorted("[PASS] " + name for name in required)
    return new


def plans():
    for folder, source, inputs, original, current, size in (
            (HERE, "cases.py", "inputs.jsonl.gz", "before-native.txt.gz", "final-after-native.txt.gz", 128),
            (REVIEW, "review_cases.py", "review-inputs.jsonl.gz", "review-ready.txt.gz",
             "final-review-after-native.txt.gz", 24)):
        rows = list(runpy.run_path(str(folder/source))["cases"]())
        lines = raw(folder/inputs).decode().splitlines()
        assert lines == [json.dumps(r, separators=(",", ":")) for _, _, r in rows]
        expect = {k: ok for k, ok, _ in rows}
        assert len(set(lines)) == len(expect) == len(rows) == size
        local = read(folder/("preflight.json.gz" if folder == HERE else "review-after.json.gz"))
        assert len(local) == 10 and all(results == expect for results in local.values())
        before = raw(folder/original).decode().splitlines()
        after = raw(HERE/current).decode().splitlines()
        assert len(before) == len(after) == 4*size
        if folder == HERE:
            tested = raw(HERE/"after-native.txt.gz").decode().splitlines()
            assert len(tested) == len(after)
            delta = {rows[i//4][0] for i, (a, b) in enumerate(zip(tested, after)) if a != b}
            assert delta == {"python/" + mode + "/update/" + suffix for mode in ("auto", "none")
                             for suffix in ("unknown", "mixed", "string")}
            assert all((a == "OK") == (b == "OK") for a, b in zip(tested, after))
        else:
            tested = raw(HERE/"review-after-native.txt.gz").decode().splitlines()
            assert len(tested) == len(after)
            delta = {rows[i//4][0] for i, (a, b) in enumerate(zip(tested, after)) if a != b}
            assert delta == {"code_interpreter/private", "programmatic_tool_calling/private"}
            assert all((a == "OK") == (b == "OK") for a, b in zip(tested, after))
        changed = set()
        for i, (k, ok, _) in enumerate(rows):
            a, b = before[4*i:4*i+4], after[4*i:4*i+4]
            assert len(set(a)) == len(set(b)) == 1 and (b[0] == "OK") == ok, k
            if (a[0] == "OK") == ok:
                assert a == b, k
                continue
            changed.add(k)
            if k.startswith("memory/"):
                assert ok and ".container.memory_limit " in a[0]
            elif k.startswith("python/"):
                assert not ok and ".allowed_callers " in b[0]
            else:
                assert not ok and b[0].startswith("invalid_request tool_choice") and ".name " in b[0]
        if folder == HERE:
            assert len(changed) == 37 and sum(k.startswith("python/") for k in changed) == 19
        else:
            assert changed == {"memory/direct/null", "memory/update/null"}
        print(size, "requests in four preparation modes and ten local contracts,", len(changed), "fixed")


def device(build):
    first = read(HERE / "initial-http.json.gz")
    last = read(HERE / "finish-http.json.gz")
    publication = read(HERE.parent / "serve-combined-delivery-20261217/issued.json")["publication"]
    for r, lease_name, status, code in (
            (first, "lease.json", "COMMAND_FAILED", 1), (last, "finish-lease.json", "COMPLETED", 0)):
        lease = read(HERE/lease_name)
        assert lease["status"] == status and lease["child_returncode"] == code
        assert lease["compute_backend"] == "nvml" and lease["lease_inherited_by_child"]
        session = lease["nvml_session"]
        assert session["status"] == "OK" and session["worker_reaped"] and not session["worker_returncode"]
        assert session["completed_queries"] == session["queries"] > 0
        assert r["engine"] == build["engine"] and r["protocol"] == build["protocol"]
        assert r["revision"] == publication["publication_revision"] == 794
        assert r["registered"] == publication["engine"] != r["engine"]
        assert r["starts"] == 1 and r["ports_free"] and r["protected_unchanged"] and r["model_exit"] == 0
        assert 0 < r["elapsed"] < 900
    assert first["protected"] == last["protected"] and len(first["protected"]) == publication["protected_files"]
    assert first["status"] == "INCOMPLETE" and last["status"] == "PASS"
    assert "AttributeError: 'NoneType'" in (HERE/"initial.txt").read_text()
    assert len(first["requests"]) == 14 and len(first["checks"]) == 13 and all(first["checks"].values())
    assert len(last["requests"]) == 2 and last["checks"] == {"disabled-python": True, "core": True}
    by_name = {x["name"]: x for x in first["requests"] + last["requests"]}
    assert len(by_name) == 16
    captures = [x for x in by_name.values() if x["path"].startswith("/v1/responses")]
    assert len(captures) == 15
    mismatch = raw(HERE/"captured-plans.txt.gz").decode().splitlines()
    assert mismatch == ["model_not_found model model is not registered by this server"] * 60
    payloads = raw(HERE/"replay.jsonl.gz").decode().splitlines()
    assert payloads == [json.dumps(dict(row["request"], model="base"), separators=(",", ":"))
                        for row in captures]
    replay = raw(HERE/"replay-plans.txt.gz").decode().splitlines()
    assert len(replay) == len(captures)*4
    for i, row in enumerate(captures):
        group = replay[i*4:i*4+4]
        assert len(set(group)) == 1 and (group[0] == "OK") == (row["status"] == 200)
        if row["status"] == 400:
            error = row["body"]["error"]
            assert group[0] == " ".join([error["code"], error["param"], error["message"]])
    for name, param in (
            ("web-direct", "tool_choice.name"), ("file-direct", "tool_choice.name"),
            ("file-list", "tool_choice.tools[0].name"), ("web-list", "tool_choice.tools[0].name"),
            ("history-private", "tool_choice.name"), ("empty-callers", "tools[0].allowed_callers"),
            ("repeat-callers", "tools[0].allowed_callers"),
            ("history-callers", "input[0].tools[0].allowed_callers")):
        row = by_name[name]
        err = row["body"]["error"]
        assert row["status"] == 400 and err["code"] == "invalid_request" and err["param"] == param
    for name in ("typed-web", "public-file", "null-memory", "history-null-memory", "program-only"):
        row = by_name[name]
        assert row["status"] == 200 and row["body"]["input_tokens"] > 0
    row = by_name["public-function"]
    assert row == first["requests"][-1] and row["status"] == 200
    assert row["body"]["error"] is None and row["body"]["status"] == "completed"
    call, = [v for v in row["body"]["output"] if v["type"] != "reasoning"]
    assert call["type"] == "function_call" and call["status"] == "completed"
    assert call["name"] == row["request"]["tool_choice"]["name"] == "q4t_web_search_0"
    assert json.loads(call["arguments"]) == {} and call["caller"]["type"] == "direct"
    row = by_name["disabled-python"]
    assert row["status"] == 200 and row["body"]["status"] == "completed"
    assert row["request"]["tool_choice"] == "none" and row["body"]["tools"] == row["request"]["tools"]
    assert row["body"]["tools"][0]["container"] == {"type": "auto", "memory_limit": None}
    msg, = row["body"]["output"]
    assert msg["type"] == "message" and msg["content"][0]["text"].strip() == "42"
    row = by_name["core"]
    assert row["status"] == 200 and row["body"]["choices"][0]["message"]["content"].strip() == "15"
    print("12 initial and 13 final native units, 14 + 2 HTTP exchanges. Initial driver failure retained, both leases released.")


if __name__ == "__main__":
    assert __debug__
    plans()
    tested = native(False)
    final = native(True)
    assert final["engine"] != tested["engine"] and final["protocol"] != tested["protocol"]
    assert {k for k, v in final["changed"].items() if tested["changed"].get(k) != v} == {
        "src/server/responses_input.cpp", "src/server/responses_tool_catalog_history.cpp",
        "src/server/shell_authority.cpp", "include/q4t/server/responses_tool_search.h"}
    device(tested)
