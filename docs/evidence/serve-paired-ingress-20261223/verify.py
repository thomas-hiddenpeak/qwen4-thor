"""Check exact capacity record reuse against the replacement TLS frontend."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
ACTOR_ROOT = HERE.parent / "serve-reader-provider-release-20261215"
sys.path.insert(0, str(ACTOR_ROOT))
from capacity_actor import check_http, READER
sys.path.insert(0, str(HERE.parent / "serve-responses-group-20261215"))
from delegated import verify as verify_delegated
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_recovery import profile_live_reuse


def read(path):
    return json.loads(path.read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def reject_wrong_caller(wire, sdk):
    mutated = copy.deepcopy(wire)
    dispatch = json.loads(mutated["dispatch"]["body"])
    dispatch["output"][1]["caller"]["caller_id"] = sdk["child"]
    mutated["dispatch"]["body"] = json.dumps(dispatch)
    try:
        check_http(mutated, sdk)
    except AssertionError:
        return
    raise AssertionError("Mismatched project tool caller accepted")


def compressed(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def shutdown(q):
    assert q["event"] == "server_destroyed" and q["enabled"] and not q["poisoned"]
    assert q["physical_ram_limit"] is False and q["peak_bytes"] > 0
    for name in ("charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes", "entries",
                 "byte_rejections", "entry_rejections", "stream_rejections", "contract_failures", "backend_failures"):
        assert q[name] == 0, name


def citations(role, summary, issued):
    record = compressed(role + "-citations.json.gz")
    assert record["report"] == summary
    assert [p["status"] for p in summary["requests"]] == [200] * 5 + [404] + [200] * 5 + [404]
    assert len({row["owner"] for row in summary["answers"]}) == 2
    wire = record["wire"]
    for name, answer in zip(("direct", "program"), summary["answers"], strict=True):
        assert answer["label"] == name
        body = wire[name + "-download.wire"]
        assert body == "rev" + str(issued["publication_revision"]) + "-" + issued["primary"][:12]
        assert digest(body.encode()) == answer["sha256"]
        stored = json.loads(wire[name + "-stored.wire"])
        text = stored["output"][-1]["content"][0]
        assert text["annotations"] == [answer["ref"]] and text["text"] == answer["url"]
        cite = answer["ref"]
        assert cite["type"] == "container_file_citation" and cite["container_id"] == answer["owner"]
        assert text["text"][cite["start_index"]:cite["end_index"]] == "sandbox:/mnt/data/" + cite["filename"]
        assert json.loads(wire[name + "-file.wire"])["id"] == cite["file_id"]
        for suffix in (".wire", "-replay.wire"):
            events = [json.loads(l[5:]) for l in wire[name + suffix].splitlines()
                      if l.startswith("data:") and l[5:].strip() != "[DONE]"]
            assert events[-1]["type"] == "response.completed"
            assert events[-1]["response"]["output"] == stored["output"]


def stable_settings(raw):
    # Only generated credentials, listener ports and runtime observations vary.
    settings = json.loads(raw)
    active = settings["current_client_policy"].pop("sha256")
    assert settings["client_policy"].pop("sha256") == active and len(active) == 64
    ports = {settings["listeners"][k].pop("port") for k in ("operations", "public")}
    assert len(ports) == 2 and all(1024 <= port <= 65535 for port in ports)
    for key in ("before_metadata", "before_allocations", "before_ready"):
        assert settings["startup_memory"]["checks"][key].pop("observed_available_bytes") > 0
    assert settings["cache_io"]["prefix"].pop("worker_rss_observed_bytes") >= 0
    return settings


def verify_routes(packages, ingress):
    rejected = set((HERE / "refusal.txt").read_text().splitlines())
    assert len(rejected) == 4
    profiles = set()
    bindings = []
    for role, version in (("primary", 229), ("fallback", 228)):
        group = profile_live_reuse.INTEGRATED_RELEASES["q4t-profile-business-v" + str(version)]
        package = packages[role]
        assert group["ingress"] == package["ingress_sha256"] != ingress
        assert group["reviewed"] == package["profile_sha256"]
        acceptance = group["acceptance"]
        route = {"acceptance_sha256": acceptance}
        key = (acceptance, ingress)
        assert profile_live_reuse.REFRESHED_INGRESS_RECORDS[key] == set(group["reviewed"].values())
        other = packages["primary" if role == "fallback" else "fallback"]
        for cap, pin in group["reviewed"].items():
            profiles.add(pin)
            bindings.append(dict(role=role, profile=cap, manifest=package["manifest_sha256"],
                                 sha256=pin, observed=ingress, previous=group["ingress"],
                                 unmeasured="rejected"))
            rejected.remove(f"{role} {cap} {pin} {acceptance} "
                            "installed ingress differs from the qualified Live business route")
            profile_live_reuse.verify_ingress(route, group["ingress"], pin)
            profile_live_reuse.verify_ingress(route, ingress, pin)
            for wrong, record in ((ingress, None), (ingress, "0" * 64), ("0" * 64, pin),
                                  (ingress, other["profile_sha256"][cap])):
                try:
                    profile_live_reuse.verify_ingress(route, wrong, record)
                except ValueError:
                    continue
                raise AssertionError((role, cap, wrong, record))
    assert not rejected and len(profiles) == 4
    assert bindings == read(HERE / "binding.json")


def main():
    origin = HERE.parent / "serve-native-continuity-20261223"
    pair = HERE.parent / "serve-registered-continuity-20261223" / "packages.json"
    issuance = HERE.parent / "serve-combined-delivery-20261217" / "issued.json"
    previous = read(issuance)["publication"]
    packages, programs = read(pair), read(origin / "programs.json")
    selector = HERE.parent / "serve-prompt-selector-20261223"
    ingress = read(selector / "build.json")["binary"]
    assert ingress == read(selector / "result.json")["entry"]["ingress"]
    assert ingress == "597e5c80b88819936390d10dcc9b3f87f687751f03311e2d6cf591931b52b439"
    assert set(programs) == set(packages) == {"primary", "fallback"}
    assert len({p["binary"] for p in packages.values()}) == 2
    lease = read(HERE / "lease.json")
    assert lease["lease_inherited_by_child"] and lease["nvml_session"]["worker_reaped"]
    with tarfile.open(HERE / "capacity.wire.tar.gz") as now, \
            tarfile.open(origin / "capacity.wire.tar.gz") as prior:
        def raw(name):
            return now.extractfile(name).read()

        def old(name):
            return prior.extractfile(name).read()

        def item(name):
            return json.loads(raw(name))

        plan, post, jobs = map(item, ("plan.json", "post.json", "executions.json"))
        assert plan["registered"] == post["registered"] == previous["publication_revision"] == 794
        assert post["status"] == "PASS" and plan["protected"] == post["protected"]
        assert len(post["protected"]) == 20
        assert plan["merge"] == "e33a43c2948153eee37a12ebb188dc369d494c60"
        assert plan["original"] == digest(old("plan.json"))
        assert plan["pair"] == digest(pair.read_bytes())
        assert plan["issued_sha256"] == digest(issuance.read_bytes())
        assert plan["driver_sha256"] == digest(gzip.decompress((HERE / "capacity.py.gz").read_bytes()))
        assert plan["actor_sha256"] == digest((ACTOR_ROOT / "capacity_actor.py").read_bytes())
        assert plan["delegated_sha256"] == digest(
            (HERE.parent / "serve-responses-group-20261215/delegated.py").read_bytes())
        assert plan["source_sha256"] == digest((ROOT / "docs/MODEL.md").read_bytes())
        assert set(jobs) == programs.keys()
        samples = [json.loads(line) for line in raw("nvml-queries.jsonl").splitlines()]
        verify_lease_samples(lease, samples)
        pids = {j["pid"] for group in jobs.values() for j in group.values()}
        assert len(pids) == 4 and pids == {pid for row in samples for pid in row["pids"]}
        assert len(samples) == 454 and samples[-1]["pids"] == []
        assert plan["maximum_starts"] == 4 and plan["maximum_generations"] == 14
        assert plan["maximum_public_requests"] == 52
        for role, package in packages.items():
            prog = programs[role]
            assert prog["engine"] == package["binary"]
            assert plan["programs"][role] == dict(prog, original_ingress=prog["ingress"], ingress=ingress)
            assert prog["ingress"] == package["ingress_sha256"]
            assert set(jobs[role]) == {"primary", "light"}
            for cap, job in jobs[role].items():
                prefix = role + "/" + cap + "/"
                assert job["profile"] == cap and job["role"] == role
                assert job["status"] == "PASS" and job["ports_free"] and job["registered_unchanged"]
                assert job["model_exit"] == 0 and job["starts"] == 1
                assert job["engine"] == prog["engine"] and job["ingress"] == ingress
                assert job["protocol"] == prog["protocol"] == package["protocol"]
                for key, name in (("configuration", "settings.wire"), ("capabilities", "capabilities.wire"),
                                  ("normalized_arguments", "process-arguments.json"), ("customer_sha256", "sdk.json"),
                                  ("wire_sha256", "http.json.gz")):
                    assert digest(raw(prefix + name)) == job[key]
                assert raw(prefix + "capabilities.wire") == old(prefix + "capabilities.wire")
                assert raw(prefix + "process-arguments.json") == old(prefix + "process-arguments.json")
                cfg = stable_settings(raw(prefix + "settings.wire"))
                assert cfg == stable_settings(old(prefix + "settings.wire"))
                assert cfg["runtime"]["mtp_enabled"] == (cap == "primary")
                sdk = item(prefix + "sdk.json")
                wire = json.loads(gzip.decompress(raw(prefix + "http.json.gz")))
                check_http(wire, sdk)
                reject_wrong_caller(wire, sdk)
                assert sdk["transport"] == "https" and sdk["model_requests"] == 2 and sdk["requests"] == 4
                assert sdk["official_python"] == ("2.8.1" if role == "primary" else "2.33.0")
                assert sdk["reader_sha256"] == plan["sdk_actor_sha256"] == digest((ROOT / READER).read_bytes())
                assert sdk["stream_reader_sha256"] == digest((ROOT / READER).with_name("stream_client.py").read_bytes())
                if cap == "primary":
                    payload = raw(prefix + "delegated.json.gz")
                    checked = verify_delegated(json.loads(gzip.decompress(payload)))
                    assert job["delegated"] == dict(checked, wire_sha256=digest(payload))
                    assert job["model_requests"] == 5 and job["http_calls"] == 21
                    assert job["shell_sha256"] == digest(raw(prefix + "business.json"))
                    citations(role, item(prefix + "business.json"), previous)
                else:
                    assert job["delegated"] is None and job["model_requests"] == 2 and job["http_calls"] == 5
                shutdown(job["quota"])
    verify_routes(packages, ingress)
    print("Checked two unchanged engines, four exact profiles, 52 TLS requests, 14 generations and 16 rejection cases.")


if __name__ == "__main__":
    main()
