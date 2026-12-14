"""Exercise opposite default videos of the same Matroska streams through native TLS."""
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


def run(port, ca, keys, model, output, get, proc, ingress, leaf, limitfd):
    fixture = Path(__file__).resolve().parent
    h264 = (fixture / 'inputs/first.mkv').read_bytes()
    vp9 = (fixture / 'inputs/second.mkv').read_bytes()
    assert h264 != vp9
    context = ssl.create_default_context(cafile=ca)
    receipts = {}
    requests = {}

    def exchange(label, method, path, data=None, media="application/json", status=200, tenant="alpha"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode() if data is not None else None
        if label != 'upload':
            requests[label] = data
            (output / 'requests.json.gz').write_bytes(gzip.compress(json.dumps(requests).encode(), mtime=0))
        headers = {"Authorization": "Bearer " + keys[tenant]}
        if body is not None:
            headers["Content-Type"] = media
        with closing(HTTPSConnection("127.0.0.1", port, context=context, timeout=120)) as conn:
            conn.request(method, "/v1" + path, body, headers)
            response = conn.getresponse()
            wire = response.read(4 << 20)
            assert not response.read(1)
            (output / (label + ".wire.gz")).write_bytes(gzip.compress(wire, mtime=0))
            receipts[label] = dict(status=response.status, method=method, path=path, tenant=tenant,
                                   content_type=response.getheader("Content-Type"),
                                   wire_sha256=hashlib.sha256(wire).hexdigest())
            assert response.status == status, (label, response.status, wire[:500])
            return wire

    capability = json.loads(exchange('capabilities', 'GET', '/capabilities'))['file_inputs']['native_video']
    assert capability['containers'] == ['mp4', 'webm', 'mov', 'mkv']
    assert capability['decoder_compiled'] and capability['model_media_enabled']
    boundary = "q4t-video-ocular-history"
    multipart = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                 f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.mkv"\r\n'
                 'Content-Type: video/matroska\r\n\r\n').encode() + vp9 + f'\r\n--{boundary}--\r\n'.encode()
    upload = json.loads(exchange("upload", "POST", "/files", multipart, "multipart/form-data; boundary=" + boundary))
    assert upload["bytes"] == len(vp9) and upload["filename"] == "clip.mkv"
    question = "Inspect the actual video. What is the dominant color at its start and at its end? Return lowercase English colors in start and end."
    colors = ["red", "green", "blue", "yellow", "cyan", "magenta", "black", "white"]
    schema = dict(type="object", properties={k: dict(type="string", enum=colors) for k in ("start", "end")},
                  required=["start", "end"], additionalProperties=False)
    common = dict(model=model, temperature=0, max_output_tokens=128, reasoning=dict(effort="none"), store=True,
                  text=dict(format=dict(type="json_schema", name="video_colors", strict=True, schema=schema)))

    def content(file):
        return [dict(role="user", content=[dict(type="input_file", **file), dict(type="input_text", text=question)])]

    def inline(data):
        return content(dict(filename="clip.mkv", file_data="data:video/x-matroska;base64," + b64encode(data).decode()))

    for label, invalid_source in [('duplicate_number', (fixture / 'variants/duplicate-number.mkv').read_bytes()),
                                  ('disabled_all', (fixture / 'variants/disabled-all.mkv').read_bytes())]:
        invalid = json.loads(exchange(label, "POST", "/responses", dict(common, input=inline(invalid_source)), status=400))
        assert invalid["error"]["code"] == "invalid_file_video", invalid
    counts = {}
    cases = {"h264": inline(h264), "vp9": content(dict(file_id=upload["id"]))}
    for label, parts in cases.items():
        row = json.loads(exchange(label + "_tokens", "POST", "/responses/input_tokens",
                                  dict(model=model, input=parts, reasoning=common["reasoning"], text=common["text"])))
        counts[label] = row["input_tokens"]
        assert counts[label] > 0
    direct = json.loads(exchange("h264_response", "POST", "/responses", dict(common, input=cases["h264"])))
    stream = exchange("vp9_stream", "POST", "/responses", dict(common, input=cases["vp9"],
                      stream=True, stream_options=dict(include_obfuscation=False)))
    events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith(b"data: {")]
    assert events and events[-1]["type"] == "response.completed"
    assert [e["sequence_number"] for e in events] == list(range(len(events)))
    terminal = events[-1]["response"]
    deleted = json.loads(exchange("delete", "DELETE", "/files/" + upload["id"]))
    assert deleted["deleted"] and deleted["id"] == upload["id"]
    exchange("deleted_file", "GET", "/files/" + upload["id"], status=404)
    exchange("foreign", "GET", "/responses/" + terminal["id"], status=404, tenant="beta")
    saved = json.loads(exchange("stored", "GET", "/responses/" + terminal["id"]))
    assert saved["id"] == terminal["id"] and direct["id"] != terminal["id"]
    assert direct["usage"]["input_tokens"] == counts["h264"], (direct["usage"], counts)
    assert terminal["usage"]["input_tokens"] == counts["vp9"], (terminal["usage"], counts)
    answer = dict(start="red", end="blue")
    reverse = dict(start="blue", end="red")
    assert message(direct) == answer and message(terminal) == message(saved) == reverse
    deltas = "".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")
    assert json.loads(deltas) == reverse and saved["usage"] == terminal["usage"]
    assert proc.poll() is None and ingress.poll() is None and get("/readyz")[0] == 200
    assert len(receipts) == 12
    wire = {name: gzip.decompress((output / (name + ".wire.gz")).read_bytes()).decode() for name in receipts}
    (output / "http.json.gz").write_bytes(gzip.compress(json.dumps(wire).encode(), mtime=0))
    return dict(status="PASS", model_pid=proc.pid, ingress_pid=ingress.pid, reverse_answer=reverse,
                requests=receipts, public_requests=len(receipts), generations=2, events=len(events),
                answer=answer, counts=counts, file_id=upload["id"], stored_id=saved["id"],
                h264_sha256=hashlib.sha256(h264).hexdigest(), vp9_sha256=hashlib.sha256(vp9).hexdigest())
