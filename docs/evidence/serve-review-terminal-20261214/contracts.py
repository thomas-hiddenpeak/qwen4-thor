"""Check response shapes independently of request policy and temporal order."""
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator as Validator

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import cases


def check(folder):
    spec = json.loads((folder / "serve-openapi-bundle-v1.json").read_bytes())
    transport = json.loads((folder / "serve-transport-v1.schema.json").read_bytes())
    post = spec["paths"]["/v1/chat/completions"]["post"]
    get = spec["paths"]["/v1/chat/completions/{completion_id}"]["get"]

    def route(method, mime):
        root = method["responses"]["200"]["content"][mime]["schema"]
        return Validator(dict(root, components=spec["components"]))

    def local(key):
        return Validator({"$defs": transport["$defs"], "$ref": "#/$defs/" + key})

    complete = (local("completion"), route(post, "application/json"), route(get, "application/json"))
    stream = (local("chunk"), route(post, "text/event-stream"))
    passed, checked = {}, 0
    for name, row in cases().items():
        if row["body"].get("stream"):
            events = [json.loads(x[6:]) for x in row["wire"].splitlines() if x.startswith("data: {")]
            readers = stream
        else:
            events, readers = [json.loads(row["wire"])], complete
        decisions = [[reader.is_valid(event) for reader in readers] for event in events]
        assert all(len(set(result)) == 1 for result in decisions), name
        checked += len(events) * len(readers)
        passed[name] = all(item[0] for item in decisions)
        assert passed[name] or not row["valid"], name
    return {"passed": passed, "checked": checked}


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
