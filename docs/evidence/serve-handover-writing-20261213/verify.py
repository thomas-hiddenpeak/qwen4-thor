"""Verify the original public requests, process receipts and captured regressions on CPU."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import tarfile


HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "serve-assistants-terminal-release-20261213"


def response(wire, name):
    return json.loads(wire[name]["response"])


def events(row):
    return [json.loads(line[6:]) for line in row["response"].splitlines()
            if line.startswith("data: {")]


def message(row):
    completed, = [ev for ev in events(row) if ev.get("object") == "thread.message"
                  and ev.get("status") == "completed"]
    return completed


def check():
    summary = json.loads((HERE / "summary.json").read_bytes())
    pub = json.loads((BASE / "issued.json").read_bytes())["publication"]
    assert pub["publication_revision"] == summary["registered_revision"] == 774
    archive = HERE / "runs.tar.gz"
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == summary["archive_sha256"]
    with tarfile.open(archive) as tar:
        def data(path):
            return tar.extractfile(path).read()

        def load(path):
            return json.loads(data(path))

        def captures(path):
            return json.loads(gzip.decompress(data(path + "/http.json.gz")))

        protected = None
        wires = {}
        for name, counts in {"comparison": (11, 8), "candidate": (10, 7), "invalid": (2, 0),
                             "schema_failure": (4, 1), "followup": (9, 3)}.items():
            wire = wires[name] = captures(name)
            result = load(name + "/result.json")
            lease = load(name + "/exit.json")
            observed = summary["observations"][name]
            assert (len(wire), observed["generations"]) == counts and observed["starts"] == 1
            assert result["registered_revision"] == 774 and result["manifest"] == pub["primary"]
            assert result["model_exit"] == 0 and result["ports_free"] and result["protected_unchanged"]
            assert len(result["protected"]) == 13 and protected in (None, result["protected"])
            protected = result["protected"]
            success = name not in {"invalid", "schema_failure"}
            assert result["status"] == ("PASS" if success else "INCOMPLETE")
            if success:
                assert (result["business"]["requests"], result["business"]["generations"]) == counts
            assert lease["status"] == ("COMPLETED" if success else "COMMAND_FAILED")
            assert lease["compute_backend"] == "nvml" and lease["nvml_session"]["worker_reaped"]
            samples = [json.loads(line) for line in data(name + "/nvml-queries.jsonl").splitlines()]
            assert len(samples) == lease["nvml_session"]["completed_queries"] > 0
            assert all(s["status"] == "OK" and set(s["pids"]) <= {result["pid"]} for s in samples)
            log = [json.loads(line) for line in data(name + "/events.jsonl").splitlines()]
            assert log[0]["event"] == "lease_acquired" and log[-1]["event"] == "lease_released"
            assert observed["seconds"] == round(log[-1]["monotonic"] - log[0]["monotonic"], 3)
            assert all(r["status"] == 200 for r in wire.values()) == success

        totals = summary["totals"]
        for key in ("starts", "http", "generations", "seconds"):
            assert totals[key] == round(sum(r[key] for r in summary["observations"].values()), 3)
        old, fixed, bad, regression, later = [wires[k] for k in (
            "comparison", "candidate", "invalid", "schema_failure", "followup")]
        refusal, = message(old["run_stream"])["content"]
        assert refusal == response(old, "get_messages")["data"][0]["content"][0]
        assert refusal["type"] == "refusal" and refusal["refusal"] == response(old, "chat")["choices"][0]["message"]["refusal"]
        token_counts = load("cpu/tokenizer.json")["cases"]
        control = load("comparison/plan.json")["framing_alternative"]
        texts = {}
        for case in ("handover", "record", "unavailable"):
            current, alternative = (old[case + "_" + arm] for arm in ("current", "normal_first"))
            left, right = current["request"].copy(), alternative["request"].copy()
            first, second = left.pop("prompt"), right.pop("prompt")
            framing = first.split("# Response encoding", 1)[1].split("<|im_end|>", 1)[0].split("\n\nThe training timetable", 1)[0]
            assert second == first.replace("# Response encoding" + framing, control, 1)
            assert left == right and left["temperature"] == 0 and left["top_p"] == 0.75
            for arm in ("current", "normal_first"):
                key = case + "_" + arm
                texts[key] = response(old, key)["choices"][0]["text"]
                assert response(old, key)["usage"]["prompt_tokens"] == token_counts[key]["tokens"]
                assert token_counts[key]["prompt_sha256"] == hashlib.sha256(old[key]["request"]["prompt"].encode()).hexdigest()
        assert texts["handover_current"] == "<q4t_refusal>" + refusal["refusal"] + "</q4t_refusal>"
        assert texts["record_current"].startswith("<q4t_refusal>")
        assert texts["unavailable_current"] == texts["unavailable_normal_first"]
        assert "unavailable" in texts["unavailable_current"] and texts["unavailable_current"].endswith("</q4t_refusal>")
        plain, = message(fixed["run_stream"])["content"]
        assert plain == response(fixed, "stored_messages")["data"][0]["content"][0]
        assert fixed["run_stream"]["request"]["thread"] == old["run_stream"]["request"]["thread"]
        assert fixed["chat"]["request"] == old["chat"]["request"]
        assert plain["type"] == "text" and plain["text"]["value"] == response(fixed, "chat")["choices"][0]["message"]["content"] == texts["handover_normal_first"]
        paragraphs = plain["text"]["value"].strip().split("\n\n")
        assert len(paragraphs) == 4 and all(word in par.lower() for word, par in zip(("readiness", "cancel", "log", "request"), paragraphs))
        expected = {"revision": pub["publication_revision"], "desired": pub["desired"],
                    "protected_files": pub["protected_files"]}
        assert expected == {"revision": 774, "desired": "STOPPED", "protected_files": 13}
        strict = response(fixed, "strict")["output"][-1]["content"][0]
        assert strict["type"] == "output_text" and json.loads(strict["text"]) == expected
        denial = events(fixed["refusal"])
        final_refusal = denial[-1]["response"]["output"][-1]["content"][0]["refusal"]
        assert final_refusal == "".join(ev["delta"] for ev in denial if ev["type"] == "response.refusal.delta")
        assert [ev["refusal"] for ev in denial if ev["type"] == "response.refusal.done"] == [final_refusal]
        invoke, = response(fixed, "tool")["choices"][0]["message"]["tool_calls"]
        assert invoke["function"]["name"] == "read_release_record" and json.loads(invoke["function"]["arguments"]) == {}
        returned = fixed["tool_result"]["request"]["messages"][-1]
        assert returned["tool_call_id"] == invoke["id"] and json.loads(returned["content"]) == expected
        visual = response(fixed, "visual")["output"][-1]["content"][0]
        assert visual["type"] == "output_text" and visual["text"].strip() == "Blue"
        assert bad["first"]["status"] == 400 and bad["first"]["request"]["max_completion_tokens"] == 192
        assert response(bad, "first")["error"]["param"] == "max_completion_tokens"
        assert regression["first"]["request"]["max_completion_tokens"] == later["first"]["request"]["max_completion_tokens"] == 768
        assert regression["second"]["status"] == 400 and later["second"]["status"] == 200
        assert response(regression, "second")["error"]["param"] == "input[1].content[0].type"
        failed = load("schema_failure/persisted.json")
        assert failed["runs"] == failed["generation_decodes"] == 1
        prior, = message(later["first"])["content"]
        next_part, = message(later["second"])["content"]
        assert prior["type"] == "refusal" and prior["refusal"] == final_refusal
        assert next_part["type"] == "text"
        history = response(later, "history")["data"]
        assert [r["role"] for r in history] == ["user", "assistant", "user", "assistant"]
        for name, row in (("first", history[1]), ("second", history[3])):
            assert row == message(later[name])
            completed, = [ev for ev in events(later[name]) if ev.get("object") == "thread.run"
                          and ev.get("status") == "completed"]
            assert completed == response(later, "stored_" + name)
            assert completed["id"] == row["run_id"]
        for text in (texts["record_normal_first"], next_part["text"]["value"],
                     response(later, "plain_chat")["choices"][0]["message"]["content"],
                     response(fixed, "tool_result")["choices"][0]["message"]["content"]):
            assert all(re.search(r"\b" + re.escape(str(v)) + r"\b", text, re.I) for v in expected.values())
        stored = load("followup/stored-input.json")
        assert later["response_inputs"]["path"].split("/")[2] == stored["second_response"]
        for items in (stored["request_input"], stored["own_input"], response(later, "response_inputs")["data"]):
            assert [i["role"] for i in items] == ["user", "assistant", "user"]
            item = items[1]
            assert item["type"] == "message" and item["status"] == "completed"
            assert item["id"] == message(later["first"])["id"] and item["content"] == [prior]
        replays = json.loads(gzip.decompress(data("cpu/replay.json.gz")))
        assert len(replays) == 12 and sum(not v["previous_admission"]["valid"] for v in replays.values()) == 8
        assert all(v["current_admission"]["valid"] and v["run_prompt"] == v["chat_prompt"] for v in replays.values())
        passed = []
        for name, count in (("native", 17), ("budget", 9), ("history-fixed", 6)):
            report = data("cpu/" + name + ".txt")
            assert f"{count} tests, {count} passed, 0 failed, 0 skipped".encode() in report
            passed.extend(line for line in report.splitlines() if line.startswith(b"[PASS] "))
        assert len(passed) == len(set(passed)) == 32
        assert b"[FAIL] assistant_next_run_keeps_refusals_in_thread_history" in data("cpu/history-red.txt")
        assert load("followup/plan.json")["engine"] == summary["final_engine"] == load("followup/result.json")["engine"]
        assert load("followup/exit.json") == json.loads((HERE / "lease.json").read_bytes())
    print("Verified the observed refusals and 400, eight failed historical inputs, corrected writing, tool results and the typed subsequent Run.")


if __name__ == "__main__":
    check()
