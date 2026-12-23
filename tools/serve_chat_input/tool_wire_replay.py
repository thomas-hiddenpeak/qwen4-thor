"""Replay recorded Thor Chat exchanges through the six pinned SDK installations."""

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def exchanges(directory, proof):
    requests = []
    calls = read(directory / "sdk.json")["calls"]
    for index, (wire, call) in enumerate(zip(proof["exchanges"], calls, strict=True), 1):
        body = (directory / f"exchange-{index}.request.json").read_bytes()
        response = (directory / f"exchange-{index}.wire").read_bytes()
        assert sha(body) == wire["request_sha256"] == call["request_sha256"]
        assert sha(response) == wire["response_sha256"] == call["response_sha256"]
        assert wire["request_id"] == call["trace"]
        requests.append({
            "body": json.loads(body),
            "response": response,
            "trace": wire["request_id"],
            "status": call["status"],
            "content_type": call["content_type"],
        })
    assert len(requests) == 9
    return requests


class ReplayPeer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        try:
            assert self.path == "/v1/chat/completions"
            assert self.client_address[0] == "127.0.0.1"
            recorded = server.exchanges[len(server.seen)]
            size = int(self.headers["Content-Length"])
            assert 1 <= size <= 256 * 1024
            body = self.rfile.read(size)
            assert len(body) == size and json.loads(body) == recorded["body"]
        except (AssertionError, IndexError, KeyError, TypeError, ValueError) as error:
            server.failures.append(type(error).__name__)
            self.send_error(500, "Recorded request mismatch")
            return

        response = recorded["response"]
        server.seen.append({
            "status": recorded["status"],
            "trace": recorded["trace"],
            "wire_sha256": sha(response),
            "sdk_request_sha256": sha(body),
        })
        self.send_response(recorded["status"])
        self.send_header("Content-Type", recorded["content_type"])
        self.send_header("Content-Length", str(len(response)))
        self.send_header("x-request-id", recorded["trace"])
        self.end_headers()
        self.wfile.write(response)


def replay_client(sdk, executable, node, server, proof, document, output):
    scripts = Path(__file__).resolve().parent
    language, version = sdk.split("-", 1)
    if language == "python":
        command = [executable, "-IB", str(scripts / "tool_wire_replay_sdk.py")]
    elif language == "node":
        command = [node, str(scripts / "tool_wire_replay_sdk.mjs"), executable]
    else:
        raise ValueError(f"Unexpected SDK {sdk}")

    inputs = {
        "base": f"http://127.0.0.1:{server.server_port}/v1",
        "version": version,
        "params": proof["parameter_paths"],
        "requests": [row["body"] for row in server.exchanges],
        "document": str(document),
        "document_sha256": proof["document_sha256"],
    }
    server.seen = []
    server.failures = []
    with (output / f"{sdk}.stderr").open("xb") as log:
        run = subprocess.run(
            command,
            input=json.dumps(inputs).encode(),
            env={**os.environ, "NO_PROXY": "*", "CUDA_VISIBLE_DEVICES": ""},
            stdout=subprocess.PIPE,
            stderr=log,
            timeout=45,
        )
    transport = {"seen": server.seen, "failures": server.failures}
    trace = output / f"{sdk}-transport.json"
    trace.write_text(json.dumps(transport, indent=2) + "\n")
    run.check_returncode()
    actual = json.loads(run.stdout)
    assert actual["sdk"] == sdk and not server.failures
    rows = actual["results"]
    assert [row["status"] for row in rows] == [400] * 6 + [200] * 3
    assert [row["param"] for row in rows[:6]] == proof["parameter_paths"]
    assert all(
        row["exception"] == "BadRequestError" and row["code"] == "invalid_request"
        for row in rows[:6]
    )
    for observed, expected in zip(server.seen, proof["exchanges"], strict=True):
        assert observed["trace"] == expected["request_id"]
        assert observed["wire_sha256"] == expected["response_sha256"]
    assert rows[6]["tool"] == proof["tool_name"]
    assert rows[7]["output"] == proof["streamed_output"]
    assert rows[8]["independent_chat"] == "42"
    (output / f"{sdk}.json").write_bytes(run.stdout)
    return {
        "result_sha256": sha(run.stdout),
        "transport_sha256": sha(trace.read_bytes()),
        "finish": rows[7]["finish"],
        "output": rows[7]["output"],
        "tokens": rows[7]["tokens"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("case", "public", "document", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    plan = read(args.case / "plan.json")
    proof = read(args.case / "wire-verified.json")
    original = read(args.public)
    assert original["official_calls"] == 9 and original["tested_candidate"] == plan["engine"]
    assert original["project_receipt_sha256"] == sha(args.document.read_bytes())
    assert original["wire"] == proof
    manifest = Path(plan["sdk"])
    assert sha(manifest.read_bytes()) == plan["sdk_sha256"]
    installations = read(manifest)
    for name, checksum in installations["sdk_files"].items():
        assert sha(Path(name).read_bytes()) == checksum
    args.output.mkdir(mode=0o700, exist_ok=False)
    clients = {}
    with HTTPServer(("127.0.0.1", 0), ReplayPeer) as server:
        server.exchanges = exchanges(args.case, proof)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for sdk, path in installations["sdks"].items():
                clients[sdk] = replay_client(
                    sdk, path, installations["sdk_node"], server,
                    proof, args.document.resolve(), args.output,
                )
        finally:
            server.shutdown()
            worker.join()
    assert len(clients) == 6
    scripts = Path(__file__).resolve().parent
    sources = [Path(__file__).name, "tool_wire_replay_sdk.py", "tool_wire_replay_sdk.mjs"]
    summary = {
        "status": "VERIFIED_OFFICIAL_CHAT_SDK_WIRE_REPLAY",
        "source": "recorded primary native TLS responses",
        "sdk_versions": list(clients),
        "live_source_requests": original["official_calls"],
        "live_sdk": original["sdk"],
        "replayed_requests": len(clients) * len(proof["statuses"]),
        "typed_bad_requests": len(clients) * len(proof["parameter_paths"]),
        "tool_calls": len(clients),
        "structured_streams": len(clients),
        "independent_chats": len(clients),
        "model_starts": 0,
        "source_engine": plan["engine"],
        "document_sha256": plan["document"],
        "source_wire": sha((args.case / "wire-verified.json").read_bytes()),
        "actors": {name: sha((scripts / name).read_bytes()) for name in sources},
        "per_sdk": clients,
    }
    (args.output / "result.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Verified all nine recorded Chat exchanges with each of six official SDKs.")


if __name__ == "__main__":
    main()
