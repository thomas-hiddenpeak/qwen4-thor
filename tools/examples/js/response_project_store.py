"""Private stdio peer for SDK lookups. No network or general tool API."""
import base64
from contextlib import closing
from email.message import Message
import io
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


class _ChatPipe(lookup.chat_client.ChatClient):
    """Run the synchronous checker and disk protocol over parent-owned HTTP."""

    def _open(self, request, timeout):
        raise RuntimeError("the store cannot open a network connection")

    def _post(self, path, body, timeout, *, key=None):
        if path != "/chat/completions" or not key:
            raise ValueError("expected a stored Chat request")
        _send(request=dict(body=body, key=key, timeout=timeout))
        wire = _receive()
        headers = Message()
        for name, value in wire["headers"].items():
            headers[name] = value
        response = io.BufferedReader(lookup.chat_client._ChunkInput(_read_body()))
        response.headers = headers
        response.status = wire["status_code"]
        return response


def main():
    command = _receive()
    # The binding travels on an anonymous pipe, never in argv, logs or the
    # operation directory. The SDK remains in the parent process.
    api = SimpleNamespace(**command["identity"])
    if command.get("chat") is True:
        client = _ChatPipe(api.base_url, api_key=api.api_key)
        if client.base + "/" != api.base_url:
            raise ValueError("expected an explicit /v1 endpoint")
        job = lookup.ChatReleaseLookup(command["directory"], client, **command["settings"])
        run = job.start if command["start"] else job.resume
        _send(proof=run(capabilities=command["capabilities"]))
        return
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
    except (EOFError, BrokenPipeError):
        sys.exit(1)
    except Exception as error:
        # Only public constants cross the pipe. In particular, a wire error
        # may carry an arbitrary code, message and request contents.
        code = lookup.release_lookup_error_code(error)
        if code is None:
            code = "lookup_invalid" if isinstance(error, ValueError) else "lookup_failed"
        _send(error=lookup._LOOKUP_ERRORS[code], code=code)
