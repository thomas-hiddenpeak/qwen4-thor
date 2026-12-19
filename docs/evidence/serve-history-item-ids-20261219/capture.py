"""Evaluate the two local documents, including both branches of the application input."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from cases import agents, batches
from tools.serve_protocol.check_contract import load_validators, Validator

routes = load_validators()
docs = HERE.parents[2] / "docs"
defs = json.loads((docs / "serve-application-v1.schema.json").read_bytes())["$defs"]
bundle = json.loads((docs / "serve-openapi-bundle-v1.json").read_bytes())


def inspect(reader, body):
    error = next(reader.iter_errors(body), None)
    if error is None:
        return "ok"
    pending = [error]
    while pending:
        issue = pending.pop()
        if issue.validator == "x-q4t-history-item-ids":
            return list(issue.absolute_path)
        pending.extend(issue.context)
    return "reject"


for key, path in (("responses", "/v1/responses"), ("input_tokens", "/v1/responses/input_tokens"),
                  ("response_compact", "/v1/responses/compact"),
                  ("conversation_create", "/v1/conversations"),
                  ("conversation_items_create", "/v1/conversations/{conversation_id}/items")):
    schema = bundle["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
    bundled = Validator(dict(components=bundle["components"], **schema))
    conversation = key.startswith("conversation")
    source = dict(batches())
    if not conversation:
        source.update({"agent_" + name: [item] for name, item in agents()})
    for name, items in source.items():
        body = dict(items=items) if conversation else dict(input=items, model="qwen3.8-flash-next")
        print(json.dumps([key, name, inspect(routes[key], body), inspect(bundled, body)]))

output = Validator({"$defs": defs, "$ref": "#/$defs/agent_output_message"})
for name, item in agents():
    print(json.dumps(["http_output", "agent_" + name, inspect(output, item)]))
