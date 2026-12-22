"""Thor-only exercise. Use a new .q4t-work directory. No HTTP or dispatch."""
from dataclasses import asdict
import gzip
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import select
import signal
import sys

sys.path.insert(0, str(Path.cwd() / "tools/examples"))
import chat_client as chat
import test_chat_client as fixture
import tool_recovery as journal

SOURCE = Path("docs/evidence/serve-chat-mixed-history-20261212/http.json.gz")
CALL, FINAL = json.loads(gzip.decompress(SOURCE.read_bytes()))[:2]
INITIAL = CALL["request"]["messages"]
ANSWER = FINAL["request"]["messages"][-2]["content"]
OLD = "e0b7f547d8f7c7e666c0aeae2178108921d7398824ddf5c45779cddc3cac0da7"


def record(root, turn, history, stream, malformed=False, wrong_type=False):
    example = FINAL if turn == 2 else CALL
    rid = f"check-{turn}"
    request = dict(example["request"], messages=history, request_id=rid,
                   cancel_token=str(turn + 1) * 64, parse_response=True, stream=stream)
    if stream:
        request["stream_options"] = dict(include_usage=True)
    response = dict(json.loads(example["body"]), id=rid)
    choice = response["choices"][0]
    message = choice["message"]
    if turn == 2:
        if wrong_type:
            message["content"] = '{"revision":"762"}'
        delta = dict(content=message["content"])
    else:
        call = message["tool_calls"][0]
        if turn == 0:
            call["id"] = "declined"
            if malformed:
                call["function"]["arguments"] = "{"
        delta = dict(tool_calls=[dict(call, index=0)])
    wire = (fixture.stream([delta], finish=choice["finish_reason"], identifier=rid)
            if stream else json.dumps(response).encode())
    reply = (chat.read_sse if stream else chat.read_json)(
        io.BytesIO(wire), preserve_tool_arguments=turn == 0)
    prefix = f"round-{turn:02d}-"

    def save(name, value):
        journal.save_receipt(root / (prefix + name + ".json"), value)

    save("request", request)
    save("submitted", dict(request_id=rid))
    (root / (prefix + "wire.bin")).write_bytes(wire)
    save("response", asdict(reply))
    return (root / (prefix + "request.json")).read_bytes(), wire, reply, save


def writer(root, stream, malformed, cut, pause):
    with journal.journal_lock(root, create=True):
        journal.save_receipt(root / "run-started.json", dict(
            journal_version=3, model=CALL["request"]["model"],
            max_requests=4, max_tool_calls=8, initial_messages=INITIAL))
        journal.save_receipt(root / "capabilities.json", fixture.capabilities())
        raw, wire, reply, save = record(root, 0, INITIAL, stream, malformed)
        errors = {"declined": "Invalid JSON" if malformed else "Denied before dispatch"}
        feedback = chat.append_tool_errors(INITIAL, reply, errors)
        marker = journal.rejection_receipt(raw, wire, errors)
        if cut == "before":
            pause()
        if cut in ("link-before", "link-after"):
            original = os.link

            def link(source, dest):
                if cut == "link-before":
                    pause()
                original(source, dest)
                pause()

            os.link = link
        if cut != "unmarked":
            save("plan", marker)
        if cut == "published":
            pause()
        save("history", feedback)
        if cut in ("history", "unmarked"):
            pause()
        if cut == "truncated":
            (root / "round-00-wire.bin").write_bytes(wire.split(b"data: [DONE]")[0])
            pause()
        # A distinct, explicitly recorded second turn. Reuse a historical
        # tool result. No live tool, automatic retry or network access.
        _, _, reply, save = record(root, 1, feedback, stream)
        plan = [asdict(c) for c in chat.prepare_tool_calls(reply, {"read_release": lambda _: None})]
        save("plan", plan)
        save("tool-000-started", plan[0])
        if cut == "unknown":
            pause()
        key = plan[0]["call_id"]
        save("tool-000-result", dict(tool_call_id=key, content=ANSWER))
        following = chat.append_tool_results(feedback, reply, {key: ANSWER})
        save("history", following)
        _, _, reply, save = record(root, 2, following, stream, wrong_type=cut == "wrong-type")
        history = chat.append_final(following, reply)
        save("history", history)
        journal.save_receipt(root / "completed.json", dict(requests=3, tool_calls=1, messages=history))
        pause()


def interrupt(root, stream, malformed, cut):
    root.mkdir(mode=0o700)
    reader, writer_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(reader)

        def pause():
            os.write(writer_fd, b"1")
            signal.pause()
            os._exit(2)

        try:
            writer(root, stream, malformed, cut, pause)
        finally:
            os._exit(1)
    os.close(writer_fd)
    try:
        assert select.select([reader], [], [], 10)[0] and os.read(reader, 1) == b"1", root.name
        active = journal.inspect_recovery(root)
        assert active["state"] == "ACTIVE_RUN" and active["automatic_retry"] is False
    finally:
        os.close(reader)
        os.kill(pid, signal.SIGKILL)
        _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == -signal.SIGKILL
    return active["state"]


def exercise(old, root, stream, malformed, cut):
    live = interrupt(root, stream, malformed, cut)
    report = journal.inspect_recovery(root)
    previous = old.inspect_recovery(root)
    assert report["automatic_retry"] is previous["automatic_retry"] is False
    row = dict(active=live, old=previous["state"], state=report["state"])
    for key in ("requests", "attempted_tool_calls", "completed_tool_calls", "rejected_tool_calls"):
        if key in report:
            row[key] = report[key]
    if report.get("rejected_tool_calls"):
        messages = report["messages"]
        call = messages[len(INITIAL)]["tool_calls"][0]
        assert call["id"] == "declined" and call["function"]["arguments"] == ("{" if malformed else "{}")
        assert messages[len(INITIAL) + 1]["content"] == (
            "Invalid JSON" if malformed else "Denied before dispatch")
        assert all(p["call_id"] != "declined" for p in report["pending_tool_calls"])
        if report["state"] == "COMPLETED":
            assert messages[-2]["content"] == ANSWER
            row["revision"] = json.loads(messages[-1]["content"])["revision"]
    return row


def main(old_path, root):
    assert __debug__ and root.resolve().is_relative_to(Path(".q4t-work").resolve())
    assert sha256(old_path.read_bytes()).hexdigest() == OLD
    spec = importlib.util.spec_from_file_location("prior", old_path)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    model = Path("/proc/device-tree/model").read_bytes().rstrip(b"\0").decode()
    root.mkdir(mode=0o700)
    rows = {}
    for stream in (False, True):
        for malformed in (False, True):
            for cut in ("before", "link-before", "link-after", "published", "history",
                        "unmarked", "unknown", "wrong-type", "complete", "truncated"):
                if not stream and cut == "truncated":
                    continue
                key = "-".join(("sse" if stream else "json", "bad" if malformed else "valid", cut))
                rows[key] = exercise(old, root / key, stream, malformed, cut)
    print(json.dumps(dict(device=dict(arch=platform.machine(), model=model),
                          old_reader=OLD, cases=rows), indent=2))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
