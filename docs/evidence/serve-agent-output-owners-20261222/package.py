"""Check both standalone archives and replay six SDK versions without a server."""
from concurrent.futures import ThreadPoolExecutor
import gzip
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
    previous = json.loads((HERE.parent / "serve-compact-agent-readers-20261221/readback.json").read_bytes())
    sources = {k: hashlib.sha256(repo.git("show", tree + ":" + k)).hexdigest() for k in client.FILES}
    current = client.archive(repo, tree)
    receipt = dict(previous_archive_sha256=previous["final_archive_sha256"],
                   final_archive_sha256=hashlib.sha256(current).hexdigest(), files=sources)
    readers = ["tools/serve_responses/stream_client." + ext for ext in ("mjs", "py")]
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
    receipt['changed'] = readers
    (target / 'readback.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(receipt['final_archive_sha256'], flush=True)
    for name in ('old', 'new'):
        run(target / name / 'tools/serve_responses', sdk, target / (name + '.json.gz'))


def run(source, sdk, path):
    from variants import matrix
    worker = HERE
    payload = json.dumps(matrix(), ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()

    def replay(pair):
        tag, exe = pair
        cmd = ([exe, '-IB', worker/'worker.py', source] if tag.startswith('python-') else
               ['node', worker/'worker.mjs', source, exe, tag.split('-')[1]])
        result = json.loads(subprocess.check_output(cmd, input=payload, timeout=120))
        assert result['sdk'] == tag
        return tag, result['results']

    with ThreadPoolExecutor(3) as pool:
        runs = dict(pool.map(replay, json.loads(sdk.read_bytes()).items()))
    data = dict(matrix=hashlib.sha256(payload).hexdigest(), runs=runs)
    path.write_bytes(gzip.compress(json.dumps(data, sort_keys=True).encode(), mtime=0))
    print(len(runs), len(next(iter(runs.values()))), 'rows per SDK', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    collect(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
