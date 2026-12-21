"""Check standard, beta and bundled request contracts without executing tools."""
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.check_contract import Validator, load_validators


def validators():
    app = "serve-application-v1.schema.json"
    schemas = json.loads((ROOT / "docs" / app).read_bytes())
    bundle = json.loads((ROOT / "docs/serve-openapi-bundle-v1.json").read_bytes())
    standard = load_validators()
    for key, body in (("responses", "response_create"), ("input_tokens", "input_tokens_request")):
        yield key, standard[key]
        for mode in ("", "agent_history_"):
            name = mode + body
            yield name, Validator({"$defs": schemas["$defs"], "$ref": "#/$defs/" + name})
            yield "bundle/" + name, Validator({
                "components": bundle["components"],
                "$ref": "#/components/schemas/" + app + "/$defs/" + name})


if __name__ == "__main__":
    assert __debug__
    sample = "review_cases.py" if sys.argv[1:] == ["--review"] else "cases.py"
    samples = list(runpy.run_path(str(HERE / sample))["cases"]())
    checks = {}
    for channel, check in validators():
        results = {}
        for name, _, obj in samples:
            saved = json.dumps(obj)
            results[name] = check.is_valid(obj)
            assert saved == json.dumps(obj)
        checks[channel] = results
    print(json.dumps(checks, indent=2))
