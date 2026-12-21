"""Replay the two native captures locally. No requests or desktop actions."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROOF = HERE.parent / "serve-native-computer-20261221"


def load(name):
    data = json.loads(gzip.decompress((PROOF / name).read_bytes()))
    return {row["name"]: row for row in data["requests"]}


def cases():
    records = load("thor.json.gz")
    for label, names in [("modern", ["modern-answer", "wrong-owner"]),
                         ("preview", ["preview-answer"]), ("review", ["missing", "mismatched"])]:
        first = records[label]
        call, = first["response"]["output"]
        assert call["type"] == "computer_call"
        for name in names:
            follow = records[name]
            request = follow["request"]
            assert request["previous_response_id"] == first["response"]["id"]
            parent = dict(input=request["input"], previous_response_id=request["previous_response_id"])
            inline = dict(input=[call, *request["input"]])
            yield name, "parent", follow["status"], parent, None
            yield name, "visible", follow["status"], inline, None
            yield name, "history", follow["status"], parent, [call]

    revision = load("revised-thor.json.gz")
    for name in ("direct", "direct-public", "allowed", "allowed-public", "card-count"):
        capture = revision[name]
        yield name, "visible", capture["status"], capture["request"], None


def collect():
    sys.path.insert(0, str(ROOT))
    from jsonschema import ValidationError
    from tools.serve_protocol.check_contract import load_validators
    from tools.serve_protocol.response_tools import validate_stored_results
    routes = load_validators()
    result = []
    for name, mode, status, request, history in cases():
        original = json.dumps([request, history])
        for surface in ("responses", "input_tokens"):
            try:
                routes[surface].validate(request)
                if mode == "history":
                    assert validate_stored_results(request, history=history)
            except ValidationError:
                valid = False
            else:
                valid = True
            assert original == json.dumps([request, history])
            result.append(dict(case=name, mode=mode, surface=surface, status=status, valid=valid))
    return result


if __name__ == "__main__":
    assert __debug__
    print(json.dumps(collect(), indent=2))
