"""Compare read-only lookups over the six original and reconstructed Chat streams."""
from collections import Counter
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "serve-chat-stream-prefixes-20261220"
sys.path.insert(0, str(SOURCE))
import verify as history

chat = history.chat
END = history.END
DIAG = b'data: {"error":{"message":"busy","type":"server_error","code":"temporary","param":null}}\r\n\r\n'


def samples(name, live):
    chunks = history.frames(live)
    first = chunks[0]
    yield "control", first
    for cut in (1, 2, len(chunks) - 1):
        prefix = b"".join(chunks[:cut])
        yield "ok-cut-" + str(cut), prefix + DIAG
        yield "ok-end-" + str(cut), prefix + DIAG + END
    yield "ok-lines", first + DIAG.replace(b'{"error":', b'{"error":\ndata: ') + b': note\r\n\r\n' + END
    for field, prefix in history.conflicts(name, live):
        yield "conflict-" + field, prefix + DIAG + END
    yield "live", first + DIAG + END
    yield "bad-empty", DIAG
    yield "bad-late", live + DIAG
    yield "bad-second", first + DIAG + DIAG
    yield "bad-event", first + DIAG + chunks[1]
    yield "bad-after", first + DIAG + END + chunks[1]
    yield "bad-repeat", first + DIAG + END + END
    yield "bad-tail", first + DIAG + b"data: {"
    yield "bad-mixed", first + DIAG.replace(b'{"error"', b'{"choices":[],"error"')
    yield "bad-name", first + DIAG.replace(b'"param":null', b'"param":[]')
    yield "bad-code", first + DIAG.replace(b'"temporary"', b'[]')
    yield "bad-duplicate", first + DIAG.replace(b'"param":null', b'"param":null,"param":null')


def python(body, key, caps, live, saved, rows, replay):
    expected = chat.read_sse(io.BytesIO(live))
    api = chat.ChatClient("https://q4t.invalid/v1")
    api.opener = Mock()
    out = {}
    for name, raw in rows.items():
        for method in ("GET", "POST"):
            if name == "live" and method == "GET":
                continue
            api.opener.reset_mock()
            try:
                if method == "GET":
                    api.opener.open.return_value = history.Response(json.dumps(saved).encode(), "application/json")
                    answer = api.stored_completion(expected.id, body, received_sse=raw)
                else:
                    api.opener.open.return_value = history.Response(raw if name == "live" else replay)
                    answer = api.recover_stored_completion(body, key=key, capabilities=caps,
                                                           received_sse=live if name == "live" else raw)
            except chat.ProtocolError as error:
                result = "conflict" if "conflicts" in str(error) else "invalid"
            except chat.RemoteError:
                result = "remote"
            else:
                for field in ("id", "model", "created", "usage", "choices", "message", "finish_reason", "logprobs"):
                    assert getattr(answer, field, None) == getattr(expected, field, None), field
                result = "match"
            assert api.opener.open.call_count <= 1
            for call in api.opener.open.call_args_list:
                request = call.args[0]
                assert request.get_method() == method
                assert request.full_url == api.base + "/chat/completions" + (
                    "/" + expected.id if method == "GET" else "")
                if method == "POST":
                    assert request.get_header("Idempotency-key") == key
                    assert json.loads(request.data) == dict(body, q4t_replay_only=True)
            out[method + "/" + name] = [result, api.opener.open.call_count]
    return out


def collect(plan=None):
    caps, sources = history.inputs()
    captures = json.loads(gzip.decompress((SOURCE / "results.json.gz").read_bytes()))
    results = {"python": {}}
    for name, (body, live, key, previous) in sources.items():
        saved = history.resource(name, live)
        replay = captures[name]["replay"].encode()
        if previous is not None:
            assert previous == replay
        rows = dict(samples(name, live))
        results["python"][name] = python(body, key, caps, live, saved, rows, replay)
        if plan:
            packet = dict(body=body, key=key, capabilities=caps, live=live.decode(), saved=saved,
                          replay=replay.decode(), rows={k: v.decode() for k, v in rows.items()})
            for version in history.SDK:
                sdk = "node-" + version
                cmd = ["node", HERE / "node.mjs", version, plan[sdk]]
                results.setdefault(sdk, {})[name] = json.loads(subprocess.check_output(
                    cmd, text=True, input=json.dumps(packet), timeout=30))
    return results


if __name__ == "__main__":
    assert __debug__
    results = collect(json.loads(Path(sys.argv[1]).read_bytes()))
    for sdk, groups in results.items():
        print(sdk, Counter(tuple(v) for cases in groups.values() for v in cases.values()), file=sys.stderr)
    sys.stdout.buffer.write(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
