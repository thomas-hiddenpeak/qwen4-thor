"""Verify the two source bundles and the original SDK business traces offline."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile


EVIDENCE = Path(__file__).resolve().parent
REPO = EVIDENCE.parents[2]
BASE = "baf21244e6c73cdf06b10398eb52c6652d37702e"
ROLES = ("primary", "fallback")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *map(str, args)],
                                   stderr=subprocess.PIPE).decode().strip()


def verify_source(directory, role, record, feature):
    bundle = directory / f"{role}-source.bundle"
    require(sha(bundle) == record["portable_source_sha256"], f"{role} bundle digest")
    ref = f"refs/heads/responses-ws-{role}"
    source, parent = record["native_source"], record["parent"]
    prerequisite = record["public_prerequisite"]
    changes = git(REPO, "diff", "--name-only", BASE, feature, "--",
                  "CMakeLists.txt", "cmake", "include", "src", "tests").splitlines()
    with tempfile.TemporaryDirectory() as temp:
        db = Path(temp)
        git(db, "init", "--bare", "--quiet")
        common = git(REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")
        (db / "objects/info/alternates").write_text(str(Path(common) / "objects") + "\n")
        git(db, "update-ref", "refs/heads/public", prerequisite)
        with bundle.open("rb") as stream:
            header = []
            for line in stream:
                if line == b"\n":
                    break
                header.append(line)
        needs = [line[1:].split()[0].decode() for line in header if line.startswith(b"-")]
        require(needs == [prerequisite], f"{role} public prerequisite")
        require(git(db, "bundle", "list-heads", bundle).split() == [source, ref],
                f"{role} source ref")
        git(db, "bundle", "verify", bundle)
        git(db, "fetch", "--quiet", "--no-tags", bundle, f"{ref}:refs/heads/restored")
        git(db, "merge-base", "--is-ancestor", prerequisite, parent)
        require(git(db, "rev-parse", "restored^") == parent, f"{role} source parent")
        require(git(db, "diff", "--name-only", parent, "restored").splitlines() == changes
                and len(changes) == record["changed_native_and_test_paths"],
                f"{role} changed path set")
        for name in changes:
            require(git(db, "rev-parse", f"restored:{name}") ==
                    git(REPO, "rev-parse", f"{feature}:{name}"), f"{role} {name}")


def events_of(events, kind):
    return [event for event in events if event["type"] == kind]


def answer(response):
    return "".join(part["text"] for item in response["output"] if item["type"] == "message"
                   for part in item["content"] if part["type"] == "output_text")


def verify_python(events, revision, native):
    tool = [event for event in events if event.get("stream_id") == "release-tool"]
    accepted, = events_of(tool, "response.steer.accepted")
    pending, = events_of(tool, "response.steer.pending")
    parent, successor = events_of(tool, "response.completed")
    created, continued = events_of(tool, "response.created")
    call, = parent["response"]["output"]
    parent_id = parent["response"]["id"]
    require(tool.index(accepted) < tool.index(parent) < tool.index(pending) <
            tool.index(continued) < tool.index(successor), "tool continuation order")
    require(created["response"]["id"] == parent_id == accepted["steer"]["previous_response_id"]
            and pending["steer"] == accepted["steer"], "tool owner")
    require(call["type"] == "function_call" and call["name"] == "read_release_record"
            and pending["reason"] == "waiting_for_required_input" and pending["required_input"] ==
            [{"call_id": call["call_id"], "name": call["name"], "type": "function_call_output"}],
            "required tool result")
    require(continued["response"]["previous_response_id"] == parent_id ==
            successor["response"]["previous_response_id"] and continued["response"]["id"] ==
            successor["response"]["id"] != parent_id and answer(successor["response"]) == str(revision),
            "current project registration answer")
    if native:
        followup = [event for event in events if event.get("stream_id") == "followup"]
        steer, = events_of(followup, "response.steer.accepted")
        first, second = events_of(followup, "response.completed")
        require(steer["steer"]["previous_response_id"] == first["response"]["id"] ==
                second["response"]["previous_response_id"] and answer(second["response"]) == "42",
                "automatic successor")
        failed, = events_of(events, "response.steer.failed")
        require(failed["error"]["code"] == "response_not_found" and failed["steer"] ==
                {"previous_response_id": parent_id, "input": "Keep this uncommitted user instruction."},
                "lost target and original input")


def verify_packages(root, native, managed):
    for role in ROLES:
        pkg = root / role / "bundle"
        record, service = native["roles"][role], managed["sealed_packages"][role]
        require(sha(pkg / "manifest.json") == service["package"], f"{role} package")
        manifest = read(pkg / "manifest.json")
        for name, key in (("engine/q4t", "engine"), ("bin/q4t-ingress", "ingress")):
            require(sha(pkg / name) == record[key] == service[key], f"{role} {name}")
        release = read(pkg / "engine/q4t.release.json")
        require(release["native_source_commit"] == record["native_source"] and
                release["tested_source_manifest_sha256"] == record["source_manifest"],
                f"{role} native release")
        for name, digest in manifest["files"].items():
            if name.startswith("source/"):
                require(sha(pkg / name) == digest, f"{role} {name}")
        for name, digest in service["updated_manager_sources"].items():
            require(manifest["files"]["source/" + name] == digest, f"{role} {name}")


def verify(directory, packages=None):
    native, managed = (read(directory / f"{name}-pair.json") for name in ("native", "managed"))
    revision = native["actual_registration_read"]
    require(revision == managed["revision"] and native["status"] == managed["status"] == "PASS",
            "business receipts")
    for key in ("parent", "native_source", "engine"):
        require(native["roles"]["primary"][key] != native["roles"]["fallback"][key], key)
    require(native["roles"]["primary"]["ingress"] == native["roles"]["fallback"]["ingress"],
            "common ingress")
    expected = {f"{site}/{role}/{sdk}.json" for site in ("managed", "native")
                for role in ROLES for sdk in ("python", "node")}
    with tarfile.open(directory / "sdk-events.tar.gz", "r:gz") as traces:
        require(sorted(traces.getnames()) == sorted(expected), "SDK trace inventory")
        for role in ROLES:
            record = native["roles"][role]
            verify_source(directory, role, record, native["reviewed_runtime"])
            for site in ("managed", "native"):
                receipt = (managed["sealed_packages"][role] if site == "managed" else
                           record["capacities"]["primary"]["customer"])
                for sdk in ("python", "node"):
                    body = traces.extractfile(f"{site}/{role}/{sdk}.json").read()
                    key = f"{sdk}_wire_sha256" if site == "managed" else f"{sdk}_wire"
                    require(hashlib.sha256(body).hexdigest() == receipt[key], f"{site} {role} {sdk}")
                    events = json.loads(body)
                    if sdk == "python":
                        verify_python(events, revision, site == "native")
                    else:
                        completed, = events_of(events, "response.completed")
                        require(completed["response"]["usage"]["output_tokens"] == 0
                                and completed["response"]["output"] == [], "Node prewarm")
    if packages:
        verify_packages(packages, native, managed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, help="local root containing primary/ and fallback/")
    args = parser.parse_args()
    verify(EVIDENCE, args.packages)
    print("Verified both source bundles and eight original SDK traces.")
