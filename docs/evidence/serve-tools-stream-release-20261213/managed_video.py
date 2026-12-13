"""Replay the accepted long tool request through a sealed loopback gateway."""
import gzip
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import tarfile
from time import monotonic
from types import ModuleType


EVIDENCE = Path(__file__).resolve().parent.parent
ARCHIVE = EVIDENCE / "serve-program-video-artifact-20261213/first-attempt.tar.gz"
NATIVE = EVIDENCE / "serve-response-idle-20261213/native.json"


def original_client():
    with tarfile.open(ARCHIVE) as archive:
        source = archive.extractfile("client.py").read()
    assert hashlib.sha256(source).hexdigest() == json.loads(
        NATIVE.read_bytes())["model_client_sha256"]
    client = ModuleType("accepted_video_client")
    exec(compile(source, str(ARCHIVE) + "/client.py", "exec"), client.__dict__)
    return client


def run(port, keys, model, source, output):
    client = original_client()
    # Both sealed packages expose HTTP on a private loopback namespace.
    def loopback(host, port, *, context, timeout):
        assert host == "127.0.0.1" and timeout == 120
        return HTTPConnection(host, port, timeout=timeout)
    client.HTTPSConnection = loopback
    started = monotonic()
    row = client.run(port, None, keys, model, source, output)
    row["elapsed_seconds"] = round(monotonic() - started, 3)
    wire = gzip.decompress((output / "live.wire.gz").read_bytes())
    replay = gzip.decompress((output / "replay.wire.gz").read_bytes())
    row["heartbeats"] = wire.splitlines().count(b": keep-alive")
    row["replay_heartbeats"] = replay.splitlines().count(b": keep-alive")
    assert row["heartbeats"] >= 2 and row["replay_heartbeats"] == 0
    assert client.frames(wire) == client.frames(replay)
    return row
