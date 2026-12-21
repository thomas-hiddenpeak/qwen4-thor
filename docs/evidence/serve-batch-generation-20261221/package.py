"""Exercise unchanged Chat parsing and the single new export in the two reader packages."""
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


def collect(tree, target, old):
    repo = client.Snapshot(ROOT)
    previous = json.loads((HERE.parent / "serve-chat-diagnostic-prefix-20261221/readback.json").read_bytes())
    sources = {k: hashlib.sha256(repo.git("show", tree + ":" + k)).hexdigest() for k in client.FILES}
    current = client.archive(repo, tree)
    receipt = dict(previous_archive_sha256=previous["final_archive_sha256"],
                   final_archive_sha256=hashlib.sha256(current).hexdigest(), files=sources)
    js = "tools/examples/js/chat_client.mjs"
    assert [k for k in client.FILES if sources[k] != previous["files"][k]] == [js]
    target.mkdir()
    (target / client.PACKAGE).write_bytes(current)
    for name, data, proof in (("old", old.read_bytes(), previous), ("new", current, receipt)):
        client.verify_archive(io.BytesIO(data), proof["final_archive_sha256"], proof["files"])
        path = target / name
        with tarfile.open(mode="r:gz", fileobj=io.BytesIO(data)) as archive:
            archive.extractall(path, filter="data")
        for k, digest in proof["files"].items():
            assert hashlib.sha256((path / k).read_bytes()).hexdigest() == digest
    original = (target / "old" / js).read_bytes()
    marker = b"function validateOutputReceipts(request, result)"
    assert original.count(marker) == 1
    assert original.replace(marker, b"export " + marker) == (target / "new" / js).read_bytes()
    subprocess.run(["node", HERE / "exports.mjs", target / "old" / js, target / "new" / js],
                   check=True, timeout=30)
    (target / "readback.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["final_archive_sha256"])


if __name__ == "__main__":
    collect(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
