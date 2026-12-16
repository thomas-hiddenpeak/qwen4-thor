"""Reconcile client process boundaries with independent service and release observations."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
APP = "tools/examples/response_project_receipt.py"
RECORD = "docs/evidence/serve-storage-guard-release-20261216/issued.json"
SOURCE = dict(sha256=sha256((ROOT/RECORD).read_bytes()).hexdigest(),
              publication_revision=792, citation=f"[{RECORD}:L4-L6]")


def read(path):
    return json.loads((HERE/path).read_bytes())


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def check_chat(rows):
    with gzip.open(HERE.parent/"serve-chat-creation-receipt-20261217/observation.json.gz") as f:
        business = json.load(f)["after"]["business"]
    proof = dict(**SOURCE, call_id=business["reads"][0]["call_id"],
                 completion_id=business["ids"]["answer"])
    assert set(rows) == {"role", "arguments", "restart"}
    for name, count in (("role", 1), ("arguments", 2), ("restart", 0)):
        steps = rows[name]
        first = [("start-"+str(count), 74, ["tool-first", "committed-"+str(count)])] if count else [
            ("start-no-data", 74, ["tool-first"]), ("recover-1", 74, ["tool-lookup", "committed-1"])]
        assert [(s["action"],s["exit"],s["events"]) for s in steps] == first + [
            ("recover-2", 74, ["tool-lookup","committed-2"]),
            ("recover-1", 74, ["tool-lookup","committed-1"]),
            ("reject-id", 0, ["tool-lookup","conflict"]),
            ("reject-args", 0, ["tool-lookup","conflict"]),
            ("resume", 0, ["tool-lookup","read","answer-first",proof]),
            ("resume", 0, [proof])]
        hashes = [s["capture"] for s in steps]
        assert all(len(h) == 64 for h in hashes) and hashes[-7] != hashes[-6]
        assert len(set(hashes[-6:-2])) == 1 and hashes[-2] == hashes[-1] != hashes[-3]


def check(b):
    assert b["status"] == "PASS" and b["config"]["sha256"] == SOURCE["sha256"]
    assert b["config"]["record"] == RECORD and b["config"]["tenant"] == "alpha"
    assert b["caps"]["responses"]["creation_receipt"]["lookup_field"] == "q4t_replay_only"
    assert b["requests"][0] == dict(request="capabilities", method="GET", status=200)
    acts = b["actions"]
    assert [a["job"] for a in acts] == ["poll"]*4+["lost"]*4
    assert [a["action"] for a in acts] == ["start","cut-answer-id","resume","resume",
                                           "drop-call-create","drop-answer-create","resume","resume"]
    assert [a["code"] for a in acts] == [0,74,0,0,74,74,0,0]
    assert [a["start"] for a in acts] == [True,False,False,False]*2
    assert len({r["pid"] for a in acts for r in a["rows"]}) == 8
    assert all(len({r["pid"] for r in a["rows"]})==1 for a in acts)
    assert {r["sdk"] for a in acts for r in a["rows"]} == {"2.8.1","2.33.0","3.42.1","3.55.1"}
    assert b["requests"][1:] == [dict(r,job=a["job"]) for a in acts for r in a["rows"] if "request" in r]
    keys, ids, traces = set(), set(), set()
    for index, job in enumerate(("poll","lost")):
        seq = acts[4*index:4*index+4]
        rows = [r for a in seq for r in a["rows"]]
        assert [r["read"] for r in rows if "read" in r] == [SOURCE]
        assert [r["saved"] for r in rows if "saved" in r] == (["intent","call-id"] if not index else ["intent"]) + [
            "claim","result","answer-id","final"]
        requests = [r for r in rows if "request" in r]
        assert [r["request"] for r in requests] == (["call-create","call-get","answer-create","answer-get"]
                if job=="poll" else ["call-create","call-lookup","answer-create","answer-lookup"])
        replies = [r for r in rows if "http" in r]
        assert len(replies) == 4
        saved = {r["saved"]:r["value"] for r in rows if "saved" in r}
        source = saved["result"]
        assert source["source"] == SOURCE and source["binding"] == saved["claim"]
        first, second = saved["intent"],source["answer"]
        assert first["key"] != second["key"]
        keys.update([first["key"],second["key"]])
        for req,reply in zip(requests,replies):
            name = req["request"]
            op = first if name.startswith("call-") else second
            assert req["retries"] == 0 and reply["turn"] == name and reply["http"] == 200
            assert reply["request_id"]
            traces.add(reply["request_id"])
            if name.endswith("-get"):
                assert req["method"] == "GET" and reply["mime"] == "application/json"
                assert req["rid"] == saved[name[:-3]+"id"]["id"]
            else:
                assert req["method"] == "POST" and req["key"] == op["key"]
                assert req["body"] == (dict(op["body"],q4t_replay_only=True) if name.endswith("lookup") else op["body"])
                assert reply["mime"] == ("text/event-stream" if op["body"]["stream"] else "application/json")
        snapshots = [r["response"] for r in rows if "response" in r]
        assert [r["status"] for r in snapshots] == ([] if index else ["queued"]) + ["completed","queued","completed"]
        if not index:
            assert seq[0]["rows"][-1]["pending"] == "queued" and seq[1]["rows"][-1]["saved"] == "answer-id"
            assert saved["call-id"] == dict(operation=digest(first),id=snapshots[0]["id"])
            assert snapshots[0]["id"] == snapshots[1]["id"] == seq[0]["rows"][-1]["rid"]
        else:
            assert all(a["rows"][-1]["http"] == 200 for a in seq[:2])
        call, pending, answer = snapshots[-3:]
        ids.update([call["id"],answer["id"]])
        assert saved["answer-id"] == dict(operation=digest(second),id=pending["id"])
        assert pending["id"] == answer["id"] and answer["previous_response_id"] == call["id"]
        assert all(s["store"] and s["background"] and s["model"] == b["config"]["model"] for s in snapshots)
        assert call["metadata"] == first["body"]["metadata"]
        assert pending["metadata"] == answer["metadata"] == second["body"]["metadata"]
        assert len(call["output"]) == 1
        tool = call["output"][0]
        assert tool["type"] == "function_call" and tool["name"] == "read_release_record"
        assert tool["status"] == "completed" and json.loads(tool["arguments"]) == {}
        assert saved["claim"]["call_id"] == tool["call_id"] and saved["claim"]["response_id"] == call["id"]
        assert saved["claim"]["arguments"] == digest(tool["arguments"])
        assert second["body"]["previous_response_id"] == call["id"]
        assert second["body"]["input"] == [dict(type="function_call_output",call_id=tool["call_id"],
                                               output=json.dumps(dict(publication_revision=792)))]
        message, = answer["output"]
        part, = message["content"]
        assert (message["role"],message["status"],part["type"],part["text"]) == ("assistant","completed","output_text","792")
        proof = dict(**SOURCE, call_id=tool["call_id"], response_id=answer["id"],previous_response_id=call["id"])
        assert saved["final"] == dict(result=digest(source),answer=proof)
        assert [r["proof"] for r in rows if "proof" in r] == [proof,proof]
        assert b["answers"][job] == proof and len(seq[-1]["rows"]) == 1
        previous,before,after,done = b["observations"][3*index:3*index+4]
        assert [r["label"] for r in (before,after,done)] == [job+s for s in ("-call","-answer","-done")]
        for key, field in (("prompt","input_tokens"),("generated","output_tokens")):
            assert before[key]-previous[key] == call["usage"][field] > 0
            assert after[key]-before[key] == answer["usage"][field] > 0
            assert done[key] == after[key]
    assert (len(keys),len(ids),len(traces)) == (4,4,8)
    assert len(b["observations"]) == 7
    for r in b["observations"]:
        assert r["ready"]==200 and r["events"] == b["observations"][0]["events"]
        assert r["body"]==r["active"]==0 and not any(r["jobs"][k] for k in (
            "owned","running","queued","uncertain","input_bytes","input_reserved_bytes"))


def main():
    old, new = read("before.json"), read("after.json")
    assert old["source_sha256"] == read("../serve-chat-tool-prefix-20261217/change-validation.json")["inputs"][APP]
    assert new["source_sha256"] == sha256((ROOT/APP).read_bytes()).hexdigest()
    assert old["call_id"] == new["call_id"] != old["changed"] == new["changed"]
    assert old["claim"] and old["reads"]==1 and old["error"]=="AssertionError"
    assert not new["claim"] and new["reads"]==0 and new["error"]=="ProtocolError"
    chat=read("chat.json")["scenarios"]
    check_chat(chat)
    logs=(HERE/"unit.log").read_text()
    assert "Ran 27 tests" in logs and logs.count(" ... ok")==27 and logs.strip().endswith("OK")
    dry=[json.loads(line) for line in (HERE/"dry.log").read_text().splitlines()]
    assert len(dry)==4 and all(r["processes"]==5 and r["interrupted"]==2 and r["revision"]==792 for r in dry)
    lease, device=read("lease.json"),read("thor.json")
    data=json.loads(gzip.decompress((HERE/"observation.json.gz").read_bytes()))
    events, queries, run=data["events"],data["queries"],data["after"]
    assert lease["status"]=="COMPLETED" and lease["child_returncode"]==0 and lease["lease_inherited_by_child"]
    assert lease["nvml_session"]["worker_reaped"] and lease["nvml_session"]["completed_queries"]==len(queries)==50
    assert all(q["status"]=="OK" and set(q["pids"] or []) <= {run["pid"]} for q in queries)
    assert events[0]["event"]=="lease_acquired" and events[-1]["event"]=="lease_released"
    assert events[-1]["monotonic"]-events[0]["monotonic"]==device["seconds"] < 300
    assert device["arch"]=="aarch64" and "Thor" in device["model"] and device["registered_state"]=="STOPPED"
    assert device["lease_released"] and device["credentials_removed"] and device["policy_removed"]
    assert not device["active_processes_remaining"] and device["cleanup"]["after"]["removed"]
    assert run["status"]=="PASS" and run["starts"]==1 and run["model_exit"]==0 and run["ports_free"]
    assert run["protected_unchanged"] and len(run["protected"])==13 and run["registered_revision"]==792
    assert run["pid"]==run["business"]["model_pid"] and "shutdown complete (0 in-flight remaining)" in run["trace"][-2]
    assert run["engine"]==read("../serve-dense-chat-page-20261217/native.json")["engine"]
    assert run["ingress"]==json.loads(gzip.decompress((HERE.parent/"serve-dense-chat-page-20261217/ingress.json.gz").read_bytes()))["binary"]
    assert run["registered_engine"]==json.loads((ROOT/RECORD).read_bytes())["publication"]["engine"]
    b=run["business"]
    check(b)
    tests=[(b,check,path) for path in [
        ("actions",1,"code"), ("actions",0,"rows",-1,"rid"), ("actions",1,"rows",4,"read"),
        ("actions",2,"rows",-1,"proof"), ("requests",7,"key"), ("observations",6,"generated"),
        ("actions",6,"rows",4,"response","previous_response_id"), ("answers","lost","publication_revision")]]
    tests.extend((chat,check_chat,("role",n,key)) for n,key in [(2,"capture"),(3,"events"),(4,"exit"),(6,"events")])
    for obj,checker,path in tests:
        altered = ptr = deepcopy(obj)
        for key in path[:-1]:
            ptr=ptr[key]
        assert path[-1] in ptr
        ptr[path[-1]]="changed"
        try:
            checker(altered)
        except AssertionError:
            continue
        raise AssertionError(path)
    print("PASS 27 contracts, 4 SDKs, 22 Chat processes, 8 live SDK processes, 9 TLS requests, 12 mutations")


if __name__=="__main__":
    main()
