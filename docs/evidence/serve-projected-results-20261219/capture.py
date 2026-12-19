"""Compare request-only checks with the retained-record preflight."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from cases import cases
from tools.serve_protocol.check_contract import load_validators, ValidationError
from tools.serve_protocol import response_tools

page = json.loads(Path(sys.argv[1]).read_bytes())["pages"]["input"]["value"]
a, b, x, y = data = page["data"]
validators = load_validators()
for key in ("responses", "input_tokens", "response_compact",
            "conversation_create", "conversation_items_create"):
    checks = {}
    for name, batch in cases(data):
        body = dict(items=batch) if key.startswith("conversation") else dict(model="cpu", input=batch)
        before = json.dumps([body, data])
        try:
            if sys.argv[2] == "bare":
                validators[key].validate(body)
                accepted = True
            else:
                accepted = response_tools.validate_stored_request(
                    validators[key], body, outputs=[x, y], history=[], bindings=[(a, None), (b, None)])
            checks[name] = "ok" if accepted else "unresolved"
        except ValidationError as error:
            checks[name] = ["reject", list(error.absolute_path)]
        assert json.dumps([body, data]) == before
    print(json.dumps([key, checks]))
