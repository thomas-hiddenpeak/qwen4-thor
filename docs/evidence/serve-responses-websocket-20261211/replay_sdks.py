"""Replay committed SDK dumps on loopback. Classify helper availability independently."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import threading

EVIDENCE = Path(__file__).resolve().parent
ARCHIVE = EVIDENCE / 'sdk-events.tar.gz'
SDK_VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                'node-6.34.0', 'node-7.47.0'}


def item_fields(item):
    result = {key: item[key] for key in ("type", "id", "name", "call_id", "arguments", "role", "status")
              if item.get(key) is not None}
    if "content" in item:
        result["content"] = [(part["type"], part.get("text")) for part in item["content"]]
    return result


def event_fields(event):
    keys = ("type", "stream_id", "sequence_number", "required_input", "steer", "reason", "delta",
            "arguments", "text", "item_id", "output_index", "content_index")
    result = {key: event[key] for key in keys if event.get(key) is not None}
    if event.get("item"):
        result["item"] = item_fields(event["item"])
    if event.get("part"):
        result["part"] = [event["part"]["type"], event["part"].get("text")]
    if event.get("response"):
        response = event["response"]
        result.update({key: response[key] for key in ("id", "previous_response_id", "status")
                       if response.get(key) is not None})
        result["output"] = [item_fields(item) for item in response["output"]]
        if response.get("usage"):
            result["usage"] = [response["usage"][key] for key in
                               ("input_tokens", "output_tokens", "total_tokens")]
    return result


def send_recordings(connection, recorded, answer, commands):
    def receive(kind):
        command = json.loads(connection.recv(timeout=8))
        assert command["type"] == kind
        commands.append(kind)
        return command

    assert connection.request.path == "/v1/responses"
    assert connection.request.headers["authorization"] == "Bearer fixture"
    for frames in recorded:
        lane = frames[0]["stream_id"]
        parent = frames[0]["response"]["id"]
        assert receive("response.create")["stream_id"] == lane
        for index, event in enumerate(frames):
            connection.send(json.dumps(event))
            if index == 0 and lane == "release-tool":
                steer = receive("response.steer")
                assert steer["previous_response_id"] == parent
                assert steer["input"] == "Return the supplied record."
            if event["type"] == "response.steer.pending":
                filled = receive("response.create")
                assert filled["previous_response_id"] == parent and filled["stream_id"] == lane
                assert filled["input"] == [dict(type="function_call_output",
                                                call_id=event["required_input"][0]["call_id"],
                                                output=answer)]


def replay(sdk, binary, recorded, path, plan, extras, answer):
    from websockets.sync.server import serve

    commands = []
    errors = []

    def handler(connection):
        try:
            send_recordings(connection, recorded, answer, commands)
        except Exception as error:
            errors.append(repr(error))

    env = dict(os.environ, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    if extras:
        env["PYTHONPATH"] = str(extras.resolve())
    env["NODE_PATH"] = str(Path(plan["sdks"]["node-7.47.0"]).parent)
    with serve(handler, "127.0.0.1", 0, open_timeout=3, close_timeout=2) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cases = [dict(lane=frames[0]["stream_id"], count=len(frames),
                      steer=frames[0]["stream_id"] == "release-tool") for frames in recorded]
        config = dict(base=f"http://127.0.0.1:{server.socket.getsockname()[1]}/v1",
                      answer=answer, cases=cases)
        if sdk.startswith("python"):
            command = [binary, "-B", EVIDENCE / "sdk_peer.py"]
        else:
            command = [plan["node"], EVIDENCE / "sdk_peer.mjs"]
            config["sdk"] = binary
        try:
            run = subprocess.run(command, input=json.dumps(config), capture_output=True,
                                 text=True, timeout=35, cwd=EVIDENCE, env=env)
        finally:
            server.shutdown()
            thread.join(3)
    (path / "stderr.log").write_text(run.stderr)
    if run.returncode or errors:
        raise ValueError(f"{sdk} exit {run.returncode}, peer errors {errors}")
    data = json.loads(run.stdout)
    assert sdk == sdk.split("-")[0] + "-" + data["version"]
    if not data["transport"]:
        assert not commands and not data["events"] and sdk == "python-2.8.1"
        return dict(transport=False, fixture_connections=0, helper="absent", events=0)

    assert commands == ["response.create", "response.steer", "response.create", "response.create"]
    expected = [event_fields(event) for frames in recorded for event in frames]
    assert [event_fields(event) for event in data["events"]] == expected
    raw = json.dumps(data["events"], ensure_ascii=False, separators=(",", ":")).encode()
    (path / "observed.json").write_bytes(raw)
    return dict(transport=True, fixture_connections=1, commands=len(commands), events=len(expected),
                required_call_id_preserved=True, release_answer=answer, warm_output_tokens=0,
                send="typed steer" if data.get("typed_steer") else "official generic send",
                observed_sha256=hashlib.sha256(raw).hexdigest())


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python-extras', type=Path, help='optional directory containing websockets 15')
    args = parser.parse_args()
    if not __debug__:
        parser.error('SDK observations require assertions')
    if args.python_extras:
        sys.path.insert(0, str(args.python_extras.resolve()))
    plan = json.loads(args.sdk_plan.read_bytes())
    if set(plan['sdks']) != SDK_VERSIONS:
        parser.error('provide all six reference SDK installations')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    receipt = json.loads((EVIDENCE/'managed-pair.json').read_bytes())
    results = {}
    failures = {}
    with tarfile.open(ARCHIVE, 'r:gz') as tar:
        for role in ('primary', 'fallback'):
            recorded = []
            for language in ('python', 'node'):
                data = tar.extractfile(f'managed/{role}/{language}.json').read()
                assert hashlib.sha256(data).hexdigest() == receipt['sealed_packages'][role][language+'_wire_sha256']
                recorded.append(json.loads(data))
            for sdk, binary in plan['sdks'].items():
                case = output / (sdk+'-'+role)
                case.mkdir()
                try:
                    row = replay(sdk, binary, recorded, case, plan, args.python_extras, str(receipt['revision']))
                    results.setdefault(sdk, {})[role] = row
                except Exception as error:
                    failures[sdk+'/'+role] = str(error)
    report = dict(scope='Loopback replay of original managed SDK events.', model_starts=0,
                  source_archive_sha256=hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
                  results=results, failures=failures)
    (output/'sdk-matrix.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'{len(results)} SDK versions, {len(failures)} failed cases')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
