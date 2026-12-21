"""Independently check each terminal without the trailing service error."""
import json
from pathlib import Path
import sys

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
from matrix import FAULTS, sample, lookup


def control(beta, structured, kind):
    f = sample(beta, structured, kind)
    config = f["settings"]
    intent = lookup._response_intent(
        "a" * 64, config["model"], config["record"], config["sha256"], f["answer"]["metadata"]["job"])
    if structured:
        intent["call"]["body"]["tools"][0]["output_schema"] = lookup._release_schema()
        intent["answer_format"] = "json_schema"
    binding = dict(response_id=f["call"]["id"], call_id=f["call"]["output"][0]["call_id"])
    body = lookup._answer(intent, binding, dict(publication_revision=794 if structured else 792))["body"]
    terminal = lookup._terminal(body, None, retrieve=False)
    assert f["events"][-1]["type"] == "error"
    for event in f["events"][:-1]:
        terminal.accept(lookup.responses._recovery_event(event, body, terminal.response_id))
    try:
        value = lookup.responses._recovered(terminal.finish(), body, terminal.response_id)
    except lookup.responses.ResponseStreamProtocolError as failure:
        return dict(error=str(failure))
    return dict(status=value["status"], phase=value["output"][0].get("phase"))


if __name__ == "__main__":
    print(json.dumps({route + "/" + fmt: {k: control(route == "beta", fmt == "json", k) for k in FAULTS}
                      for route in ("ordinary", "beta") for fmt in ("text", "json")}, indent=2))
