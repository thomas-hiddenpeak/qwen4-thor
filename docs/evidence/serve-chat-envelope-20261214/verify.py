"""Replay original Chat envelopes and reopen archived project task ledgers."""
import argparse
from contextlib import closing
from dataclasses import asdict
from email.message import Message
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/examples")]
import chat_client as chat
from tool_recovery import inspect_recovery
from tools.project_tasks import engine, migration, migration_fixtures, runner, store

PUBLIC = HERE.parent / "serve-chat-usage-contract-20261211"
ARCHIVE = HERE.parent / "serve-project-tasks-20261104/records.tar.gz"
JOURNAL = HERE.parent / "application-service-20261102/correction/execution/business/candidate-ordinary/release-query"


def cases():
    compressed = (PUBLIC / "managed.http.json.gz").read_bytes()
    assert sha256(compressed).hexdigest() == json.loads((PUBLIC / "managed.json").read_bytes())["wire_archive_sha256"]
    rows = {}
    for role, exchanges in json.loads(gzip.decompress(compressed)).items():
        for operation, wire in exchanges.items():
            stream = wire.startswith("data:")
            events = ([json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: {")]
                      if stream else [json.loads(wire)])
            first = events[0]
            stamp, tier = first["created"], first["service_tier"]
            assert type(stamp) is int and tier == "default"
            assert all([event["created"], event["service_tier"]] == [stamp, tier] for event in events)
            body = dict(model=first["model"], messages=[dict(role="user", content="Envelope replay")],
                        stream=stream, service_tier="priority")
            if stream:
                body["stream_options"] = {"include_usage": True}
            rows[f"{role}/{operation}"] = dict(wire=wire, body=body, expected=[stamp, tier],
                events=len(events), mime="text/event-stream" if stream else "application/json")
    assert len(rows) == 6 and sum(row["events"] for row in rows.values()) == 18
    return rows


def public_python(rows):
    client = chat.ChatClient("http://127.0.0.1/v1")
    for row in rows.values():
        response = io.BytesIO(row["wire"].encode())
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = row["mime"]
        with patch.object(client, "_post", return_value=response) as post:
            result = client.complete(row["body"])
        post.assert_called_once()
        assert [result.created, result.service_tier] == row["expected"]


def official_python(rows, expected_version):
    import openai
    assert openai.__version__ == expected_version
    if expected_version.startswith("2."):
        import httpx
    else:
        import httpx2 as httpx
    for row in rows.values():
        posts = []
        def respond(request):
            posts.append(json.loads(request.content))
            return httpx.Response(200, headers={"Content-Type": row["mime"]}, content=row["wire"].encode())
        with openai.OpenAI(base_url="http://127.0.0.1/v1", api_key="fixture", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
            result = client.chat.completions.create(**row["body"])
            packets = list(result) if row["body"]["stream"] else [result]
            assert len(packets) == row["events"]
            assert all([item.created, item.service_tier] == row["expected"] for item in packets)
        assert posts == [row["body"]]


def copy_control(original, cause):
    # Build a fresh, internally valid SQLite chain over the original wire files.
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        original.db.backup(db)
        checked = store.Ledger(original.path, db, original.meta["store_id"])
        events = checked.events()
        db.execute("DELETE FROM events")
        last_response = max(event["seq"] for event in events if event["kind"] == "response")
        for event in events:
            kind, payload = event["kind"], event["payload"]
            if event["seq"] == last_response:
                wire = next(path for path in original.path.glob("wire-*.bin")
                            if sha256(path.read_bytes()).hexdigest() == payload["wire_sha256"])
                decode = chat.read_sse if original.spec["stream"] else chat.read_json
                fields = asdict(decode(io.BytesIO(wire.read_bytes())))
                payload = dict(payload, receipt_version=2, completion=fields)
                if cause == "time":
                    fields["created"] += 1
                elif cause == "tier":
                    fields["service_tier"] = "priority"
                elif cause == "missing_tier":
                    del fields["service_tier"]
                elif cause == "missing_pair":
                    del fields["service_tier"], fields["created"]
            checked.append(kind, payload)
        if cause == "matching":
            assert engine.replay(checked)["phase"] == "COMPLETED"
        else:
            try:
                engine.replay(checked)
            except ValueError as error:
                assert str(error) == "wire/response identity"
            else:
                raise AssertionError(f"accepted altered receipt: {cause}")


def ledger_replay():
    result = {}
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as temporary, tarfile.open(ARCHIVE) as archive:
        for member in archive.getmembers():
            match = re.fullmatch(r"tls-correction/tasks/tasks/([a-f0-9]{64})/(ledger\.db|(?:check|wire)-\d{3}\.bin)", member.name)
            if match:
                assert member.isfile()
                path = Path(temporary, *match.groups())
                path.parent.mkdir(mode=0o700, exist_ok=True)
                with path.open("xb") as destination, archive.extractfile(member) as source:
                    destination.write(source.read())
                path.chmod(0o600)
        for database in sorted(Path(temporary).glob("*/ledger.db")):
            original = database.read_bytes()
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                store_id = json.loads(db.execute("SELECT value FROM meta").fetchone()[0])["store_id"]
                ledger = store.Ledger(database.parent, db, store_id)
                state = engine.public(ledger, engine.replay(ledger))
                assert state["state"] == "COMPLETED" and state["outcome"] == "ANSWERED"
                assert state["saved_tool_results"] == 1 and state["automatic_retry"] is False
                assert "Qwen4ExpForConditionalGeneration" in state["answer"] and "[docs/MODEL.md:L1-L24]" in state["answer"]
                for cause in ("matching", "time", "tier", "missing_tier", "missing_pair"):
                    copy_control(ledger, cause)
                result[database.parent.name] = dict(ledger_sha256=sha256(original).hexdigest(),
                    answer_sha256=sha256(state["answer"].encode()).hexdigest(),
                    requests=state["requests"], saved_tool_results=state["saved_tool_results"], state=state["state"])
            assert database.read_bytes() == original
    assert len(result) == 3
    old = inspect_recovery(JOURNAL)
    assert (old["state"], old["requests"], old["completed_tool_calls"], old["automatic_retry"]) == ("COMPLETED", 2, 1, False)
    return dict(tasks=result, controls_per_task=["matching", "time", "tier", "missing_tier", "missing_pair"],
                journal=[old["state"], old["requests"], old["completed_tool_calls"], old["automatic_retry"]],
                migrated=public_migration(build))


def public_migration(build):
    with tempfile.TemporaryDirectory(dir=build) as directory:
        root = Path(directory) / "tasks"
        store.init(root)
        key = "saved-project-answer"
        source = migration_fixtures.clone_history(0, root, key, None)
        binding = source["binding"]
        try:
            runner.inspect(root, binding, key)
        except store.ContractError as error:
            assert error.code == "runtime_changed"
        else:
            raise AssertionError("runtime guard was bypassed")
        path = root.parent / "migration.json"
        plan = migration.prepare(root, binding, key, path, "Retain historical Chat receipts")
        result = migration.apply(root, binding, key, path, plan["plan_sha256"])
        assert result["no_execution"] and result["migration_applied"]
        second = migration.apply(root, binding, key, path, plan["plan_sha256"])
        assert second["no_execution"] and second["already_applied"] and second["revision"] == result["revision"]
        public = runner.inspect(root, binding, key)
        assert public["answer"] == source["final"]["message"]["content"] and public["migrations"] == 1
        assert public["state"] == "COMPLETED" and public["automatic_retry"] is False
        return dict(before="runtime_changed", after=public["state"], repeated_apply="already_applied",
                    requests=public["requests"], tool_attempts=public["tool_attempts"],
                    saved_tool_results=public["saved_tool_results"], migrations=public["migrations"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-sdk")
    parser.add_argument("--sdk-plan", type=Path)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    rows = cases()
    if args.python_sdk:
        official_python(rows, args.python_sdk)
        return
    public_python(rows)
    result = dict(responses={name: dict(expected=row["expected"], events=row["events"], mime=row["mime"])
                             for name, row in rows.items()}, recovery=ledger_replay())
    saved = HERE / "replay.json"
    if args.sdk_plan:
        plan = json.loads(args.sdk_plan.read_bytes())
        sdks = plan["sdks"]
        assert set(sdks) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                             "node-6.34.0", "node-7.47.0"}
        for name, location in sdks.items():
            language, version = name.split("-")
            if language == "python":
                subprocess.run([location, "-IB", __file__, "--python-sdk", version], check=True)
            else:
                data = subprocess.check_output([plan["node"], HERE / "reader.mjs", location, version],
                                               input=json.dumps(rows).encode())
                assert json.loads(data) == {name: row["expected"] for name, row in rows.items()}
        result["sdk_versions"] = sorted(sdks)
    if args.write:
        assert "sdk_versions" in result
        args.write.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    else:
        reference = json.loads(saved.read_bytes())
        if not args.sdk_plan:
            del reference["sdk_versions"]
        assert result == reference
    print("PASS: six original Chat responses, three durable tasks and one tool journal")


if __name__ == "__main__":
    main()
