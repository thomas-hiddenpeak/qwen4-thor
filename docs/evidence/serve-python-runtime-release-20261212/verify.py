"""Reconcile each capacity and package role with its measured programmatic Python exchange."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from capacity_actor import events, only, FORMAT, SOURCE
from tools.serve_recovery import ledger, profile_live_reuse as profiles


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(name):
    return json.loads((HERE / name).read_bytes())


def verify_customer(wire, sdk):
    names = ["file", "python", "stored", "replay", "foreign", "container"]
    assert set(wire) == set(names)
    assert sdk["endpoint_receipts"] == [
        dict(name=name, http_status=status, sha256=digest(wire[name].encode()))
        for name, status in zip(names, (200, 200, 200, 200, 404, 200), strict=True)]
    assert all('"domain_secrets"' not in raw for raw in wire.values())
    timeline = events(wire["python"].encode())
    assert timeline == events(wire["replay"].encode())
    assert [e["sequence_number"] for e in timeline] == list(range(sdk["events"]))
    assert timeline[-1]["type"] == "response.completed"
    response = json.loads(wire["stored"])
    assert response == timeline[-1]["response"] and response["id"] == sdk["id"] and response["status"] == "completed"
    assert json.loads(wire["foreign"])["error"]["code"] == "object_not_found"
    policy = dict(type="allowlist", allowed_domains=["release.test"])
    container = json.loads(wire["container"])
    assert container["id"] == sdk["container"] and container["network_policy"] == policy
    file = json.loads(wire["file"])
    assert file["id"] == sdk["file"] and file["filename"] == "issued.json"
    tool = only(response["tools"], "code_interpreter")
    assert tool["allowed_callers"] == ["programmatic"] and tool["container"]["network_policy"] == policy
    assert tool["container"]["file_ids"] == [file["id"]]
    assert all(response["text"]["format"].get(k) == v for k, v in FORMAT.items())
    parent, child, result, message = (only(response["output"], k) for k in
                                      ("program", "code_interpreter_call", "program_output", "message"))
    assert child["id"] == sdk["call_id"] and child["status"] == "completed" and child["container_id"] == container["id"]
    assert parent["call_id"] == result["call_id"] == sdk["parent"]
    assert not {"caller", "call_id"}.intersection(child) and sdk["caller"] == "programmatic"
    source = SOURCE.read_bytes()
    record = json.loads(source)["publication"]
    answer = {"revision": record["publication_revision"], "primary_prefix": record["primary"][:12]}
    assert sdk["source_sha256"] == digest(source) and sdk["proof"] == sdk["answer"] == answer
    for text in (message["content"][0]["text"], result["result"], child["outputs"][0]["logs"]):
        value = json.loads(text)
        assert value == answer and type(value["revision"]) is int and type(value["primary_prefix"]) is str
    assert sdk["foreign_status"] == 404 and sdk["replay_matches"] and sdk["stored_tools_private"]


def main():
    parent_format = "q4t-profile-business-v203"
    first = profiles.INTEGRATED_RELEASES["q4t-profile-business-v205"]
    second = dict(first, parent="first", receipt="second-receipt")
    chain = profiles.integrated_predecessors({"first": first, "second": second}, profiles.CONTAINER_GRANT_PREDECESSORS)
    assert list(chain) == ["second", "first"] and chain["first"][3] == parent_format
    assert chain["second"][3:] == ("first", first["receipt"], first["witnesses"])
    try:
        profiles.integrated_predecessors({"second": second}, profiles.CONTAINER_GRANT_PREDECESSORS)
    except KeyError:
        pass
    else:
        raise ValueError("Accepted an unregistered predecessor")
    scope, device, lease = (read(name) for name in ("scope.json", "device.json", "lease.json"))
    frozen = read("../serve-python-runtime-freeze-20261212/scope.json")
    busy = read("initial-lease.json")
    assert busy["status"] == "LEASE_BUSY" and busy["child_returncode"] is None
    assert device["starts"] == device["model_requests"] == 4 and device["public_requests"] == 28
    assert scope["previous_publication"] == device["previous"] == 768
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["lease_inherited_by_child"] and lease["nvml_session"]["worker_reaped"]
    assert device["lease_sha256"] == digest((HERE / "lease.json").read_bytes())
    seen = {key: set() for key in ("id", "parent", "call_id", "file", "container")}
    pids, engines = set(), set()
    with tarfile.open(HERE / "capacity.wire.tar.gz", "r:gz") as archive:
        def raw(name):
            member = archive.getmember(name)
            assert member.isfile() and 0 < member.size < 8 << 20
            return archive.extractfile(member).read()
        plan, jobs = (json.loads(raw(n)) for n in ("plan.json", "executions.json"))
        assert plan["registered"] == 768 and plan["actor_sha256"] == digest((HERE / "capacity_actor.py").read_bytes())
        assert plan["source_sha256"] == digest(SOURCE.read_bytes()) and set(jobs) == {"primary", "fallback"}
        for role, group in jobs.items():
            material, verified = (read(role + "-" + n + ".json") for n in ("material", "verification"))
            receipt = profiles.INTEGRATED_RELEASES["q4t-profile-business-v" + ("205" if role == "primary" else "204")]
            assert receipt["acceptance"] == digest((HERE / (role + "-material.json")).read_bytes())
            assert verified["profile_hashes"] == receipt["reviewed"] and len(set(verified["negative_controls"])) == 54
            record = frozen["roles"][role]
            program = plan["programs"][role]
            assert program["engine"] == material["engine"] == scope["roles"][role]["preflight"]["candidate_engine"]
            assert material["frozen"] == scope["native_and_client_commit"] == frozen["frozen"]
            assert material["source"] == record["source"] and material["protocol"] == record["comparison"]["candidate_protocol"]
            assert material["previous_manifest"] == record["comparison"]["manifest"] and set(group) == {"primary", "light"}
            engines.add(material["engine"])
            for cap, execution in group.items():
                name = role + "/" + cap + "/"
                sdk = json.loads(raw(name + "sdk.json"))
                verify_customer(json.loads(gzip.decompress(raw(name + "http.json.gz"))), sdk)
                witness = material["witnesses"][cap]
                assert ledger.digest(witness) == receipt["witnesses"][cap]
                assert witness["customer"] == device["programs"][role][cap] == {k:v for k,v in sdk.items() if k != "endpoint_receipts"}
                assert execution["engine"] == witness["engine"] == material["engine"]
                assert (execution["status"], execution["model_exit"], execution["registered_unchanged"], execution["ports_free"]) == ("PASS", 0, True, True)
                assert (execution["starts"], execution["model_requests"], execution["http_calls"]) == (1, 1, 7)
                for filename, key in [("sdk.json", "customer_sha256"), ("http.json.gz", "wire_sha256"),
                                      ("settings.wire", "configuration"), ("capabilities.wire", "capabilities"),
                                      ("process-arguments.json", "normalized_arguments")]:
                    assert digest(raw(name + filename)) == execution[key]
                for key in seen:
                    assert sdk[key] not in seen[key]
                    seen[key].add(sdk[key])
                assert execution["pid"] not in pids
                pids.add(execution["pid"])
        samples = [json.loads(line) for line in raw("nvml-queries.jsonl").splitlines()]
        assert {pid for sample in samples for pid in sample["pids"]} == pids and samples[-1]["pids"] == []
    assert len(engines) == 2 and len(pids) == 4
    print("Four actual Python workspace and capacity results, 28 HTTP requests and 108 tamper controls verified.")


if __name__ == "__main__":
    main()
