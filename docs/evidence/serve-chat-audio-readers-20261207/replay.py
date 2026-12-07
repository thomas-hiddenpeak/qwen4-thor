"""Replay retained native Chat audio through the repository's Python and Node readers."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile


ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = "docs/evidence/serve-chat-audio-output-http-20261118/records.tar.gz"
ARCHIVE_SHA = "d7f5a4c1bbe1b0aa8057b8e5a291321956fbf9ecc4bcee33304852a9e54eea22"
PREFIX = "chat-http-06/"
CASES = {
    PREFIX + "json.wire": ["json-0.wav"],
    PREFIX + "python.wire": ["python-0.pcm"],
    PREFIX + "javascript.wire": ["javascript-0.mp3"],
    PREFIX + "schema.wire": ["schema-0.mp3", "schema-1.mp3"],
    "chat-http-07/json.wire": ["json-0.wav"],
    "chat-http-07/stored-audio.wire": ["json-0.wav"],
    PREFIX + "cancel.wire": [],
}

NODE = """
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const {parseSseWire, parseJsonWire, appendFinal, ProtocolError} =
  await import(pathToFileURL(process.argv[1]));
const raw = readFileSync(0);
try {
  const {result} = (process.argv[2] === 'sse' ? parseSseWire : parseJsonWire)(raw);
  const choices = result.choices?.map(choice => ({...result, ...choice})) ?? [result];
  console.log(JSON.stringify({usage: result.usage, choices: choices.map(choice => ({
    message: choice.message, history: appendFinal([], choice)}))}));
} catch (error) {
  if (!(error instanceof ProtocolError)) throw error;
  console.log(JSON.stringify({rejected: error.message}));
}
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def python_reader(client, wire, sse):
    try:
        result = (client.read_sse if sse else client.read_json)(io.BytesIO(wire))
        choices = ([result.select(i) for i in range(len(result.choices))]
                   if isinstance(result, client.MultiCompletion) else [result])
        return {"usage": result.usage, "choices": [
            {"message": item.message, "history": client.append_final([], item)}
            for item in choices]}
    except client.ProtocolError as error:
        return {"rejected": str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", type=Path, default=ROOT)
    parser.add_argument("--expect-original-rejection", action="store_true")
    args = parser.parse_args()
    examples = args.readers.resolve() / "tools/examples"
    sys.path.insert(0, str(examples))
    import chat_client
    blob = subprocess.check_output(["git", "show", "HEAD:" + ARCHIVE], cwd=ROOT)
    assert digest(blob) == ARCHIVE_SHA
    rows = []
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        for name, assets in CASES.items():
            wire = archive.extractfile(name).read()
            sse = wire.startswith(b"data:")
            detected = python_reader(chat_client, wire, sse)
            node = json.loads(subprocess.check_output(
                ["node", "--input-type=module", "-e", NODE,
                 str(examples / "js/chat_client.mjs"), "sse" if sse else "json"],
                input=wire))
            row = {"wire": name, "sha256": digest(wire)}
            if not assets or args.expect_original_rejection:
                assert "rejected" in detected and "rejected" in node, name
                if assets:
                    assert detected["rejected"] in ("unsupported message field", "unsupported delta field")
                    assert node["rejected"] in ("unsupported object field", "reasoning usage mismatch")
                row.update(python_error=detected["rejected"], node_error=node["rejected"])
            else:
                assert detected == node, name
                if sse:
                    chunks = [json.loads(line[6:]) for line in wire.splitlines()
                              if line.startswith(b"data: {")]
                    usage = chunks[-1]["usage"]
                    deltas = [c["delta"] for chunk in chunks for c in chunk["choices"]]
                    audio = [d["audio"] for d in deltas if d.get("audio")]
                    reference = [{"role": "assistant",
                                  "content": "".join(d.get("content") or "" for d in deltas) or None,
                                  "audio": {"id": next(a["id"] for a in audio if "id" in a),
                                            "expires_at": next(a["expires_at"] for a in audio if "expires_at" in a),
                                            "transcript": "".join(a.get("transcript", "") for a in audio),
                                            "data": "".join(a.get("data", "") for a in audio)}}]
                else:
                    value = json.loads(wire)
                    usage = value["usage"]
                    reference = [c["message"] for c in value["choices"]]
                assert detected["usage"] == usage
                seen = []
                for item, expected, asset in zip(detected["choices"], reference, assets, strict=True):
                    message = item["message"]
                    assert message == expected, name
                    audio = message["audio"]
                    assert item["history"] == [{**expected, "audio": {"id": audio["id"]}}]
                    decoded = base64.b64decode(audio["data"], validate=True)
                    assert decoded == archive.extractfile(PREFIX + asset).read()
                    seen.append({"asset": asset, "bytes": len(decoded), "sha256": digest(decoded)})
                row["verified"] = seen
            rows.append(row)
    print(json.dumps({"archive_sha256": ARCHIVE_SHA, "records": rows}, indent=2))


if __name__ == "__main__":
    main()
