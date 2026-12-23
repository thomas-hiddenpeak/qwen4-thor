"""Replay both directions of the isolated store handoff without starting a server."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE = HERE.parent
UPLOAD = EVIDENCE / "serve-upload-integers-20261220"
EXPIRY = EVIDENCE / "serve-container-expiry-20261220"
MEDIA = EVIDENCE / "serve-chat-media-fields-20261220"
sys.path.insert(0, str(ROOT))
from tools.examples import chat_client

OWNERS = ("alpha", "beta")
TAGS = ("0-primary", "1-fallback", "2-primary")
HANDLERS = {
    "upload": runpy.run_path(str(UPLOAD / "driver.py"))["exercise"],
    "container": runpy.run_path(str(EXPIRY / "business.py"))["exercise"],
}


def read(path):
    path = HERE / path
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def peer(name):
    return OWNERS[1 - OWNERS.index(name)]


def check_plan():
    plan = read("plan.json")
    assert plan["packages"] == read(EVIDENCE / "serve-registered-continuity-20261223/packages.json")
    assert plan["issued_sha256"] == sha(EVIDENCE / "serve-combined-delivery-20261217/issued.json")
    assert plan["registered"] == 794 and len(plan["protected"]) == 20
    assert [plan[k] for k in ("maximum_starts", "maximum_public_requests",
                              "maximum_valid_generations")] == [3, 332, 2]
    assert len(plan["drivers"]) == 3
    for name, pin in plan["drivers"].items():
        if name == "run_reopens_v2.py":
            assert sha256(gzip.decompress((HERE / (name + ".txt.gz")).read_bytes())).hexdigest() == pin
        else:
            assert sha(HERE / (name + ".txt")) == pin
    originals = {
        "build/serve-upload-integers-20261220/original": UPLOAD / "original-link.json",
        ".q4t-work/serve-chat-media-fields-20261220/original": MEDIA / "original-link.json",
        "build/serve-compact-parent-20261220/q4t-ingress": EVIDENCE / "serve-batch-files-20261220/ingress.json",
    }
    assert len(plan["pins"]) == 10 and originals.keys() < plan["pins"].keys()
    for name, pin in plan["pins"].items():
        assert pin == (read(originals[name])["binary"] if name in originals else sha(ROOT / name))
    lease = read("lease.json")
    nvml = lease["nvml_session"]
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["lease_inherited_by_child"] is True and lease["compute_backend"] == "nvml"
    assert nvml["status"] == "OK" and nvml["worker_reaped"] and nvml["completed_queries"] > 0
    early = read("before.json.gz")
    assert early["lease"]["status"] == "COMMAND_FAILED"
    assert early["assertion"] == "assert len(stack.admissions)==8"
    assert read("original.json") == dict(public=9, uploads=4, containers=4, pages=29, backend=0,
                                          ingress=0, ports_free=True, admissions=18, media_exit=0)
    replay_original(early["writes"])
    return plan


def check_run(tag, row, wire, package, count):
    assert row["role"] == tag.split("-")[1] == package["role"]
    assert row["profile"] == "light" and row["status"] == "PASS"
    assert row["starts"] == 1 and row["model_exit"] == 0
    assert row["ports_free"] is True and row["registered_unchanged"] is True
    for name, key in (("engine", "binary"), ("manifest", "manifest_sha256"),
                      ("ingress", "ingress_sha256"), ("protocol", "protocol")):
        assert row[name] == package[key]
    cap = HERE / (tag + ".cap")
    assert sha(cap) == row["capabilities"]
    assert read(cap)["protocol_source_sha256"] == package["protocol"]
    assert sha(HERE / (tag + ".json.gz")) == row["wire_sha256"]
    admission = row["before_allocations"]
    assert admission["state"] == "admitted"
    assert admission["observed_available_bytes"] >= admission["required_bytes"] > 0
    quota = row["quota"]
    assert quota["event"] == "server_destroyed" and quota["enabled"]
    assert 0 < quota["peak_bytes"] <= quota["limit_bytes"] and not quota["poisoned"]
    for key in ("charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes", "entries",
                "byte_rejections", "entry_rejections", "stream_rejections", "contract_failures",
                "backend_failures"):
        assert quota[key] == 0
    assert not wire["errors"] and not row["business"]["failed"]
    assert row["http_calls"] == count + 1 and len(wire["events"]) == row["business"]["requests"] == count
    assert list(wire["checks"]) == row["business"]["checks"]
    assert row["model_requests"] == row["business"]["generations"] == int(tag != TAGS[2])
    for module in (chat_client, chat_client.deadline_http):
        file = Path(module.__file__).resolve()
        assert sha(file) == package["client_files"][str(file.relative_to(ROOT))]
    assert wire["checks"]["reader"] == package["client_files"]["tools/examples/chat_client.py"]


def response_hash(value):
    """Preserve the original decimal spellings even when JSON decoded them as floats."""
    def encode(v):
        if isinstance(v, dict):
            parts = []
            for k, item in v.items():
                text = encode(item)
                if v.get("object") == "container" and k == "expires_after":
                    # Reinsert only the two exact numbers sent by the old/new fixture.
                    if v["name"] == "legacy":
                        assert item["minutes"] == 1 and type(item["minutes"]) is float
                        text = text.replace('"minutes":1.0}', '"minutes":1.00000000000000001}')
                    if v["name"] == "valid-3":
                        assert item["minutes"] == 25 and type(item["minutes"]) is float
                        text = text.replace('"minutes":25.0}', '"minutes":2.50e1}')
                parts.append(json.dumps(k) + ":" + text)
            return "{" + ",".join(parts) + "}"
        if isinstance(v, list):
            return "[" + ",".join(map(encode, v)) + "]"
        return json.dumps(v, ensure_ascii=False, allow_nan=False)
    text = value if isinstance(value, str) else encode(value)
    return sha256(text.encode()).hexdigest()


def before_renewal(checks, owner, entries):
    """Recover the response before the live driver's in-place renewal update."""
    assert entries[-1][0] == "list"
    listed = {r["id"]: r for r in entries[-1][-1]["data"]}
    renewals = dict(checks["refresh-" + owner])
    assert set(renewals) == {"legacy", "existing", "valid-1", "valid-2"}
    result = deepcopy(entries)
    recovered = set()
    for entry in result[:-1]:
        item = entry[-1]
        if item.get("object") != "container" or item["name"] not in renewals:
            continue
        assert item == renewals[item["name"]]
        original = listed[item["id"]]
        assert item["last_active_at"] > original["last_active_at"]
        item["last_active_at"] = original["last_active_at"]
        assert item == original
        recovered.add(item["name"])
    assert recovered == renewals.keys()
    return result


def replay(group, owner, phase, entries, state, events):
    requests = iter(entries)

    def request(label, method, path, expected, raw=None, key="", other=False, media="application/json"):
        *metadata, value = next(requests)
        assert metadata == [label, method, path, raw, key, other, media, expected]
        if phase != "original":
            event = next(events)
            assert event["group"] == group and event["owner"] == (peer(owner) if other else owner)
            assert [event["method"], event["path"], event["status"]] == [method, path, expected]
            assert event["request"] == sha256((raw or "").encode()).hexdigest()
            assert event["reply"] == response_hash(value), (group, owner, label)
            if expected >= 400:
                assert event["error"] == value["error"]["code"]
        return deepcopy(value)

    HANDLERS[group](phase, request, state)
    assert next(requests, None) is None


def replay_original(writes):
    state = {}
    assert set(writes) == set(OWNERS)
    for owner in OWNERS:
        state[owner] = {}
        assert writes[owner].keys() == HANDLERS.keys()
        for group, entries in writes[owner].items():
            assert len(entries) == 2
            state[owner][group] = {}
            replay(group, owner, "original", entries, state[owner][group], None)
    assert len({item["id"] for groups in state.values() for rows in groups.values()
                for item in rows.values()}) == 8
    return state


def expect(events, group, owner, method, status, path):
    row = next(events)
    assert [row[k] for k in ("group", "owner", "method", "status", "path")] == [
        group, owner, method, status, path]
    if path.startswith("/v1/chatkit/sessions"):
        assert row["cache"] == ["no-store"]
    return row


def grants(i, readings, sessions, events):
    base = "/v1/chatkit/sessions"
    views = iter(readings)

    def check(tenant, status, cancel=False):
        owner, reply, cancelled = next(views)
        assert owner == tenant and cancelled is cancel
        assert reply == dict(sessions[owner], object="q4t.chatkit.session_status", status=status)
        path = base + "/" + reply["id"]
        if cancel:
            expect(events, "ck-cancel", owner, "POST", 200, path + "/cancel")
        observed = expect(events, "ck-observe", owner, "GET", 200, path + "/status")
        assert observed["reply"] == response_hash(reply)
        expect(events, "ck-other", peer(owner), "GET", 404, path + "/status")

    if i < 2:
        owner = OWNERS[i]
        reply = readings[0][1]
        assert reply["id"].startswith("cksess_") and type(reply["expires_at"]) is int
        sessions[owner] = dict(id=reply["id"], expires_at=reply["expires_at"])
        expect(events, "ck-agent", owner, "POST", 201, "/v1/agents")
        expect(events, "ck-issue", owner, "POST", 200, base)
        check(owner, "active")
    if i:
        owner = OWNERS[i - 1]
        check(owner, "active")
        check(owner, "cancelled", True)
        row = next(events)
        assert row["group"] == "ck-close" and row["path"].startswith("/v1/agents/")
        assert [row[k] for k in ("owner", "method", "status")] == [owner, "DELETE", 200]
    if i == 2:
        check("alpha", "cancelled")
    assert next(views, None) is None


def continuation(pages, samples, *, drop_video=False):
    messages = chat_client.restore_stored_messages(
        samples["seconds"]["id"], [chat_client.load_json(pages["seconds"], exact_numbers=True)])
    frame, = messages[0]["content"]
    assert frame["type"] == "video_frames" and len(frame["video_frames"]) == 2
    if drop_video:
        messages.clear()
    messages.append(dict(role="user", content="Reply with just the number. What is 17 plus 25?"))
    body = dict(model="qwen3.8-flash-next", messages=messages, temperature=0, seed=42,
                max_tokens=32, chat_template_kwargs={"enable_thinking": False}, store=False, stream=False)
    return sha256(chat_client.dump_json(body).encode()).hexdigest()


def history(i, row, checks, events, pages, samples):
    base = "/v1/chat/completions"
    keep = pages if i < 2 else ("seconds", "above", "long-above")
    assert list(checks["pages"]) == list(keep)
    for label in keep:
        item = samples[label]["id"]
        hit = expect(events, "old-page", "media", "GET", 200, f"{base}/{item}/messages")
        assert sha256(pages[label].encode()).hexdigest() == hit["reply"] == checks["pages"][label]
    expect(events, "foreign-page", "alpha", "GET", 404, base + "/" + samples["seconds"]["id"] + "/messages")
    if i == 2:
        assert not row["ends"] and "completion" not in checks
        return
    assert len(row["ends"]) == 3
    for label, line in zip(("above", "long-above"), row["ends"][:2], strict=True):
        bad = expect(events, "limit-" + label, "media", "POST", 400, base)
        body = samples[label]["request"].replace('"store":true', '"store":false')
        assert bad["request"] == sha256(body.encode()).hexdigest()
        assert bad["error"] == checks[label]["code"] == "invalid_request"
        assert bad["param"] == checks[label]["param"] == "messages[0].content[0].video_timestamps[1]"
        assert "id=unregistered event=end stage=validation" in line and "released=0 outcome=error" in line
    event = expect(events, "video-continue", "media", "POST", 200, base)
    assert event["request"] == continuation(pages, samples)
    answer = checks["completion"]
    assert event["reply"] == response_hash(answer)
    choice, = answer["choices"]
    assert choice["finish_reason"] == "stop" and choice["message"]["content"] == "42"
    usage = answer["usage"]
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"] == 134
    line = row["ends"][-1]
    assert " id=" + answer["id"] + " event=end stage=response" in line
    assert "released=1 outcome=success reason=completed" in line


def verify(stages, result, plan):
    assert result["protected"] == plan["protected"] and result["registered"] == 794
    assert result["failures"] == [[], [], []]
    pages = read("pages.json.gz")
    assert len(pages) == 29 and pages == read(MEDIA / "device.json.gz")["old"]["read"]
    samples = runpy.run_path(str(MEDIA / "cases.py"))["examples"]()
    saved = replay_original(read("writes.json.gz"))
    sessions = {}
    for i, (tag, row, wire, expected) in enumerate(zip(
            TAGS, result["runs"], stages, (101, 126, 33), strict=True)):
        check_run(tag, row, wire, plan["packages"][row["role"]], expected)
        checks = wire["checks"]
        events = iter(wire["events"])
        for group in ("container", "upload"):
            for turn in (i - 1, i):
                if 0 <= turn < 2:
                    owner = OWNERS[turn]
                    phase = "candidate" if turn == i else "reopened"
                    entries = checks[f"{group}-{owner}-{phase}"]
                    if group == "container" and phase == "candidate":
                        entries = before_renewal(checks, owner, entries)
                    replay(group, owner, phase, entries, saved[owner][group], events)
        grants(i, checks["sessions"], sessions, events)
        history(i, row, checks, events, pages, samples)
        for owner in OWNERS[i:]:
            prior = saved[owner]["container"]
            updates = checks["refresh-" + owner]
            assert [k for k, _ in updates] == [k for k, v in prior.items() if v["expires_after"]["minutes"] <= 2]
            for label, value in updates:
                old = prior[label]
                assert value["last_active_at"] >= old["last_active_at"]
                assert all(value[k] == old[k] for k in ("id", "name", "created_at", "expires_after"))
                event = expect(events, "refresh", owner, "GET", 200, "/v1/containers/" + old["id"])
                assert event["reply"] == response_hash(value)
                prior[label] = deepcopy(value)
        assert next(events, None) is None
    assert len({v["id"] for v in sessions.values()}) == 2
    assert sum(row["http_calls"] for row in result["runs"]) + 9 == 272


def main():
    assert __debug__
    plan = check_plan()
    result = read("results.json.gz")
    stages = [read(tag + ".json.gz") for tag in TAGS]
    verify(stages, result, plan)
    # Change one recorded fact at a time. Never count the same outcome twice.
    for attack in range(9):
        changed = deepcopy(stages)
        checks = changed[1]["checks"]
        if attack == 0:
            checks["pages"]["long-above"] = checks["pages"]["above"]
        elif attack == 1:
            checks["sessions"][2][1]["status"] = "active"
        elif attack == 2:
            checks["container-alpha-reopened"][0][-1]["id"] = "another"
        elif attack == 3:
            checks["upload-alpha-reopened"][-1][-1] = "abd"
        elif attack == 4:
            event = next(e for e in changed[2]["events"] if e["group"] == "ck-other")
            event["status"] = 200
        elif attack == 5:
            checks["completion"]["choices"][0]["message"]["content"] = "43"
        elif attack == 6:
            rows = checks["container-beta-candidate"][-1][-1]["data"]
            next(r for r in rows if r["name"] == "legacy")["last_active_at"] += 1
        elif attack == 7:
            checks["container-beta-candidate"][0][-1]["last_active_at"] -= 1
        else:
            samples = runpy.run_path(str(MEDIA / "cases.py"))["examples"]()
            event = next(e for e in changed[1]["events"] if e["group"] == "video-continue")
            event["request"] = continuation(read("pages.json.gz"), samples, drop_video=True)
        try:
            verify(changed, result, plan)
        except AssertionError:
            continue
        raise AssertionError(f"Invalid observation accepted in case {attack}")
    print("Verified three starts, 272 HTTP requests, two continuations and nine rejected counterexamples.")


if __name__ == "__main__":
    main()
