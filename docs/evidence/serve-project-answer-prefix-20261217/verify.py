"""Reconcile client process boundaries with independent service and release observations."""
import sys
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



def check_prefix(committed, operation, answer):
    sys.path.insert(0,str(ROOT))
    from tools.serve_responses import stream_client as client
    types = ["created", "queued", "in_progress", "output_item.added",
             "content_part.added", "output_text.delta"]
    assert [r["type"] for r in committed] == ["response."+s for s in types]
    assert [r["sequence_number"] for r in committed] == list(range(6))
    assert committed[-1]["delta"] == "7"
    chain = data = bytes.fromhex(digest(operation))
    for event in committed:
        frame = json.dumps(event,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        chain = sha256(chain+frame).digest()
        data += len(frame).to_bytes(4,"big") + chain + frame
    assert len(data) == 4459 and data == gzip.decompress((HERE/"answer-events.gz").read_bytes())

    def get(resource):
        ids = []
        def retrieve(identifier):
            ids.append(identifier)
            return resource
        returned = client.read_response_terminal(
            iter(deepcopy(committed)),request=operation["body"],response_id=answer["id"],
            cursor=client.ResponseStreamCursor(),retrieve_stored=retrieve)
        assert ids == [answer["id"]]
        return returned
    assert get(answer) == answer
    for field in ("id", "text"):
        forged = deepcopy(answer)
        item = forged["output"][0]
        if field == "id":
            item["id"] = "msg_replaced"
        else:
            item["content"][0]["text"] = "892"
        try:
            get(forged)
        except client.ResponseStreamProtocolError:
            continue
        raise AssertionError(field)


def check(b):
    assert b["status"] == "PASS" and b["config"]["sha256"] == SOURCE["sha256"]
    assert b["config"]["record"] == RECORD and b["config"]["tenant"] == "alpha"
    assert b["caps"]["responses"]["creation_receipt"]["lookup_field"] == "q4t_replay_only"
    assert b["requests"][0] == dict(request="capabilities", method="GET", status=200)
    acts = b["actions"]

    assert [a["job"] for a in acts] == ["poll"]*4
    assert [a["action"] for a in acts] == ["start","cut-delta","resume","resume"]
    assert [a["code"] for a in acts] == [0,74,0,0]
    assert [a["start"] for a in acts] == [True,False,False,False]
    assert len({r["pid"] for a in acts for r in a["rows"]}) == 4
    assert all(len({r["pid"] for r in a["rows"]})==1 for a in acts)
    assert [set(r["sdk"] for r in a["rows"]) for a in acts] == [
        {"3.55.1"},{"2.8.1"},{"3.42.1"},{"2.33.0"}]
    assert b["requests"][1:] == [dict(r,job=a["job"]) for a in acts for r in a["rows"] if "request" in r]
    traces, job, seq = set(), "poll", acts
    rows = [r for a in seq for r in a["rows"]]
    assert [r["read"] for r in rows if "read" in r] == [SOURCE]
    assert [r["saved"] for r in rows if "saved" in r] == [
        "intent","call-id","claim","result","answer-id","final"]
    requests = [r for r in rows if "request" in r]
    assert [r["request"] for r in requests] == ["call-create","call-get","answer-create","answer-get"]
    replies = [r for r in rows if "http" in r]
    assert len(replies) == 4
    saved = {r["saved"]:r["value"] for r in rows if "saved" in r}
    source = saved["result"]
    assert source["source"] == SOURCE and source["binding"] == saved["claim"]
    first, second = saved["intent"],source["answer"]
    assert first["key"] != second["key"]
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
            assert req["body"] == op["body"]
            assert reply["mime"] == ("text/event-stream" if op["body"]["stream"] else "application/json")
    snapshots = [r["response"] for r in rows if "response" in r]

    assert [r["status"] for r in snapshots] == ["queued","completed","queued","completed"]
    assert seq[0]["rows"][-1]["pending"] == "queued"
    assert saved["call-id"] == dict(operation=digest(first),id=snapshots[0]["id"])
    assert snapshots[0]["id"] == snapshots[1]["id"] == seq[0]["rows"][-1]["rid"]
    call, pending, answer = snapshots[-3:]
    assert call["id"] != answer["id"]
    prefix = [r["committed"] for r in rows if "committed" in r]
    assert seq[1]["rows"][-1]["committed"] == prefix[-1]
    assert prefix[0]["response"] == pending
    assert saved["answer-id"] == dict(operation=digest(second),id=pending["id"])
    assert pending["id"] == answer["id"] and answer["previous_response_id"] == call["id"]
    check_prefix(prefix, second, answer)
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
    previous,before,after,done = b["observations"]
    assert [r["label"] for r in (before,after,done)] == [job+s for s in ("-call","-answer","-done")]
    for key, field in (("prompt","input_tokens"),("generated","output_tokens")):
        assert before[key]-previous[key] == call["usage"][field] > 0
        assert after[key]-before[key] == answer["usage"][field] > 0
        assert done[key] == after[key]
    assert len(traces) == 4 and (done["prompt"],done["generated"]) == (479,22)
    for r in b["observations"]:
        assert r["ready"]==200 and r["events"] == b["observations"][0]["events"]
        assert r["body"]==r["active"]==0 and not any(r["jobs"][k] for k in (
            "owned","running","queued","uncertain","input_bytes","input_reserved_bytes"))


def main():

    old,new = read("before.json"),read("after.json")
    for scenario in ("changed-text","changed-item","extends"):
        row = dict(outcome=792,final=True,reads=1,requests=["call-create","answer-create","answer-get"])
        assert old[scenario] == row
        if scenario != "extends":
            row.update(outcome="ResponseStreamProtocolError",final=False)
        assert new[scenario] == row
    logs=(HERE/"unit.log").read_text()
    assert "Ran 32 tests" in logs and logs.count(" ... ok")==32 and logs.strip().endswith("OK")
    dry=[json.loads(line) for line in (HERE/"dry.log").read_text().splitlines()]
    sdks=["python-"+v for v in ("2.8.1","2.33.0","3.42.1","3.55.1")]
    assert dry==[dict(sender=s,reader=r,processes=6,interrupted=1,reads=1,
                      requests=["call-create","call-get","answer-create"]+["answer-get"]*3,
                      conflicts=["id","text"],prefix="7",revision=792,offline=True)
                 for s,r in zip(sdks,sdks[1:]+sdks[:1])]
    failed=read("first-attempts.json")
    assert "Stored Response differs" in failed["initial.err"] and "AssertionError" in failed["labels.err"]
    lease, device=read("lease.json"),read("thor.json")
    data=json.loads(gzip.decompress((HERE/"observation.json.gz").read_bytes()))
    events, queries, run=data["events"],data["queries"],data["after"]
    assert lease["status"]=="COMPLETED" and lease["child_returncode"]==0 and lease["lease_inherited_by_child"]
    assert lease["nvml_session"]["worker_reaped"] and lease["nvml_session"]["completed_queries"]==len(queries)==43
    assert all(q["status"]=="OK" and set(q["pids"] or []) <= {run["pid"]} for q in queries)
    assert events[0]["event"]=="lease_acquired" and events[-1]["event"]=="lease_released"
    assert events[-1]["monotonic"]-events[0]["monotonic"]==device["seconds"] < 300
    assert device["arch"]=="aarch64" and "Thor" in device["model"] and device["registered_state"]=="STOPPED"
    assert device["lease_released"] and device["credentials_removed"] and device["policy_removed"]
    assert not device["active_processes_remaining"] and device["cleanup"]["after"]["removed"]
    assert run["status"]=="PASS" and run["starts"]==1 and run["model_exit"]==0 and run["ports_free"]
    assert run["protected_unchanged"] and len(run["protected"])==13 and run["registered_revision"]==792
    assert run["pid"]==run["business"]["model_pid"] and "shutdown complete (0 in-flight remaining)" in run["trace"][-2]
    assert run["engine"]==read("../serve-dense-json-admission-20261217/native.json")["engine"]
    assert run["ingress"]==json.loads(gzip.decompress((HERE.parent/"serve-dense-json-admission-20261217/ingress.json.gz").read_bytes()))["binary"]
    assert run["registered_engine"]==json.loads((ROOT/RECORD).read_bytes())["publication"]["engine"]
    b=run["business"]
    check(b)

    for path in [
        ("actions",1,"code"), ("actions",0,"rows",-1,"rid"), ("actions",1,"rows",4,"read"),
        ("actions",2,"rows",-1,"proof"), ("requests",3,"key"), ("observations",3,"generated"),
        ("actions",2,"rows",2,"response","previous_response_id"), ("answers","poll","publication_revision"),
        ("actions",1,"rows",13,"committed","item","id"),("actions",1,"rows",15,"committed","delta")]:
        altered = ptr = deepcopy(b)
        for key in path[:-1]:
            ptr=ptr[key]
        assert path[-1] in ptr
        ptr[path[-1]]="changed"
        try:
            check(altered)
        except AssertionError:
            continue
        raise AssertionError(path)
    print("PASS 32 contracts, 24 offline processes, 4 live clients, 5 TLS requests, 6 durable events, 12 mutations")


if __name__=="__main__":
    main()
