"""Check the recorded HTTP bodies. With --official, also check ChatKit types."""

import argparse
import hashlib
import json
from pathlib import Path


def replay(capture, adapter=None):
    version = capture["build"]
    deadline = capture["scenario"] == "deadline"
    assert capture["tcp_connections"] == 1
    replies = capture["requests"]
    server = capture["server"]
    assert len(replies) == (1 if version == "before" else 2)
    total = 0
    for index, reply in enumerate(replies):
        body = reply["sse"].encode()
        assert hashlib.sha256(body).hexdigest() == reply["body_sha256"]
        assert body.endswith(b"\r\n\r\n")
        frames = body[:-4].split(b"\r\n\r\n")
        assert all(frame.startswith(b"data: ") for frame in frames)
        events = [json.loads(frame[6:]) for frame in frames]
        if adapter:
            for frame in frames:
                adapter.validate_json(frame[6:], strict=True)
        assert reply["http_status"] == 200 and len(events) == reply["frames"]
        assert events[0]["type"] == "thread.created"
        assert any(event["type"] == "stream_options" for event in events)
        assert events[-1]["type"] == reply["terminal"]
        errors = [event for event in events if event["type"] == "error"]
        assert errors == reply["errors"]
        total += len(events)
        if version == "before":
            assert not reply["chunked_body_complete"] and not errors
            assert events[-1]["type"] == "stream_options"
            assert server == [dict(request=1, error_status=0,
                                   terminal_hooks=0, reusable=False)]
            continue
        assert reply["chunked_body_complete"]
        status = (408 if deadline else 503) if index == 0 else 0
        assert server[index] == dict(request=index + 1, error_status=status,
                                     terminal_hooks=1, reusable=True)
        if index == 0:
            message = ("The response timed out. " if deadline else
                       "The service is stopping. ") + "Check the thread before retrying."
            assert errors == [dict(type="error", code="custom",
                                   message=message, allow_retry=False)]
            assert events[-1] == errors[0]
        else:
            assert not errors and events[-1]["type"] == "thread.item.done"
            item = events[-1]["item"]
            assert item["type"] == "assistant_message"
            assert any(part.get("text") == "actual worker output" for part in item["content"])
    if version == "after":
        assert len(server) == 3 and server[-1] == dict(
            first_status="cancelled", active_permits=0, worker_calls=2)
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    captures = json.loads((root / "observations.json").read_bytes())
    adapter = None
    if args.official:
        import chatkit.types
        from pydantic import TypeAdapter

        adapter = TypeAdapter(chatkit.types.ThreadStreamEvent)
        digest = hashlib.sha256(Path(chatkit.types.__file__).read_bytes()).hexdigest()
        assert all(row["validated_types_sha256"] == digest for row in captures["http"])
    assert [(row["build"], row["scenario"]) for row in captures["http"]] == [
        (build, reason) for build in ("before", "after") for reason in ("deadline", "stop")]
    expected = (root / "required.txt").read_text().splitlines()
    checks = captures["targeted_checks"]
    assert sorted(checks["after"]["cases"]) == sorted("[PASS] " + case for case in expected)
    assert checks["before"]["cases"] == ["[FAIL] " + expected[0], "[FAIL] " + expected[1],
                                         "[PASS] " + expected[2]]
    assert checks["before"]["test_source_sha256"] == checks["after"]["test_source_sha256"]
    print(f'{sum(replay(row, adapter) for row in captures["http"])} SSE frames, '
          f'6 HTTP responses, {len(expected)} focused checks')
