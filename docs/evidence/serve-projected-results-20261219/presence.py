"""Audit field presence on the saved call independently of the result's target."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from cases import initial


def samples():
    for tag, field in (("caller", dict(caller=dict(type="direct"))),
                       ("null", dict(caller=None)), ("async", {"async": False})):
        yield "add_" + tag, {}, field
        yield "drop_" + tag, field, {}
    yield "default", dict(status="completed"), {}
    yield "reference", dict(caller=dict(type="direct")), None


def request(source, patch):
    a, b, x, y = source
    call = dict(id=a["id"]) if patch is None else dict(initial()[0], **patch)
    outputs = [{k: v for k, v in r.items() if k != "call_id"} for r in (x, y)]
    return [call, b, *outputs]


def native(binary):
    observations = {}
    with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
        with subprocess.Popen([binary, Path(temp)/"data"], stdin=-1, stdout=-1, text=True) as proc:
            def invoke(op, items):
                print(json.dumps(dict(op=op, scope="client:" + tag, body=dict(model="cpu", input=items))),
                      file=proc.stdin, flush=True)
                return json.loads(proc.stdout.readline())

            for tag, prior, patch in samples():
                seed = initial()
                seed[0].update(prior)
                page = invoke("page", seed)
                assert page["status"] == 200, (tag, page)
                body = request(page["value"]["data"], patch)
                observations[tag] = [page, invoke("prepare", body), invoke("count", body)]
            proc.stdin.close()
            assert proc.wait(timeout=8) == 0
    return observations


def inspect(records):
    from tools.serve_protocol.check_contract import load_validators, ValidationError
    from tools.serve_protocol.response_tools import validate_stored_request

    routes = load_validators()
    checks = {}
    for tag, _, patch in samples():
        data = records[tag][0]["value"]["data"]
        rows = request(data, patch)
        checks[tag] = {}
        for key in ("responses", "input_tokens", "response_compact",
                    "conversation_create", "conversation_items_create"):
            body = dict(items=rows) if key.startswith("conversation") else dict(input=rows, model="cpu")
            before = json.dumps([data, body])
            try:
                result = validate_stored_request(routes[key], body, outputs=data[2:], history=[],
                                                 bindings=[(r, None) for r in data[:2]])
            except ValidationError as error:
                result = list(error.absolute_path)
            assert json.dumps([data, body]) == before
            checks[tag][key] = result
    return checks


if __name__ == "__main__":
    path = Path(sys.argv[2]).resolve()
    print(json.dumps(native(path) if sys.argv[1] == "native" else inspect(json.loads(path.read_bytes()))))
