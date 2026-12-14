"""Recheck rev782 using its four original reader/test files in a private directory."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PAIR = "serve-inference-contract-release-20261214"
CLIENT = "tools/examples/chat_client.py"
REST = ("tools/examples/test_chat_client.py", "tools/examples/js/chat_client.mjs",
        "tools/examples/js/test_chat_client.mjs")


def files():
    data = json.loads(gzip.decompress((HERE / "original-contracts.json.gz").read_bytes()))
    assert set(data) == set(REST)
    with tarfile.open(HERE / "source-history.tar.gz") as archive:
        data[CLIENT] = archive.extractfile("pr546/source/" + CLIENT).read().decode()
    return {name: body.encode() for name, body in data.items()}


def check():
    pair = ROOT / "docs/evidence" / PAIR
    contract = json.loads((pair / "registration/packaged-readers.json").read_bytes())
    originals = files()
    pins = {**contract["clients"], **contract["contracts"]}
    assert all(hashlib.sha256(data).hexdigest() == pins[name] for name, data in originals.items())
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
        root = Path(temp)
        stage = root / "docs/evidence" / PAIR
        # Copy the archived scripts, then bind the unchanged imports and
        # evidence at their original relative paths. Never edit a live tree.
        shutil.copytree(pair, stage)
        header = Path("src/server/file_video_container.h")
        (root / header).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / header, root / header)
        for rel in ("docs", "docs/evidence", "tools", "tools/examples", "tools/examples/js"):
            parent = root / rel
            parent.mkdir(exist_ok=True)
            for source in (ROOT / rel).iterdir():
                name = str(source.relative_to(ROOT))
                dest = root / name
                if name in originals:
                    dest.write_bytes(originals[name])
                elif name not in ("docs/evidence", "docs/evidence/" + PAIR, "tools/examples", "tools/examples/js"):
                    dest.symlink_to(source)
        for sub in ("verify.py", "registration/verify.py"):
            subprocess.run([sys.executable, "-IB", stage / sub], check=True, cwd=root, timeout=75)


if __name__ == "__main__":
    check()
