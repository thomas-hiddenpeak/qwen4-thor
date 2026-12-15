"""Replay two signed packages' malformed Matroska, saved response, and ownership errors on loopback."""
import argparse
from base64 import b64encode
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from managed_mkv import COLORS, FIXTURE, QUESTION


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sample():
    video = (FIXTURE / "transition-vp9.mkv").read_bytes()
    file_data = "data:video/x-matroska;base64," + b64encode(video.replace(b"matroska", b"unknown!", 1)).decode()
    schema = dict(type="object", properties={k: dict(type="string", enum=COLORS) for k in ("start", "end")},
                  required=["start", "end"], additionalProperties=False)
    body = dict(model="qwen3.8-flash-next", temperature=0, max_output_tokens=128, store=True,
                reasoning=dict(effort="none"), text=dict(format=dict(type="json_schema", name="video_colors",
                                                                     strict=True, schema=schema)),
                input=[dict(role="user", content=[dict(type="input_file", filename="clip.mkv", file_data=file_data),
                                                  dict(type="input_text", text=QUESTION)])])
    audio = (FIXTURE.parents[2] / "tests/fixtures/file_video/audio-only.mkv").read_bytes()
    audio_body = json.loads(json.dumps(body))
    audio_body["input"][0]["content"][0]["file_data"] = "data:video/matroska;base64," + b64encode(audio).decode()
    bodies_by_case = dict(foreign_type=body, audio_only=audio_body)
    result = {}
    with tarfile.open(HERE / "managed.http.tar.gz") as raw:
        for role in ("primary", "fallback"):
            folder = role + "/client/video/"
            receipt = json.load(raw.extractfile(folder + "video.json"))
            bodies = json.loads(gzip.decompress(raw.extractfile(folder + "http.json.gz").read()))
            assert receipt["source_sha256"] == sha(video)
            for key in ("foreign_type", "audio_only", "stored", "foreign"):
                assert receipt["requests"][key]["sha256"] == sha(bodies[key].encode())
            result[role] = dict(response=receipt["response"], receipt=receipt, bodies=bodies)
    return bodies_by_case, result


def expected(role):
    receipt = role["receipt"]
    result = dict(stored=dict(id=receipt["response"], colors=receipt["answer"], input_tokens=receipt["input_tokens"]))
    for key, cls in (("foreign_type", "BadRequestError"), ("audio_only", "BadRequestError"), ("foreign", "NotFoundError")):
        fields = json.loads(role["bodies"][key])["error"]
        result[key] = dict(status=receipt["requests"][key]["status"], exception=cls, code=fields["code"],
                           param=fields["param"], type=fields["type"])
    return result


def capture(plan):
    body, original = sample()
    calls = []

    class Service(BaseHTTPRequestHandler):
        def reply(self):
            tenant = self.headers.get("Authorization")
            try:
                _, role, version, suffix = self.path.split("/", 3)
                assert version == "v1" and role in original
                row = original[role]
                if self.command == "POST":
                    assert suffix == "responses" and tenant == "Bearer owner"
                    size = int(self.headers["Content-Length"])
                    assert 0 < size < 1048576
                    request = json.loads(self.rfile.read(size))
                    key, = [label for label, source in body.items() if request == source]
                else:
                    assert tenant in ("Bearer owner", "Bearer foreign")
                    assert suffix == "responses/" + row["response"]
                    key = "stored" if tenant == "Bearer owner" else "foreign"
                receipt = row["receipt"]["requests"][key]
                assert self.command == receipt["method"] and receipt["path"] == "/" + suffix
                status = receipt["status"]
                data = row["bodies"][key].encode()
                calls.append([role, key])
            except (KeyError, ValueError, AssertionError):
                status, data = 422, b'{"error":{"message":"unexpected replay request"}}'
                calls.append(["invalid", self.command])
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_GET = reply

        def log_message(self, *args):
            pass

    result = {}
    env = dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    with ThreadingHTTPServer(("127.0.0.1", 0), Service) as srv:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            cases = {role: dict(url=f"http://127.0.0.1:{srv.server_port}/{role}/v1", id=row["response"], body=body)
                     for role, row in original.items()}
            for name, where in sorted(plan["sdks"].items()):
                commands = ([where, "-IBWignore", HERE / "mkv_error_sdk.py"] if name.startswith("python-")
                            else [plan["node"], HERE / "mkv_error_sdk.mjs", where])
                offset = len(calls)
                run = subprocess.check_output(commands, input=json.dumps(cases), text=True, env=env, timeout=60)
                result[name] = dict(json.loads(run), requests=calls[offset:])
        finally:
            srv.shutdown()
            thread.join()
    return result


def verify(result):
    _, original = sample()
    assert set(result) == {family + "-" + version for family, versions in
                           (("node", ("6.34.0", "7.47.0")), ("python", ("2.8.1", "2.33.0", "3.42.1", "3.55.1")))
                           for version in versions}
    for name, row in result.items():
        assert row["version"] == name.split("-", 1)[1] and set(row["roles"]) == set(original)
        paths = []
        for role, fixture in original.items():
            modes = ("sync", "asynchronous") if name.startswith("python-") else ("node",)
            assert set(row["roles"][role]) == set(modes)
            for mode in modes:
                assert row["roles"][role][mode] == expected(fixture), (name, role, mode, row["roles"][role][mode])
                paths += [[role, key] for key in ("foreign_type", "audio_only", "stored", "foreign")]
        assert row["requests"] == paths
    assert sum(len(row["requests"]) for row in result.values()) == 80


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-plan", type=Path)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    if args.write and not args.sdk_plan:
        parser.error("--write requires --sdk-plan")
    output = capture(read(args.sdk_plan)) if args.sdk_plan else read(HERE / "mkv-error-sdks.json")
    verify(output)
    if args.write:
        with args.write.open("x") as target:
            json.dump(output, target, indent=2)
            target.write("\n")
    print("Verified 80 SDK requests, original 400/404 fields, owner readback, and no automatic repeats.")
