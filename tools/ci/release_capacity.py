"""Read-only capacity evidence comparison for two sealed service packages.

This only establishes identity of the capacity inputs. A service or client
change still needs its own review and business evidence before publication.
"""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_conditions
from tools.serve_recovery import bundle, profile_contract, profile_evidence
from tools.serve_service import package

ROLES = release_conditions.ROLES
# Changes to the control plane can be exercised separately from inference.
# Unknown service files, admission of model requests and runtime policy stay
# in scope for capacity review. The engine's own files must remain identical.
HOST_FILES = frozenset("source/tools/serve_recovery/" + module + ".py" for module in (
    "deployment", "host_entry", "host_install", "host_systemd", "outer_daemon",
    "outer_runtime", "version_archive"))
CLIENT_GROUPS = ("response_sdk_readers", "response_terminal_sdk_readers",
                 "chat_sdk_readers", "eval_sdk_readers")


def pinned_json(path, digest):
    package.regular(path)
    with path.open("rb") as stream:
        raw = stream.read(2 * 1024**2 + 1)
    if len(raw) > 2 * 1024**2 or sha256(raw).hexdigest() != release_conditions.digest(digest):
        raise ValueError(f"Input differs from its expected digest: {path}")
    return package.decode_metadata(raw.decode())


def same(left, right, label):
    if not package.same_json(left, right):
        raise ValueError(f"Capacity review required for {label}")


def fixed(mapping, omitted):
    return {key: value for key, value in mapping.items() if key not in omitted}


def changes(before, after, label):
    if before.keys() != after.keys():
        raise ValueError(f"Changed inventory for {label}")
    return {k for k, v in before.items() if not package.same_json(v, after[k])}


@dataclass(frozen=True)
class Sealed:
    manifest: dict
    engine: dict
    clients: dict
    native: dict
    acceptance: dict
    release: dict


def load(row):
    root = Path(row["package"])
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("Expected the physical sealed package path")
    service = bundle.verify(root, release_conditions.digest(row["manifest_sha256"]))
    engine_dir = root / "engine"
    engine = pinned_json(engine_dir / "manifest.json", service["engine_manifest_sha256"])
    clients = package.verify_response_readers(engine_dir, service["engine_manifest_sha256"])
    native = bundle.verified_native_sources(root, service)
    decision = pinned_json(engine_dir / "acceptance.json", engine["files"]["acceptance.json"])
    release = pinned_json(engine_dir / "q4t.release.json", engine["files"]["q4t.release.json"])
    return Sealed(service, engine, clients, native, decision, release)


def release_inputs(release):
    # Only storage paths may move. Retain schema digests, runtime defaults,
    # configuration, native source revision and the complete observed limits.
    result = fixed(release, ("version", "source_note", "scope", "previous_binary",
                             "previous_release", "inherited_release", "build_cache",
                             "tested_source_manifest", "client_distribution_source_commit",
                             "acceptance_decision", "acceptance_decision_sha256"))
    declarations = release["release_declarations"]
    result["release_declarations"] = fixed(declarations, ("directory",))
    schemas = package.declaration_schemas(declarations["profile"])
    result["chat_protocol"] = fixed(release["chat_protocol"],
                                    {name + "_schema" for name in schemas})
    return result


def inspect(row, payload):
    outer, core = payload.manifest, payload.engine
    files = outer["files"]
    same(row["engine_manifest_sha256"], outer["engine_manifest_sha256"], "engine manifest")
    same(row["binary"], core["files"]["q4t"], "engine binary")
    same(row["protocol"], core["protocol_sha256"], "protocol")
    same(row["ingress_sha256"], files["bin/q4t-ingress"], "ingress")
    same(row["native_build_sha256"], files["native-build.json"], "native build")
    same(row["client_files"], payload.clients, "clients")
    same(payload.release["acceptance_decision_sha256"], core["files"]["acceptance.json"],
         "acceptance decision")
    same(payload.acceptance["client_files"], payload.clients, "accepted clients")
    same(row["native_source"], payload.release["source_commit"], "native source")
    same(row["capacity_qualification"], payload.acceptance["capacity_qualification"], "qualification")
    profiles = {}
    for name in profile_contract.NAMES:
        pin = release_conditions.digest(files[f"profile-{name}.json"])
        same(outer["recovery_profiles"]["qualifications"][name]["evidence_sha256"], pin, name)
        profiles[name] = pin
    same(row["profile_sha256"], profiles, "profile records")
    return profiles


def compare_role(before, after, issued_sha256):
    old, new = load(before), load(after)
    profiles = inspect(before, old)
    same(profiles, inspect(after, new), "profile evidence")
    same(release_inputs(old.release), release_inputs(new.release), "release inputs")
    same(new.release["inherited_release"]["sha256"], old.engine["files"]["q4t.release.json"],
         "predecessor engine release")
    same(before["capacity_qualification"], after["capacity_qualification"], "capacity qualification")
    same(new.acceptance["inherited_capacity"],
         dict(issued=issued_sha256, package=before["manifest_sha256"],
              decision=old.engine["files"]["acceptance.json"], profiles=profiles),
         "predecessor decision and publication")
    same(new.acceptance["business"], old.acceptance["business"], "capacity business evidence")
    same(new.acceptance["default_business"], old.acceptance["default_business"], "default business evidence")
    for key in ("binary", "protocol", "native_source", "ingress_sha256"):
        same(before[key], after[key], key)
    for a, b, omit, label in (
            (old.manifest, new.manifest, ("files", "engine_manifest_sha256"), "service settings"),
            (old.engine, new.engine, ("files", *CLIENT_GROUPS), "engine settings"),
            (old.acceptance, new.acceptance, ("accepted_scope", "inherited_capacity", "client_files",
                                              "client_source", "service_sources"), "decision")):
        same(fixed(a, omit), fixed(b, omit), label)
    engine_files = changes(old.engine["files"], new.engine["files"], "engine")
    if engine_files - {"q4t.release.json", "acceptance.json"}:
        raise ValueError("Changed engine files require capacity review")
    clients = changes(old.clients, new.clients, "clients")
    for group in CLIENT_GROUPS:
        same(sorted(old.engine.get(group, {})), sorted(new.engine.get(group, {})), group)
    files = changes(old.manifest["files"], new.manifest["files"], "service")
    if files - HOST_FILES - {"native-build.json", "bin/q4t-guardian"}:
        raise ValueError("Changed service files require capacity review")
    native = changes(old.native, new.native, "native build")
    if native - {"src/service/guardian_main.cpp"}:
        raise ValueError("Changed shared native inputs require capacity review")
    if bool(native) != ("bin/q4t-guardian" in files):
        raise ValueError("Unmatched Guardian executable and source changes")
    return dict(previous=before["manifest_sha256"], candidate=after["manifest_sha256"],
                engine=after["binary"], protocol=after["protocol"], profiles=profiles,
                qualification=after["capacity_qualification"], changed_clients=sorted(clients),
                changed_service=sorted(files), changed_native=sorted(native))


def compare(previous, previous_sha256, candidate, candidate_sha256):
    issued = pinned_json(previous, previous_sha256)
    parent = release_conditions.publication(issued)
    old = pinned_json(previous.parent / "registration/packages.json",
                      issued["qualification"]["packages_sha256"])
    new = pinned_json(candidate, candidate_sha256)
    if old.keys() != set(ROLES) or any(
            old[k]["role"] != k or old[k]["manifest_sha256"] != parent[k] for k in ROLES):
        raise ValueError("Incorrect predecessor role or manifest")
    release_conditions.identities(new, parent)
    if (old["primary"]["binary"] != issued["publication"]["engine"] or
            old["primary"]["binary"] == old["fallback"]["binary"]):
        raise ValueError("Expected the registered engine and an independent fallback")
    with profile_evidence.qualification_scope():
        roles = {k: compare_role(old[k], new[k], previous_sha256) for k in ROLES}
    return dict(previous_revision=issued["publication"]["publication_revision"],
                previous_sha256=previous_sha256, candidate_sha256=candidate_sha256,
                capacity_inputs_matched=True, roles=roles, service_acceptance_required=True,
                model_starts=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "candidate"):
        parser.add_argument("--" + name, type=Path, required=True,
                            help="Issued receipt" if name == "previous" else "Sealed packages.json")
        parser.add_argument("--" + name + "-sha256", required=True)
    args = parser.parse_args()
    try:
        result = compare(**vars(args))
    except (RuntimeError, ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
