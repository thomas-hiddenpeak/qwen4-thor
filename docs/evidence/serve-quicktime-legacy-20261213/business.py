"""Compare a recorded project clip with and without the optional QuickTime ftyp atom."""
from base64 import b64encode
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl


def message(resource):
    texts = [c["text"] for item in resource["output"] if item["type"] == "message"
             for c in item["content"] if c["type"] == "output_text"]
    assert resource["status"] == "completed" and len(texts) == 1
    return json.loads(texts[0])


def run(port, ca, keys, model, issued, output):
    fixture = Path(__file__).resolve().parent
    branded = (fixture / "source.mov").read_bytes()
    legacy = (fixture / "capture.mov").read_bytes()
    assert len(legacy) == len(branded) and branded[4:8] == b"ftyp" and legacy[4:8] == b"free"
    context = ssl.create_default_context(cafile=ca)
    receipts = {}

    def exchange(label, method, path, data=None, media="application/json", status=200):
        body = data if isinstance(data, bytes) else json.dumps(data).encode() if data is not None else None
        headers = {"Authorization": "Bearer " + keys["alpha"]}
        if body is not None:
            headers["Content-Type"] = media
        with closing(HTTPSConnection("127.0.0.1", port, context=context, timeout=120)) as conn:
            conn.request(method, "/v1" + path, body, headers)
            response = conn.getresponse()
            wire = response.read(4 << 20)
            assert not response.read(1)
            (output / (label + ".wire.gz")).write_bytes(gzip.compress(wire, mtime=0))
            receipts[label] = dict(status=response.status, method=method, path=path,
                                   content_type=response.getheader("Content-Type"),
                                   wire_sha256=hashlib.sha256(wire).hexdigest())
            assert response.status == status, (label, response.status, wire[:500])
            return wire

    boundary = "q4t-video-ocular-history"
    multipart = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                 f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.mov"\r\n'
                 'Content-Type: video/quicktime\r\n\r\n').encode() + legacy + f'\r\n--{boundary}--\r\n'.encode()
    upload = json.loads(exchange("upload", "POST", "/files", multipart, "multipart/form-data; boundary=" + boundary))
    assert upload["bytes"] == len(legacy) and upload["filename"] == "clip.mov"
    question = "Inspect the actual video. What is the dominant color at its start and at its end? Return lowercase English colors in start and end."
    colors = ["red", "green", "blue", "yellow", "cyan", "magenta", "black", "white"]
    schema = dict(type="object", properties={k: dict(type="string", enum=colors) for k in ("start", "end")},
                  required=["start", "end"], additionalProperties=False)
    common = dict(model=model, temperature=0, max_output_tokens=128, reasoning=dict(effort="none"), store=True,
                  text=dict(format=dict(type="json_schema", name="video_colors", strict=True, schema=schema)))

    def content(file):
        return [dict(role="user", content=[dict(type="input_file", **file), dict(type="input_text", text=question)])]

    def inline(data):
        return content(dict(filename="clip.mov", file_data="data:video/quicktime;base64," + b64encode(data).decode()))

    invalid = json.loads(exchange("truncated", "POST", "/responses", dict(common, input=inline(legacy[:-1])), status=400))
    assert invalid["error"]["code"] == "invalid_file_video", invalid
    counts = {}
    for label, blob in (("branded_tokens", branded), ("legacy_tokens", legacy)):
        row = json.loads(exchange(label, "POST", "/responses/input_tokens",
                                  dict(model=model, input=inline(blob), reasoning=common["reasoning"], text=common["text"])))
        counts[label] = row["input_tokens"]
    # The model sees the original file SHA alongside the selected frames.
    provenance = json.loads((fixture / "token-identities.json").read_bytes())
    assert provenance["source_sha256"] == {k: hashlib.sha256(blob).hexdigest()
                                           for k, blob in (("source", branded), ("capture", legacy))}
    lengths = provenance["lengths"]
    assert counts["branded_tokens"] > 0
    assert counts["legacy_tokens"] - counts["branded_tokens"] == lengths["capture"] - lengths["source"]
    direct = json.loads(exchange("branded_response", "POST", "/responses", dict(common, input=inline(branded))))
    stream = exchange("legacy_stream", "POST", "/responses", dict(common, input=content(dict(file_id=upload["id"])),
                      stream=True, stream_options=dict(include_obfuscation=False)))
    events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith(b"data: {")]
    assert events and events[-1]["type"] == "response.completed"
    assert [e["sequence_number"] for e in events] == list(range(len(events)))
    terminal = events[-1]["response"]
    saved = json.loads(exchange("stored", "GET", "/responses/" + terminal["id"]))
    assert saved["id"] == terminal["id"] and direct["id"] != terminal["id"]
    assert direct["usage"]["input_tokens"] == counts["branded_tokens"], (direct["usage"], counts)
    assert terminal["usage"]["input_tokens"] == counts["legacy_tokens"], (terminal["usage"], counts)
    answer = dict(start="red", end="blue")
    assert message(direct) == message(terminal) == message(saved) == answer
    deltas = "".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")
    assert json.loads(deltas) == answer and saved["usage"] == terminal["usage"]
    return dict(requests=receipts, public_requests=len(receipts), generations=2, events=len(events),
                answer=answer, counts=counts, file_id=upload["id"], stored_id=saved["id"],
                branded_sha256=hashlib.sha256(branded).hexdigest(), legacy_sha256=hashlib.sha256(legacy).hexdigest())
