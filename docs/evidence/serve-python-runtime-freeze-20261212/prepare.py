"""Freeze the native Python changes on each registered source lineage before packaging."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_preflight

FROZEN = "602e11252888f69051127ad7383bc4de849f47f7"
PRIOR = HERE.parent / "serve-container-count-release-20261212"
NATIVE = ("CMakeLists.txt", "cmake", "include", "src", "third_party")
READER = "tools/serve_responses/stream_client.d.mts"


def read(path):
    return json.loads(path.read_bytes())


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(cwd, *args, data=None, env=None):
    return subprocess.check_output(["git", "-C", cwd, *args], input=data, env=env)


def entries(db, rev, paths):
    rows = git(db, "ls-tree", "-rz", rev, "--", *paths).split(b"\0")
    return {name.decode(): header for row in rows if row for header, name in [row.split(b"\t", 1)]}


def prepare(role, previous, paired, out, registration):
    material = read(PRIOR / (role + "-material.json"))
    parent, base = material["source"], material["frozen"]
    old = previous / role
    origin = paired / role
    folder = out / role
    folder.mkdir()
    db = folder / "source.git"
    git(ROOT, "init", "-q", "--bare", db)
    common = Path(git(ROOT, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
    (db / "objects/info/alternates").write_text(f"{common}/objects\n{old}/source.git/objects\n")
    assert git(db, "rev-parse", "--verify", parent + "^{commit}").decode().strip() == parent
    bundle = old / "source.bundle"
    published = git(ROOT, "show", f"{FROZEN}:docs/evidence/{PRIOR.name}/{role}-source.bundle")
    assert sha(bundle) == hashlib.sha256(published).hexdigest()
    assert git(db, "bundle", "list-heads", bundle).split()[0].decode() == parent
    git(db, "bundle", "verify", bundle)

    changed = sorted(git(ROOT, "diff", "--name-only", base, FROZEN, "--", *NATIVE).decode().splitlines())
    source = entries(ROOT, FROZEN, changed)
    assert len(changed) == len(source) == 17 and entries(db, parent, changed) == entries(ROOT, base, changed)
    git(db, "read-tree", parent)
    index = b"".join(source[name] + b"\t" + name.encode() + b"\0" for name in changed)
    git(db, "update-index", "-z", "--index-info", data=index)
    tree = git(db, "write-tree").decode().strip()
    date = git(ROOT, "show", "-s", "--format=%aI", FROZEN).decode().strip()
    env = dict(os.environ)
    for identity in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{identity}_NAME": "q4t source freeze", f"GIT_{identity}_EMAIL": "q4t@localhost",
                    f"GIT_{identity}_DATE": date})
    commit = git(db, "commit-tree", tree, "-p", parent, data=f"Freeze {role} Python runtime {FROZEN}\n".encode(),
                 env=env).decode().strip()
    assert sorted(git(db, "diff", "--name-only", parent, commit).decode().splitlines()) == changed
    ref = "refs/heads/python-runtime-" + role
    git(db, "update-ref", ref, commit)
    target = folder / "source.bundle"
    git(db, "bundle", "create", target, ref, "^" + parent)
    assert git(db, "bundle", "list-heads", target).decode().split() == [commit, ref]

    restored = folder / "restored.git"
    git(ROOT, "init", "-q", "--bare", restored)
    (restored / "objects/info/alternates").write_text(f"{old}/source.git/objects\n")
    probe = subprocess.run(["git", "-C", restored, "cat-file", "-e", commit],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert probe.returncode != 0
    git(restored, "bundle", "verify", target)
    git(restored, "fetch", "-q", target, ref + ":" + ref)
    assert git(restored, "rev-parse", ref, ref + "^").decode().splitlines() == [commit, parent]
    src = folder / "native"
    src.mkdir()
    with subprocess.Popen(["git", "-C", restored, "archive", commit, *NATIVE], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
            archive.extractall(src, filter="data")
        assert proc.wait() == 0
    manifest = origin / "inputs/tested-source.json"
    assert release_preflight.protocol_identity(old / "source", manifest) == material["protocol"]
    before = read(manifest)
    after = {name: sha(src / name) for name in before}
    assert sorted(name for name in before if before[name] != after[name]) == changed
    frozen_manifest = folder / "native-inputs.json"
    dump(frozen_manifest, after)
    info = release_preflight.compare(registration, role, origin / "bundle", src, frozen_manifest, ROOT / "docs")
    assert (info["registered_engine"], info["registered_protocol"]) == (material["engine"], material["protocol"])
    assert info["program_identity"] == "changed" and info["candidate_engine"] is None
    core = origin / "bundle/engine"
    reader_before = read(core / "manifest.json")["response_terminal_sdk_readers"][READER]
    assert sha(core / "clients" / READER) == reader_before
    reader_after = hashlib.sha256(git(ROOT, "show", FROZEN + ":" + READER)).hexdigest()
    assert reader_after == read(HERE.parent / "serve-program-python-sdk-20261212/node-types/node.json")["declaration_sha256"]
    return dict(source=commit, tree=tree, parent=parent, bundle_sha256=sha(target), comparison=info,
                reader={"path": READER, "issued": reader_before, "frozen": reader_after},
                changes={name: [before[name], after[name]] for name in changed}), before, after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issued-build", type=Path, required=True)
    parser.add_argument("--paired", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    registration = read(PRIOR / "issued.json")
    result = {"revision": registration["publication"]["publication_revision"], "frozen": FROZEN, "roles": {}}
    maps = {}
    for role in ("primary", "fallback"):
        row, before, after = prepare(role, args.issued_build.resolve(), args.paired.resolve(), out, registration)
        result["roles"][role] = row
        maps[role] = (before, after)
    primary, fallback = maps["primary"], maps["fallback"]
    assert primary[0].keys() == primary[1].keys() == fallback[0].keys() == fallback[1].keys()
    differences = sorted(name for name in primary[0] if primary[0][name] != fallback[0][name])
    assert differences == sorted(name for name in primary[1] if primary[1][name] != fallback[1][name])
    result["retained"] = {name: [primary[0][name], fallback[0][name]] for name in differences}
    result["protocol_inputs_per_role"] = len(primary[0])
    (out / "baseline-inputs.json.gz").write_bytes(gzip.compress(
        json.dumps(primary[0], separators=(",", ":"), sort_keys=True).encode(), mtime=0))
    dump(out / "scope.json", result)
    print(f"Frozen {len(primary[0])} protocol inputs per role. Source bundles and manifests are in {out}")


if __name__ == "__main__":
    main()
