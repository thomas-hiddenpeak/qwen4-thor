"""Verify the independent MCP fallback source from its public q4t ancestor."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile


def require(test, reason):
    if not test:
        raise ValueError(reason)


def git(directory, *args, data=None, check=True):
    return subprocess.run(
        ["git", "-C", str(directory), *args], input=data, capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        check=check, timeout=480)


def verify(repo, assets):
    info = json.loads((assets / "worker-fallback.json").read_bytes())
    base, source = info["public_prerequisite"], info["source"]
    ref = "refs/heads/mcp-worker-lifetime-fallback"
    bundle = assets / "worker-fallback.bundle"
    contents = bundle.read_bytes()
    header = contents.split(b"\n\n", 1)[0].decode().splitlines()
    require(len(header) == 3 and header[0] == "# v2 git bundle" and
            header[1].split()[0] == "-" + base and header[2] == source + " " + ref,
            "Unexpected bundle head or prerequisite")
    require(len(contents) == info["bundle_bytes"] and
            hashlib.sha256(contents).hexdigest() == info["bundle_sha256"],
            "Fallback archive digest")
    raw = gzip.decompress((assets / "worker-fallback-inputs.json.gz").read_bytes())
    require(hashlib.sha256(raw).hexdigest() == info["input_sha256"], "Source inventory")
    inventory = json.loads(raw)
    require(len(inventory) == info["input_count"] == 1124, "Incomplete inventory")
    git(repo, "merge-base", "--is-ancestor", base, "HEAD")
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
                  .stdout.decode().strip())
    scratch = repo / "build"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        db = Path(directory)
        git(db, "init", "--bare", "--quiet")
        git(db, "fetch", "--quiet", "--no-tags", "--depth=1", common.as_uri(),
            base + ":refs/heads/public-base")
        require(not (db / "objects/info/alternates").exists() and
                git(db, "rev-list", "--all").stdout.decode().splitlines() == [base] and
                git(db, "cat-file", "-e", source, check=False).returncode != 0,
                "Isolated restore must begin with only the prerequisite")
        git(db, "bundle", "verify", str(bundle))
        git(db, "fetch", "--quiet", "--no-tags", str(bundle), ref + ":refs/heads/restored")
        require(git(db, "rev-parse", "restored^{tree}").stdout.decode().strip() == info["tree"],
                "Restored tree identity")
        listing = git(db, "ls-tree", "-rz", source, "--", *inventory).stdout
        ids = {}
        for row in filter(None, listing.split(b"\0")):
            metadata, name = row.split(b"\t", 1)
            _, kind, oid = metadata.split()
            require(kind == b"blob", "Source path must be a blob")
            ids[name.decode()] = oid
        require(ids.keys() == inventory.keys(), "Restored paths")
        paths = sorted(ids)
        stream = io.BytesIO(git(db, "cat-file", "--batch",
                            data=b"".join(ids[path] + b"\n" for path in paths)).stdout)
        for path in paths:
            oid, kind, size = stream.readline().split()
            data = stream.read(int(size))
            require(oid == ids[path] and kind == b"blob" and stream.read(1) == b"\n"
                    and hashlib.sha256(data).hexdigest() == inventory[path], path)
        require(not stream.read(), "Unexpected trailing blob")
    return {"restored": source, "files": len(inventory), "bundle_bytes": len(contents)}


if __name__ == "__main__":
    print(json.dumps(verify(Path.cwd().resolve(), Path(__file__).resolve().parent)))
