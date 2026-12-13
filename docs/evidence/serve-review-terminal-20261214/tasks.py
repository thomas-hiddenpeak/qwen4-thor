"""Targeted Thor storage checks with the previous writer and the four retained turns."""
from hashlib import sha256
import gzip
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / "serve-task-media-upgrade-20261214"
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, migration_fixtures, store


def read(path):
    return json.loads(path.read_bytes())


def verify_prior():
    helper = HERE.parent / "serve-task-source-upgrade-20261214/verify.py"
    spec = importlib.util.spec_from_file_location("upgrade", helper)
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    rows = read(ROOT / migration.REGISTRY)["releases"]
    idx, = (i for i, row in enumerate(rows)
            if row["evidence"] == str((HERE / "source-history.tar.gz").relative_to(ROOT)))
    entry = rows[idx]
    old = entry["runtime_sources"]
    assert {task["reader_source"] for task in read(PREVIOUS / "tasks.json").values()} == {store.digest(old)}
    changes = {k for k, v in engine.sources().items() if old[k] != v}
    assert changes == {"tools/examples/chat_client.py", "tools/examples/tool_recovery.py",
                       "tools/project_tasks/engine.py", migration.REGISTRY}
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as directory:
        source = Path(directory) / "historical"
        migration_fixtures.extract_runtime(idx, source)
        previous = json.loads(subprocess.check_output([sys.executable, "-IB", helper,
                                                       "--old-writer", source], timeout=45))
        assert previous["runtime"] == old
        return dict(source=entry["source_commit"], changed=sorted(changes),
                    **checks.verify_anchor(source, previous))


def read_turns():
    archive = json.loads(gzip.decompress((PREVIOUS / "wire.json.gz").read_bytes()))
    assert set(archive) == {"rev780", "discovery"}
    turns = {}
    for label, task in archive.items():
        first, second = task["exchanges"]
        turns[label] = []
        for i, row in enumerate((first, second)):
            raw = row["stream"].encode()
            request = row["request"]
            reply = engine.chat.read_sse(io.BytesIO(raw))
            engine.chat.validate_moderation_receipt(request, reply)
            assert reply.model == request["model"] and reply.id == request["request_id"]
            assert reply.usage["prompt_tokens"] == json.loads(row["plan"])["prompt_tokens"]
            if i == 0:
                invocation, = engine.chat.prepare_tool_calls(reply, engine.VALIDATORS)
                assert invocation.name == "read_project_record"
                assert invocation.arguments == dict(path="docs/MODEL.md", start_line=1, line_count=24)
                assert invocation.call_id == second["request"]["messages"][-1]["tool_call_id"]
            else:
                assert reply.finish_reason == "stop" and reply.message["content"] == task["final"]["answer"]
                assert "Qwen4ExpForConditionalGeneration" in reply.message["content"]
                assert "[docs/MODEL.md:L1-L24]" in reply.message["content"]
            turns[label].append(sha256(raw).hexdigest())
    return turns


if __name__ == "__main__":
    print(json.dumps(dict(turns=read_turns(), upgrade=verify_prior()), indent=2))
