"""Evaluate the application contract and the published Responses request variants."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd()
sys.path[:0] = [str(HERE), str(ROOT)]
from inputs import rows
from tools.serve_protocol.check_contract import Validator, Registry, Resource


def profiles():
    docs = ROOT / "docs"
    app = "serve-application-v1.schema.json"
    original = json.loads((docs / app).read_bytes())
    registry = Registry().with_resource(app, Resource.from_contents(original))
    spec = json.loads((docs / "serve-openapi-v1.json").read_bytes())
    bundled = json.loads((docs / "serve-openapi-bundle-v1.json").read_bytes())
    checks = {}
    for count, endpoint, schema in ((False, "/v1/responses", "response_create"),
                                    (True, "/v1/responses/input_tokens", "input_tokens_request")):
        for beta, selector in ((False, "default"), (True, "responses_multi_agent=v1")):
            node = ("agent_history_" if beta else "") + schema
            variants = dict(application=Validator({"$ref": "#/$defs/" + node, "$defs": original["$defs"]}))
            for name, doc in (("openapi", spec), ("bundle", bundled)):
                media = doc["paths"][endpoint]["post"]["requestBody"]["content"]["application/json"]
                for key, entry in (("combined", media["schema"]),
                                   ("selected", media["x-q4t-selector-schemas"][selector])):
                    variants[name + "_" + key] = Validator(dict(components=doc["components"],
                                                                 allOf=[entry]), registry=registry)
            checks[count, beta] = variants
    return checks


def capture():
    checks = profiles()
    answers = []
    for _, request in rows():
        body = request["body"]
        text = json.dumps(body, ensure_ascii=False)
        validators = checks[request["count"], request["beta"]]
        decisions = {key: check.is_valid(body) for key, check in validators.items()}
        assert json.dumps(body, ensure_ascii=False) == text
        lookup = dict(body, q4t_replay_only=True)
        for key in ("openapi_selected", "bundle_selected"):
            decisions["lookup_" + key] = validators[key].is_valid(lookup)
        answers.append(decisions)
    return answers


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if sys.argv[2:] == ["--review"]:
        from review_cases import rows
    elif sys.argv[2:] == ["--callers"]:
        from caller_cases import rows
    elif sys.argv[2:] == ["--history"]:
        from history_cases import rows
    results = capture()
    out.write_text(json.dumps(results))
    print(len(results), sum(len(r) for r in results))
