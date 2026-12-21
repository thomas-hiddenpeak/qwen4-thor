"""Exercise explicit beta configuration on Responses creation only."""
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent


def cases():
    for on in (True, False):
        for name, expected, request in runpy.run_path(str(HERE / "cases.py"))["cases"]():
            yield f"{on}/{name}", expected, dict(request, multi_agent={"enabled": on})
        for name, choice, expected in (("required", "required", on),
                                       ("auto", "auto", True), ("none", "none", True)):
            yield f"{on}/{name}", expected, dict(
                input="read", tools=[], tool_choice=choice, multi_agent={"enabled": on})


if __name__ == "__main__":
    replay = runpy.run_path(str(HERE / "replay.py"))
    checks = {}
    for key, validator in replay["validators"]():
        if key.endswith("agent_history_response_create"):
            checks[key] = {name: validator.is_valid(body) for name, _, body in cases()}
    print(json.dumps(checks, indent=2))
