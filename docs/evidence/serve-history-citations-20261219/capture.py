"""Capture request validators and the bundled contract on the same input rows."""
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.check_contract import Validator, load_validators

HERE = Path(__file__).resolve().parent
cases = runpy.run_path(HERE.parent / "serve-history-text-metadata-20261217/cases.py")["cases"]
bundle = json.loads((ROOT / "docs/serve-openapi-bundle-v1.json").read_bytes())
routes = load_validators()


def result(reader, body):
    error = next(reader.iter_errors(body), None)
    if not error:
        return "ok"
    stack = [error]
    while stack:
        current = stack.pop()
        if current.validator == "x-q4t-history-citations":
            return list(current.absolute_path)
        stack.extend(current.context)
    return "shape"


for key, path in (("responses", "/v1/responses"), ("input_tokens", "/v1/responses/input_tokens"),
                  ("response_compact", "/v1/responses/compact"),
                  ("conversation_create", "/v1/conversations"),
                  ("conversation_items_create", "/v1/conversations/{conversation_id}/items")):
    schema = bundle["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
    bundled = Validator(dict(components=bundle["components"], **schema))
    for row in cases():
        items = row["items"]
        body = dict(items=items) if key.startswith("conversation") else dict(
            input=items, model="qwen3.8-flash-next")
        print(json.dumps([key, row["case"], result(routes[key], body), result(bundled, body)]))
