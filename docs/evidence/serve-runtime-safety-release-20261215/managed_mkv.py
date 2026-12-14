"""Exercise the issued loopback service with a Matroska upload and stored SSE."""
from base64 import b64encode
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent.parent / "serve-webm-timeline-20261214"
COLORS = ["red", "green", "blue", "yellow", "cyan", "magenta", "black", "white"]
QUESTION = ("Inspect the actual video. What is the dominant color at its start and at its end? "
            "Return lowercase English colors in start and end.")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check_http(replies, row):
    assert set(replies) == set(row["requests"]) == {
        "upload", "audio_only", "foreign_type", "tokens", "live", "stored", "foreign"}
    for name, receipt in row["requests"].items():
        assert sha(replies[name].encode()) == receipt["sha256"]
        assert receipt["status"] == {"audio_only": 400, "foreign_type": 400, "foreign": 404}.get(name, 200)
    fixture = (FIXTURE / "transition-vp9.mkv").read_bytes()
    provenance = json.loads((FIXTURE.parent / "serve-matroska-input-20261214/result.json").read_bytes())
    assert fixture.startswith(bytes.fromhex("1a45dfa3")) and sha(fixture) == row["source_sha256"] == provenance["business"]["vp9_sha256"]
    uploaded = json.loads(replies["upload"])
    assert uploaded["bytes"] == row["bytes"] == len(fixture)
    assert uploaded["id"] == row["file"] and uploaded["filename"] == "clip.mkv"
    assert json.loads(replies["audio_only"])["error"]["code"] == "invalid_file_video"
    assert json.loads(replies["foreign_type"])["error"]["code"] == "invalid_file_video"
    assert "error" in json.loads(replies["foreign"])
    events = [json.loads(line[6:]) for line in replies["live"].splitlines() if line.startswith("data: {")]
    assert [e["sequence_number"] for e in events] == list(range(len(events)))
    assert events[-1]["type"] == "response.completed" and len(events) == row["events"]
    last = events[-1]["response"]
    stored = json.loads(replies["stored"])
    assert last["id"] == stored["id"] == row["response"]
    assert last["status"] == stored["status"] == "completed" and last["output"] == stored["output"]
    assert last["usage"] == stored["usage"]
    assert json.loads(replies["tokens"])["input_tokens"] == last["usage"]["input_tokens"] == row["input_tokens"] > 0
    texts = [c["text"] for item in last["output"] if item["type"] == "message"
             for c in item["content"] if c["type"] == "output_text"]
    delta = "".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")
    assert len(texts) == 1 and json.loads(texts[0]) == json.loads(delta) == row["answer"] == {"start": "red", "end": "blue"}


def run(port, keys, model, output):
    blob = (FIXTURE / "transition-vp9.mkv").read_bytes()
    receipts, replies = {}, {}

    def request(name, method, path, data=None, media="application/json", owner="alpha", status=200):
        body = data if isinstance(data, bytes) else json.dumps(data).encode() if data is not None else None
        headers = {"Authorization": "Bearer " + keys[owner]}
        if body is not None:
            headers["Content-Type"] = media
        with closing(HTTPConnection("127.0.0.1", port, timeout=120)) as conn:
            conn.request(method, "/v1" + path, body, headers)
            resp = conn.getresponse()
            raw = resp.read(4 << 20)
            assert not resp.read(1)
            replies[name] = raw.decode()
            receipts[name] = dict(status=resp.status, method=method, path=path, sha256=sha(raw))
            (output / "http.json.gz").write_bytes(gzip.compress(json.dumps(replies).encode(), mtime=0))
            assert resp.status == status, (name, resp.status, raw[:500])
            return replies[name]

    boundary = "q4t-managed-vp9-webm"
    upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
              f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.mkv"\r\n'
              'Content-Type: video/x-matroska\r\n\r\n').encode() + blob + f'\r\n--{boundary}--\r\n'.encode()
    file_id = json.loads(request("upload", "POST", "/files", upload,
                                 "multipart/form-data; boundary=" + boundary))["id"]
    schema = dict(type="object", properties={k: dict(type="string", enum=COLORS) for k in ("start", "end")},
                  required=["start", "end"], additionalProperties=False)
    common = dict(model=model, reasoning=dict(effort="none"),
                  text=dict(format=dict(type="json_schema", name="video_colors", strict=True, schema=schema)))

    def content(**file):
        return [dict(role="user", content=[dict(type="input_file", **file), dict(type="input_text", text=QUESTION)])]

    generation = dict(common, temperature=0, max_output_tokens=128, store=True)
    foreign_type = "data:video/x-matroska;base64," + b64encode(blob.replace(b"matroska", b"unknown!", 1)).decode()
    request("foreign_type", "POST", "/responses", dict(generation, input=content(filename="clip.mkv", file_data=foreign_type)), status=400)
    audio = (FIXTURE.parents[2] / 'tests/fixtures/file_video/audio-only.mkv').read_bytes()
    request("audio_only", "POST", "/responses", dict(generation, input=content(
        filename="clip.mkv", file_data="data:video/matroska;base64," + b64encode(audio).decode())), status=400)
    inputs = content(file_id=file_id)
    tokens = json.loads(request("tokens", "POST", "/responses/input_tokens", dict(common, input=inputs)))["input_tokens"]
    stream = request("live", "POST", "/responses", dict(generation, input=inputs, stream=True,
                                                        stream_options=dict(include_obfuscation=False)))
    events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: {")]
    identifier = events[-1]["response"]["id"]
    request("stored", "GET", "/responses/" + identifier)
    request("foreign", "GET", "/responses/" + identifier, owner="beta", status=404)
    result = dict(file=file_id, response=identifier, requests=receipts, model_requests=1, bytes=len(blob),
                  input_tokens=tokens, source_sha256=sha(blob), events=len(events), answer={"start": "red", "end": "blue"})
    check_http(replies, result)
    return result
