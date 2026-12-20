"""Private stdio peer for the Node example. No network or general tool API."""
import base64
from contextlib import closing
import json
from pathlib import Path
import sys
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tools.examples import response_project_receipt as lookup
from tools.serve_responses import stream_client as responses


def _receive():
    line = sys.stdin.buffer.readline(1024 * 1024)
    if not line.endswith(b"\n"):
        raise EOFError("closed or oversized control pipe")
    return json.loads(line)


def _send(**values):
    print(json.dumps(values, allow_nan=False, separators=(",", ":")), flush=True)


def _read_body():
    size = 0
    while True:
        _send(ready=True)
        frame = _receive()
        if frame == {"end": True}:
            return
        chunk = base64.b64decode(frame["chunk"], validate=True)
        size += len(chunk)
        if not chunk or size > lookup.store.MAX_WIRE_BYTES:
            raise ValueError("invalid release lookup size")
        yield chunk


def _transfer(steps, step):
    """Accept raw SDK bytes. Node JSON.parse would lose duplicate keys."""
    _send(request=step)
    wire = SimpleNamespace(**_receive())
    rid = step.get("id")
    if not step["options"].get("stream"):
        wire.content = b"".join(_read_body())
        raw = SimpleNamespace(http_response=wire, parse=lambda: json.loads(wire.content))
        return steps.send(responses._checked_recovery_json(raw, rid))

    responses._recovery_headers(wire, rid, "text/event-stream")
    records = responses._RecoveryRecords(rid)
    done = False
    for chunk in _read_body():
        for frame in records.feed(chunk):
            if done:
                raise ValueError("event after SSE end marker")
            data = b"\n".join(line[6:] for line in frame.split(b"\n") if line.startswith(b"data: "))
            done = data == b"[DONE]"
            if not done:
                steps.send(json.loads(data))
    records.finish()
    return steps.send(lookup._END)


def main():
    command = _receive()
    # The binding travels on an anonymous pipe, never in argv, logs or the
    # operation directory. The SDK remains in the parent process.
    api = SimpleNamespace(**command["identity"])
    job = lookup.ResponsesReleaseLookup(command["directory"], api, **command["settings"])
    with closing(job._steps(command["capabilities"], start=command["start"])) as steps:
        step = next(steps)
        while "proof" not in step:
            step = _transfer(steps, step)
        _send(proof=step["proof"])


if __name__ == "__main__":
    try:
        main()
    except responses.ResponsePending as pending:
        _send(pending=dict(id=pending.response_id, status=pending.status))
    except BlockingIOError:
        _send(error="release lookup already in progress")
    except lookup.UnresolvedRead:
        _send(error="inspect unresolved release lookup")
    except (EOFError, BrokenPipeError):
        sys.exit(1)
    except Exception:
        _send(error="invalid release lookup or receipt")
