"""Check both standalone archives and read native windows with two SDKs."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from tools.ci import client_handoff as client


def collect(tree, target, old, sdk):
    repo = client.Snapshot(ROOT)
    previous = json.loads((HERE.parent / "serve-history-structured-20261221/readback.json").read_bytes())
    sources = {k: hashlib.sha256(repo.git("show", tree + ":" + k)).hexdigest() for k in client.FILES}
    current = client.archive(repo, tree)
    receipt = dict(previous_archive_sha256=previous["final_archive_sha256"],
                   final_archive_sha256=hashlib.sha256(current).hexdigest(), files=sources)
    readers = ["tools/serve_responses/stream_client." + ext for ext in ("d.mts", "mjs", "py")]
    assert [k for k in client.FILES if sources[k] != previous["files"][k]] == readers
    target.mkdir()
    (target / client.PACKAGE).write_bytes(current)
    for name, data, proof in (("old", old.read_bytes(), previous), ("new", current, receipt)):
        client.verify_archive(io.BytesIO(data), proof["final_archive_sha256"], proof["files"])
        path = target / name
        with tarfile.open(mode="r:gz", fileobj=io.BytesIO(data)) as archive:
            archive.extractall(path, filter="data")
        for k, digest in proof["files"].items():
            assert hashlib.sha256((path / k).read_bytes()).hexdigest() == digest
    from replay import inputs
    payload = json.dumps(inputs(ROOT, True)).encode()
    results = {}
    for tag, path in json.loads(sdk.read_bytes()).items():
        if not tag.startswith('node-'):
            continue
        results[tag] = {}
        for name in ("old", "new"):
            data = subprocess.check_output(["node", HERE/"standalone.mjs", target/name, path, name],
                                           input=payload, timeout=30)
            results[tag][name] = json.loads(data)
    (target / "standalone.json").write_text(json.dumps(results, indent=2) + "\n")
    (target / "readback.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["final_archive_sha256"])


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    collect(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
