"""Interrupt one real Chat project writer per directed pair in a single strict TLS lease."""
import argparse
import json
import subprocess
from contextlib import ExitStack
import gzip
import importlib.util
import os
from pathlib import Path
import secrets
import socket
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = "serve-tool-delivery-20261223"
RELEASE = HERE.parent / "native-release-pair-20261228"
ISSUED = HERE.parent / "serve-tool-registration-20261224"
HISTORY = HERE.parent / "serve-task-media-upgrade-20261214"
spec = importlib.util.spec_from_file_location("upgrade", HISTORY / "device.py")
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)
base = upgrade.base
from tools.project_tasks import engine, migration, migration_fixtures, protocol, store, transport


def verify_pair(build):
    baseline = base.read(HERE / "baseline.json")
    published = base.read(ISSUED / "issued.json")["publication"]
    base.verify_registration(build, published, stopped_handoff=True)
    assert published["publication_revision"] == 796 and published["desired"] == "STOPPED"
    assert len(baseline["cases"]) == 6
    work = build.parent / ".q4t-work"
    verify = base.read(RELEASE / "host.json")["verification"]
    tool = work / HERE.name / "q4t-control-pack"
    assert base.digest(tool) == verify["tool"]
    command = [tool, "verify-pair"]
    for role in ("primary", "fallback"):
        command.extend([verify["report"][role]["images_sha256"], work / RELEASE.name / role / "images"])
    assert json.loads(subprocess.check_output(command, env={"PATH": "/nonexistent"})) == verify["report"]
    programs = {}
    for key, row in baseline["packages"].items():
        role = row["role"]
        if key.startswith("old-"):
            bundle = work / PREVIOUS / "paired" / role / "bundle"
            assert published[role] == base.digest(bundle / "manifest.json") == row["manifest"]
            manifest = base.read(bundle / "manifest.json")
            assert manifest["engine_manifest_sha256"] == base.digest(bundle / "engine/manifest.json")
        else:
            bundle = work / RELEASE.name / role / "images"
            assert verify["report"][role]["images_sha256"] == base.digest(bundle / "images.json") == row["images_sha256"]
        assert base.digest(bundle / "engine/q4t") == row["engine"]
        assert base.digest(bundle / "bin/q4t-ingress") == row["ingress"]
        programs[key] = bundle
    return programs, published


def launch_inputs(location, bundle, previous):
    """The candidate only supplies executables. Use the registered model directory."""
    (location / "engine").mkdir(parents=True, mode=0o700)
    (location / "bin").symlink_to(bundle / "bin", target_is_directory=True)
    model = base.read(previous / "engine/manifest.json")["model_dir"]
    base.save(location / "engine/manifest.json", {"model_dir": model})
    return location


def run(args):
    fd = int(os.environ["Q4T_MANAGED_LEASE_FD"])
    base.verify_lease(fd, base.common_lock())
    build = args.build.resolve()
    programs, published = verify_pair(build)
    baseline = base.read(HERE / "baseline.json")
    cases, packages = baseline["cases"], baseline["packages"]
    previous = base.read(programs["old-main"] / "engine/q4t.release.json")["chat_protocol"]
    original = base.protected(build)
    assert len(original) == published["protected_files"]
    out = args.output.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources = base.read(ROOT / migration.REGISTRY)["releases"]
    tasks = {}
    for name, (left, right) in cases.items():
        if left.startswith("old-"):
            idx, = (i for i, r in enumerate(sources) if r["release"].startswith("pr1655-main-"))
            runtime = out / ("runtime-" + name)
            migration_fixtures.extract_runtime(idx, runtime)
            work = runtime / ".q4t-work"
            work.mkdir(mode=0o700)
            release = sources[idx]["release"]
        else:
            runtime, work, release = ROOT, out / ("current-" + name), "current"
            work.mkdir(mode=0o700)
        tasks[name] = runtime, work / "query", out / ("query-" + name), release
    ports = base.ports()
    result = dict(status="INCOMPLETE", servers={}, publication=published["publication_revision"],
                  ingress={k: v["ingress"] for k, v in packages.items()}, before=original, starts_limit=5, chat_limit=12)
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
            keys = {name: secrets.token_hex(32) for name in cases}
            policy = private / "clients.json"
            clients = [dict(id=name, max_inflight=2, max_control_inflight=2, max_prompt_tokens=8192,
                            max_output_tokens=512, max_body_bytes=1 << 20, requests_per_minute=30,
                            tokens_per_minute=64000) for name in keys]
            token = secrets.token_hex(32)
            base.save(policy, dict(version=3, revision=0, fair_queue=True, gateway_token=token, clients=clients))
            settings = (fd, tls, keys, token, policy, ports)

            def profile(owner, program):
                code = packages[program]["protocol"]
                path = customer[owner] / (code + ".json")
                base.save(path, dict(client_id=owner, api_key=keys[owner], connect_host="127.0.0.1",
                    base_url=f"https://127.0.0.1:{ports[2]}/v1", ca_file=str(pem / "ca.pem"),
                    model=base.MODEL, template_sha256=previous["template"]["reference_sha256"],
                    protocol_sha256=code))
                transport.profile(path)
                return path

            pairs = {}
            for name, (left, right) in cases.items():
                paths = profile(name, left), profile(name, right)
                upgrade.check_writer_profile(tasks[name][0], paths[0])
                protocol.reviewed(*(transport.profile(path)[1] for path in paths))
                pairs[name] = paths
            result["writer_profiles"] = sorted(pairs)
            starts = {}
            # Two historical writers, followed by fallback, primary and fallback.
            for i, label in enumerate(("old-main", "old-reserve", "reserve", "main", "reserve")):
                folder = "step-" + str(i)
                bundle = programs[label]
                assert base.digest(bundle / "bin/q4t-ingress") == packages[label]["ingress"]
                receipt = result["servers"][folder] = dict(role=label, ingress=packages[label]["ingress"], servers=[])
                assert len(result["servers"]) <= result["starts_limit"]
                before = set(starts)
                inputs = bundle
                if not label.startswith("old-"):
                    inputs = launch_inputs(private / folder, bundle, programs["old-" + label])
                with base.server(inputs, bundle / "engine/q4t", out / folder, settings,
                                 packages[label]["protocol"], [], receipt):
                    for name, (left, right) in cases.items():
                        runtime, root, directory, release = tasks[name]
                        if left == label and name not in starts:
                            starts[name] = base.start_query(runtime, directory, pairs[name][0], root)
                        if right == label and name in before and name not in evidence:
                            evidence[name] = upgrade.finish(root, pairs[name][1], directory, starts[name], release)
                print(folder, label, len(starts), "interrupted,", len(evidence), "resumed", flush=True)
            assert set(starts) == set(evidence) == set(cases)
            assert sum(v["final"]["requests"] for v in evidence.values()) == result["chat_limit"]
            result["status"] = "PASS"
    finally:
        assert verify_pair(build) == (programs, published)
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
    for key in ("build", "output"):
        ap.add_argument("--" + key, type=Path, required=True)
    os.umask(0o077)
    run(ap.parse_args())
