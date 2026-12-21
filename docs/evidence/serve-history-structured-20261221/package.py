"""Compare the generated web search patterns and exercise both standalone readers."""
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
from tools.serve_responses.web_contract import DOMAIN_PATTERN


def lookups():
    root = "/v1/conversations"
    receipt = dict(header="Idempotency-Key", match="same_client_key_target_and_body",
                   lookup_field="q4t_replay_only", lookup_value=True, missing_receipt="stored_write_outcome_unknown",
                   post_paths=[root, root + "/{conversation_id}", root + "/{conversation_id}/items",
                               "/v1/chat/completions/{completion_id}"])
    options = dict(key="test-key", capabilities=dict(application_state=dict(stored_write_receipts=receipt)))
    cases = []
    for key, value in [("country", "CN"), ("city", "上海"), ("allowed_domains", "example.org")]:
        for suffix in ("", "\n"):
            tool = dict(type="web_search")
            if key == "allowed_domains":
                tool["filters"] = {key:[value+suffix]}
            else:
                tool["user_location"] = {key:value+suffix}
            row = dict(type="additional_tools", id="stored", role="developer", tools=[tool])
            cases.append((row, not suffix))
    return json.dumps(dict(options=options, cases=cases)).encode()


def collect(tree, target, old):
    repo = client.Snapshot(ROOT)
    previous = json.loads((HERE.parent / "serve-batch-generation-20261221/readback.json").read_bytes())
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
    for filename in readers:
        original = (target / "old" / filename).read_bytes()
        updated = (target / "new" / filename).read_bytes()
        domain = rb'^[^/:?#@%\\[\\]\\s]+$'
        assert original.count(domain) == 1
        original = original.replace(domain, json.dumps(DOMAIN_PATTERN)[1:-1].encode())
        for pattern in (rb'^[A-Z]{2}', rb'^[^\\r\\n\\u0000]*'):
            assert original.count(pattern+b"$") == 1
            original = original.replace(pattern+b"$", pattern+rb"(?![\\s\\S])")
        assert updated == original
    for name in ("old", "new"):
        for binary, probe in (([sys.executable,"-IB"], "lookup.py"), (["node"], "lookup.mjs")):
            subprocess.run([*binary, HERE / probe, target / name], input=lookups(), check=True, timeout=30)
    (target / "readback.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["final_archive_sha256"])


if __name__ == "__main__":
    collect(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
