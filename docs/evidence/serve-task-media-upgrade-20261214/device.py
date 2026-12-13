"""One isolated TLS lease for two interrupted tasks and their common destination."""
import argparse
from contextlib import ExitStack
import gzip
import importlib.util
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DISCOVERY = HERE.parent / "serve-model-discovery-20261214"
WEBM = HERE.parent / "serve-webm-timeline-20261214"
spec = importlib.util.spec_from_file_location("queries", DISCOVERY / "device.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
from tools.project_tasks import engine, migration, migration_fixtures, runner, store, transport


def finish(root, profile, directory, before, source_release):
    cfg, binding = transport.profile(profile)
    plan = directory / "plan.json"
    proposal = migration.prepare(root, binding, base.KEY, plan, "Reviewed video protocol for project records",
                                 protocol=True)
    assert proposal["source_release"] == source_release
    assert proposal["protocol_changed"] and not proposal["ca_changed"] and not proposal["key_changed"]
    reviewed = base.read(plan)["protocol_review"]
    commit = migration.apply(root, binding, base.KEY, plan, proposal["plan_sha256"], protocol=True)
    assert commit["migration_applied"] and commit["no_execution"]
    again = migration.apply(root, binding, base.KEY, plan, proposal["plan_sha256"], protocol=True)
    assert again["already_applied"] and not again["migration_applied"]
    assert again["revision"] == commit["revision"]
    client = transport.Client(cfg)
    final = runner.resume(root, binding, base.KEY, client)
    base.save(directory / "final.json", final)
    assert final["state"] == "COMPLETED" and final["outcome"] == "ANSWERED"
    assert final["saved_tool_results"] == final["tool_attempts"] == final["migrations"] == 1
    assert final["requests"] == final["preflight_checks"] == final["runs"] == 2
    assert final["read_repetitions"] == 0
    assert "Qwen4ExpForConditionalGeneration" in final["answer"] and "[docs/MODEL.md:L1-L24]" in final["answer"]
    assert runner.inspect(root, binding, base.KEY) == final
    assert runner.submit(root, binding, base.KEY, base.QUESTION, client, **base.OPTIONS) == dict(final, created=False)
    assert base.digest(directory / "read-observations.jsonl") == before["reads"]
    with store.open_task(root, final["task_id"]) as ledger:
        events = ledger.events()
        saved, = (i for i, event in enumerate(events) if event["kind"] == "tool_result")
        assert events[saved]["digest"] == before["prefix"]
        assert not any(event["kind"].startswith("tool_") for event in events[saved + 1:])
        state = engine.replay(ledger)
        assert state["served_model"] == base.MODEL and state["execution_spec"]["binding"] == binding
        requests = [event["payload"] for event in events if event["kind"] == "request"]
        assert len(requests) == 2
        rows = [dict(request=body, plan=engine.check_wire(ledger, n).read_text(),
                     stream=ledger.wire(n).read_bytes().decode()) for n, body in enumerate(requests, 1)]
    return dict(before=before, final=final, review=reviewed, exchanges=rows, runtime=source_release,
                plan=proposal["plan_sha256"], repeated_apply_unchanged=True)


def check_writer_profile(runtime, path):
    code = ("import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
            "from tools.project_tasks import transport,store;"
            "assert store.ROOT==Path(sys.argv[1]);"
            "print(store.digest(transport.profile(sys.argv[2])[1]))")
    observed = subprocess.check_output([sys.executable, "-IB", "-c", code, runtime, path],
                                       timeout=10, text=True).strip()
    assert observed == store.digest(transport.profile(path)[1])


def run(args):
    fd = int(os.environ["Q4T_MANAGED_LEASE_FD"])
    base.verify_lease(fd, base.common_lock())
    build = args.build.resolve()
    bundle = (build / "service").resolve(strict=True)
    published = base.read(base.ISSUED / "issued.json")["publication"]
    package = base.read(base.ISSUED / "registration/packages.json")["primary"]
    webm, discovery = base.read(WEBM / "native.json"), base.read(DISCOVERY / "native-build.json")
    base.verify_registration(build, published)
    assert published["primary"] == base.digest(bundle / "manifest.json")
    assert published["engine"] == webm["registered_engine"] == base.digest(bundle / "engine/q4t")
    assert base.digest(bundle / "bin/q4t-ingress") == package["ingress_sha256"]
    assert base.digest(args.discovery) == discovery["candidate"]
    candidate = ROOT / webm["candidate_path"]
    assert base.digest(candidate) == webm["candidate_engine"]
    previous = base.read(bundle / "engine/q4t.release.json")["chat_protocol"]
    assert previous["protocol_sha256"] == package["protocol"] == webm["registered_protocol"]
    original = base.protected(build)
    assert len(original) == published["protected_files"]
    out = args.output.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources = base.read(ROOT / migration.REGISTRY)["releases"]
    old = {"rev780": (bundle / "engine/q4t", package["protocol"], "rev780-source-"),
           "discovery": (args.discovery.resolve(), discovery["protocol"], "pr533-main-")}
    tasks = {}
    for name, (_, _, prefix) in old.items():
        idx, = (i for i, r in enumerate(sources) if r["release"].startswith(prefix))
        runtime = out / ("runtime-" + name)
        migration_fixtures.extract_runtime(idx, runtime)
        work = runtime / ".q4t-work"
        work.mkdir(mode=0o700)
        tasks[name] = runtime, work / "query", out / ("query-" + name), sources[idx]["release"]
    ports = base.ports()
    result = dict(status="INCOMPLETE", servers={}, publication=published["publication_revision"],
                  ingress=package["ingress_sha256"], before=original)
    evidence = {}
    try:
        with tempfile.TemporaryDirectory(dir=out) as tmp, ExitStack() as profiles:
            customer = {name: Path(profiles.enter_context(tempfile.TemporaryDirectory(
                dir=runtime / ".q4t-work"))) for name, (runtime, *_) in tasks.items()}
            private = Path(tmp)
            pem = private / "tls"
            base.certificates(pem)
            tls = dict(certificate=str(pem / "server.pem"), key=str(pem / "server.key"), ca="",
                       require_client_certificate=False)
            keys = {name: secrets.token_hex(32) for name in old}
            policy = private / "clients.json"
            clients = [dict(id=name, max_inflight=2, max_control_inflight=2, max_prompt_tokens=8192,
                            max_output_tokens=512, max_body_bytes=1 << 20, requests_per_minute=30,
                            tokens_per_minute=64000) for name in keys]
            token = secrets.token_hex(32)
            base.save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients))
            settings = (fd, tls, keys, token, policy, ports)

            def profile(owner, protocol):
                path = customer[owner] / (protocol + ".json")
                base.save(path, dict(client_id=owner, api_key=keys[owner], connect_host="127.0.0.1",
                    base_url=f"https://127.0.0.1:{ports[2]}/v1", ca_file=str(pem / "ca.pem"),
                    model=base.MODEL, template_sha256=previous["template"]["reference_sha256"],
                    protocol_sha256=protocol))
                transport.profile(path)
                return path

            def server(label, binary, protocol):
                assert label not in result["servers"] and len(result["servers"]) < 3
                receipt = result["servers"][label] = {"servers": []}
                return base.server(bundle, binary, out / label, settings, protocol, [], receipt)

            inputs = {name: profile(name, protocol) for name, (_, protocol, _) in old.items()}
            destinations = {name: profile(name, webm["candidate_protocol"]) for name in old}
            for name, path in inputs.items():
                check_writer_profile(tasks[name][0], path)
            result["writer_profiles"] = sorted(inputs)
            starts = {}
            for name, (binary, protocol, _) in old.items():
                runtime, root, directory, release = tasks[name]
                first = inputs[name]
                with server(name, binary, protocol):
                    starts[name] = base.start_query(runtime, directory, first, root)
            with server("candidate", candidate, webm["candidate_protocol"]):
                for name, (_, root, directory, release) in tasks.items():
                    target = destinations[name]
                    evidence[name] = finish(root, target, directory, starts[name], release)
            result["status"] = "PASS"
    finally:
        base.verify_registration(build, published)
        result["protected_unchanged"] = base.protected(build) == original
        with ExitStack() as stack:
            for port in ports:
                sock = stack.enter_context(socket.socket())
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
            result["ports_free"] = True
        (out / "wire.json.gz").write_bytes(gzip.compress(store.encode(evidence), mtime=0))
        base.save(out / "result.json", result)
    assert result["protected_unchanged"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("build", "discovery", "output"):
        ap.add_argument("--" + key, type=Path, required=True)
    os.umask(0o077)
    run(ap.parse_args())
