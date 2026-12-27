"""Independently decode the FLAC outputs of the native speech worker tests."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import wave

if not __debug__:
    raise SystemExit("Assertions required")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def decode(path):
    data = subprocess.check_output(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", path,
         "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"], timeout=20)
    with wave.open(io.BytesIO(data)) as stream:
        assert (stream.getnchannels(), stream.getframerate(), stream.getsampwidth()) == (1, 24000, 2)
        pcm = stream.readframes(stream.getnframes())
    other = subprocess.check_output(
        ["sox", path, "-t", "raw", "-e", "signed-integer", "-b", "16", "-L", "-"],
        timeout=20)
    assert pcm == other and pcm
    return pcm


def check(full, isolated):
    records = []
    for n in (1, 2, 15, 16, 255, 256, 1023, 1024, 1025, 2049, 4096, 131073, 2098177):
        name = f"native-{n}.flac"
        actual = full/name
        encoded = actual.read_bytes()
        assert encoded == (isolated/name).read_bytes()
        expected = actual.with_suffix(".pcm").read_bytes()
        assert len(expected) == n*2 and expected == (isolated/f"native-{n}.pcm").read_bytes()
        assert decode(actual) == expected
        records.append(dict(samples=n, input=sha(expected), output=sha(encoded), size=len(encoded)))
    api, code = [sha(Path("src/server/speech_flac."+suffix).read_bytes()) for suffix in ("h", "cpp")]
    source = sha(f"{api}:{code}".encode())
    for name in ("encoded.flac", "stream.flac"):
        meta = json.loads((full/(name+".json")).read_bytes())
        pcm = decode(full/name)
        data = (full/name).read_bytes()
        assert meta["modules"] == [dict(name="q4t-flac", version="1", sha256=source)]
        assert sha(pcm) == meta["source_pcm16_sha256"] and len(pcm) == 2*meta["samples"]
        assert sha(data) == meta["output_sha256"] and len(data) == meta["output_bytes"]
        records.append(dict(samples=meta["samples"], input=sha(pcm), output=sha(data), size=len(data)))
    return dict(records=records, source=source, decoders=["FFmpeg", "SoX"])


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
