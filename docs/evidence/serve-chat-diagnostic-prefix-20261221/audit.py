"""Check project-log framing separately from raw, possibly buffered payloads."""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedChat, lookup

rec = RecordedChat()
role = (rec.wire["tool-first"].split("\r\n\r\n")[0] + "\r\n\r\n").encode()
diag = b'data: {"error":{"message":"busy","type":"server_error","code":"temporary","param":null}}\r\n\r\n'
done = b"data: [DONE]\r\n\r\n"
body = json.loads(rec.requests["tool-first"]["body"])


def project(version, tail):
    with tempfile.TemporaryDirectory(dir=ROOT / ".q4t-work") as folder:
        root = Path(folder)
        intent = dict(version="chat-release-v" + str(version), call={"body": body})
        log = lookup._ChatEvents(root, intent)
        log.create()
        for frame in (role, diag, *tail):
            log.record(frame)
        before = log.path.read_bytes()
        try:
            prefix = lookup._ChatEvents(root, intent).prepare(body, start=False)
            lookup.chat_client._received_stream(prefix, body, None)
        except lookup.chat_client.ProtocolError:
            outcome = "invalid"
        else:
            outcome = "allow"
        assert before == log.path.read_bytes()
        return outcome


def observed():
    result = {}
    for version in (2, 3, 4):
        for key, tail in (("valid", []), ("twice", [diag]), ("end", [done])):
            result[str(version) + "-" + key] = project(version, tail)
    for key, suffix in (("malformed", b": \xff\r\n\r\n"), ("truncated", b": \xe4\xb8\r\n\r\n"),
                        ("valid", ": 读\r\n\r\n".encode())):
        try:
            lookup.chat_client._received_stream(role + diag + suffix, body, None)
        except lookup.chat_client.ProtocolError:
            result["utf8-" + key] = "invalid"
        else:
            result["utf8-" + key] = "allow"
    return result


if __name__ == "__main__":
    assert __debug__ and len(sys.argv) == 1
    print(json.dumps(observed(), indent=2))
