"""Exercise the two extracted reader packages, retaining the same fixture driver."""
from hashlib import sha256
import gzip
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


def run(root, sdk):
    sys.path.insert(0, str(root / "tools/examples"))
    import chat_client
    sys.path.insert(0, str(HERE))
    import matrix
    assert matrix.chat is chat_client
    for module in (matrix.chat, matrix.chat.deadline_http):
        assert Path(module.__file__).resolve().is_relative_to(root / "tools/examples")
    # Retain exactly the same JS driver. Only its relative Chat imports
    # resolve to the extracted tree. The pinned SDK loader is test equipment.
    runner = root / "docs/evidence/reader"
    runner.mkdir(parents=True)
    (runner / "node.mjs").write_bytes((HERE / "node.mjs").read_bytes())
    (root / "tools/serve_protocol").mkdir()
    (root / "tools/serve_protocol/sdk.mjs").write_bytes((ROOT / "tools/serve_protocol/sdk.mjs").read_bytes())
    matrix.HERE = runner
    output = matrix.collect(json.loads(sdk.read_bytes()))
    print(json.dumps(output, sort_keys=True))


def collect(old, tree, work, sdk):
    repo = client.Snapshot(ROOT)
    previous = json.loads((HERE.parent / "serve-computer-actions-20261221/readback.json").read_bytes())
    files = {p: sha256(repo.git("show", tree + ":" + p)).hexdigest() for p in client.FILES}
    current = client.archive(repo, tree)
    proof = dict(previous_archive_sha256=previous["final_archive_sha256"],
                 final_archive_sha256=sha256(current).hexdigest(), files=files,
                 changed=[p for p in client.FILES if files[p] != previous["files"][p]])
    assert proof["changed"] == ["tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs"]
    work.mkdir()
    (work / client.PACKAGE).write_bytes(current)
    for phase, raw, expected in (("before", old.read_bytes(), previous), ("after", current, proof)):
        client.verify_archive(io.BytesIO(raw), expected["final_archive_sha256"], expected["files"])
        root = work / phase
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            archive.extractall(root, filter="data")
        for p, digest in expected["files"].items():
            assert sha256((root / p).read_bytes()).hexdigest() == digest
        output = subprocess.check_output([sys.executable, "-IB", __file__, "--run", root, sdk], timeout=60)
        assert json.loads(output) == json.loads(gzip.decompress((HERE / (phase + ".json.gz")).read_bytes()))
        (work / (phase + ".json.gz")).write_bytes(gzip.compress(output, mtime=0))
        print(phase, expected["final_archive_sha256"], flush=True)
    (work / "readback.json").write_text(json.dumps(proof, indent=2) + "\n")


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1] == "--run":
        run(*map(Path, sys.argv[2:]))
    else:
        collect(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]).resolve(), Path(sys.argv[4]))
