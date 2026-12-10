"""Restore the independent quota candidate using only a published q4t ancestor."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def git(directory, *args, data=None, check=True):
    return subprocess.run(
        ["git", "-C", str(directory), *args], input=data, capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        check=check, timeout=480)


def check(repo, assets):
    programs = json.loads((assets / "native-tls.json").read_bytes())["programs"]
    candidate = programs["fallback"]["source_commit"]
    parent = json.loads((assets.parent / "serve-chatkit-history-pages-20261211" /
                         "fallback-source.json").read_bytes())
    base = parent["public_prerequisite"]
    bundle = assets / "native-fallback-source.bundle"
    ref = "refs/heads/quota-native-rollback"
    blob = bundle.read_bytes()
    header = blob.split(b"\n\n", 1)[0].decode().splitlines()
    require(len(header) == 3 and header[0] == "# v2 git bundle" and
            header[1].split()[0] == "-" + base and header[2] == candidate + " " + ref,
            "Source archive prerequisite and head")
    raw_inventory = gzip.decompress((assets / "native-fallback-sources.json.gz").read_bytes())
    require(hashlib.sha256(raw_inventory).hexdigest() == programs["fallback"]["source_manifest"],
            "Inventory used by the actual engine")
    expected = json.loads(raw_inventory)
    require(len(expected) == 1124, "Full engine source inventory")
    gateway = "src/service/ingress_transport.cpp"
    primary = programs["primary"]["source_commit"]
    expected[gateway] = hashlib.sha256(git(repo, "show", primary + ":" + gateway).stdout).hexdigest()
    git(repo, "merge-base", "--is-ancestor", base, "HEAD")
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
                  .stdout.decode().strip())
    scratch = repo / "build"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        database = Path(temp)
        git(database, "init", "--bare", "--quiet")
        git(database, "fetch", "--quiet", "--no-tags", "--depth=1", common.as_uri(),
            base + ":refs/heads/public-base")
        require(not (database / "objects/info/alternates").exists() and
                git(database, "rev-list", "--all").stdout.decode().splitlines() == [base] and
                git(database, "cat-file", "-e", candidate + "^{commit}", check=False).returncode != 0,
                "Isolated restore from the published ancestor")
        git(database, "bundle", "verify", bundle)
        git(database, "fetch", "--quiet", "--no-tags", bundle, ref + ":refs/heads/restored")
        require(git(database, "rev-parse", "refs/heads/restored").stdout.decode().strip() == candidate and
                git(database, "rev-parse", candidate + "^").stdout.decode().strip() == parent["restored"],
                "Restored independent source lineage")
        listing = git(database, "ls-tree", "-zr", candidate, "--", *expected).stdout
        ids = {}
        for row in filter(None, listing.split(b"\0")):
            facts, path = row.split(b"\t", 1)
            _, kind, object_id = facts.split()
            require(kind == b"blob", "Expected git blob")
            ids[path.decode()] = object_id
        require(ids.keys() == expected.keys(), "Restored paths")
        ordered = sorted(ids)
        batches = io.BytesIO(git(database, "cat-file", "--batch",
                                 data=b"".join(ids[name] + b"\n" for name in ordered)).stdout)
        for name in ordered:
            oid, kind, size = batches.readline().split()
            data = batches.read(int(size))
            require(oid == ids[name] and kind == b"blob" and batches.read(1) == b"\n" and
                    hashlib.sha256(data).hexdigest() == expected[name], name)
        require(not batches.read(), "End of source stream")
    return {"public_prerequisite": base, "restored": candidate, "engine_input_count": 1124,
            "additional_ingress_input": gateway, "ingress_input_sha256": expected[gateway],
            "bundle_bytes": len(blob), "bundle_sha256": hashlib.sha256(blob).hexdigest(),
            "isolated_database": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    options = parser.parse_args()
    print(json.dumps(check(options.repository.resolve(), Path(__file__).resolve().parent), indent=2))
