"""Check the recorded Chat audio histories and run the previous task writer offline."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, migration_fixtures, store

chat = engine.chat
ARCHIVE = HERE.parent / "serve-chat-audio-output-http-20261118/records.tar.gz"
SCHEMA = ROOT / "docs/serve-chat-request-v1.schema.json"
SDKS = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0"}


def read(path):
    return json.loads(path.read_bytes())


def cases():
    # Read only the original response bodies and message inputs, never headers.
    schema = Draft202012Validator(read(SCHEMA))
    with tarfile.open(ARCHIVE) as archive:
        def data(name):
            return archive.extractfile("chat-http-" + name).read()

        def messages(key):
            body = json.loads(data(key + ".request.json"))
            return body.get("request", body)["messages"]

        history = messages("07/history")
        reply = data("07/history.wire").decode()
        missing = data("07/foreign-history.wire").decode()
        assert history == messages("07/foreign-history")
        assert json.loads(data("07/history.http.json"))["status"] == 200
        assert json.loads(data("07/foreign-history.http.json"))["status"] == 404
        assert json.loads(missing)["error"]["code"] == "audio_not_found"
        assert data("07/stored-audio.wire") == data("07/json.wire") == data("06/json.wire")
        tool = chat.read_json(io.BytesIO(data("06/tool.wire")))
        inputs = messages("06/javascript")
        assert inputs == chat.append_tool_results(messages("06/tool"), tool,
            {tool.message["tool_calls"][0]["id"]: inputs[-1]["content"]})
        rows = []
        for key in ("06/json", "06/python", "06/javascript", "06/schema", "07/stored-audio"):
            raw = data(key + ".wire")
            stream = key == "06/python"
            result = (chat.read_sse if stream else chat.read_json)(io.BytesIO(raw))
            prefix = [] if key.startswith("07/") else messages(key)
            choices = [result] if hasattr(result, "message") else [
                result.select(index) for index in range(len(result.choices))]
            expected = []
            for choice in choices:
                msg = choice.message
                previous = [*prefix, msg, history[-1]]
                copy = deepcopy(previous)
                request = chat.make_request(previous, [], stream=False)
                assert previous == copy
                assert not schema.is_valid(dict(request, messages=previous))
                schema.validate(request)
                projected = request["messages"]
                assert projected == [*chat.append_final(prefix, choice), history[-1]]
                assert projected[-2]["audio"] == {"id": msg["audio"]["id"]}
                if key.endswith("stored-audio"):
                    assert history[0]["audio"] == projected[-2]["audio"]
                    assert json.loads(reply)["choices"][0]["message"]["content"] == msg["audio"]["transcript"]
                expected.append(dict(message=msg, projected=projected))
            rows.append(dict(key=key, raw=raw.decode(), stream=stream, model=result.model,
                             prefix=prefix, expected=expected))
        return dict(rows=rows, user=history[-1], reply=reply, missing=missing)


def upgrade():
    helper = HERE.parent / "serve-task-source-upgrade-20261214/verify.py"
    spec = importlib.util.spec_from_file_location("source_checks", helper)
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    releases = read(ROOT / migration.REGISTRY)["releases"]
    index, = (i for i, row in enumerate(releases)
              if row["evidence"] == str((HERE / "source-history.tar.gz").relative_to(ROOT)))
    release = releases[index]
    old = release["runtime_sources"]
    # The pinned reader was the one used by both real TLS project tasks.
    tasks = read(HERE.parent / "serve-model-discovery-20261214/tasks.json")
    assert {task["reader_source"] for task in tasks.values()} == {store.digest(old)}
    changes = sorted(k for k, v in engine.sources().items() if old[k] != v)
    assert changes == ["tools/examples/chat_client.py", "tools/project_tasks/compatible_runtimes.json"]
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as directory:
        source = Path(directory) / "historical"
        migration_fixtures.extract_runtime(index, source)
        original = json.loads(subprocess.check_output([sys.executable, "-IB", helper,
                                                        "--old-writer", source]))
        assert original["runtime"] == old
        return dict(commit=release["source_commit"], changed=changes,
                    **checks.verify_anchor(source, original))


def main():
    data = cases()
    if sys.argv[1:] == ["--export"]:
        print(json.dumps(data, ensure_ascii=False))
        return
    ids = [choice["message"]["audio"]["id"] for row in data["rows"] for choice in row["expected"]]
    assert len(ids) == 6 and len(set(ids)) == 5
    result = dict(archive_sha256=sha256(ARCHIVE.read_bytes()).hexdigest(),
        responses=[dict(key=r["key"], bytes=len(r["raw"].encode()), choices=len(r["expected"]),
                   sha256=sha256(r["raw"].encode()).hexdigest()) for r in data["rows"]],
        audio_ids=ids, upgrade=upgrade())
    if sys.argv[1:] == ["--write"]:
        (HERE / "report.json").write_text(json.dumps(result, indent=2) + "\n")
        return
    assert read(HERE / "report.json") == result
    installed = read(HERE / "installed.json")
    sealed = read(HERE.parent / "serve-observer-mov-release-20261213/registration/packages.json")
    assert set(installed) == {"primary", "fallback"}
    for role, observed in installed.items():
        assert observed["manifest"] == sealed[role]["manifest_sha256"]
        assert all(observed["clients"][k] == sealed[role]["client_files"][k]
                   for k in ("tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs"))
        assert observed["unprojected_each"] == observed["accepted_id_only_each"] == len(ids)
    sdk = read(HERE / "sdks.json")
    assert len(sdk) == 6 and {item["sdk"] for item in sdk} == SDKS
    for item in sdk:
        assert item == dict(sdk=item["sdk"], responses=5, projected=ids,
                            history=200, missing=404, requests=12)
    print("PASS: audio JSON, SSE, tools, n=2, stored reply, six SDKs, four prior task states")


if __name__ == "__main__":
    main()
