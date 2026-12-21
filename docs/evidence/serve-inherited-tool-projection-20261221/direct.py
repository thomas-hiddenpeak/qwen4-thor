"""Check both local delivery entry points against the same catalog observations."""
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here),str(Path(sys.argv[1])/"tools/serve_responses")]
import stream_client as client
import cases


def read(case):
    request, history, answer = case["request"], case["history"], case["answer"]
    original = json.dumps(case)
    options = dict(request=request, tool_history=history)
    result = []
    for gate in ("claim", "output"):
        try:
            if gate == "claim":
                value = client.response_client_calls(answer, **options)
                assert value == answer["output"][-1:]
            else:
                value = client.response_tool_outputs(answer, {"call_a":case["result"]},
                                                    response_id=answer["id"], **options)
                assert value == [dict(type="function_call_output", call_id="call_a", output=case["result"])]
        except client.ResponseStreamProtocolError as exc:
            assert exc.response_id == answer["id"]
            result.append(str(exc))
        else:
            result.append("accepted")
        assert original == json.dumps(case)
    return result


items = list(cases.fixtures(json.loads(Path(sys.argv[2]).read_bytes())))
python = {c["name"]:read(c) for c in items}
node = json.loads(subprocess.check_output(["node",here/"direct.mjs",sys.argv[1]],
                                         input=json.dumps(items),text=True,timeout=45))
assert python == node
Path(sys.argv[3]).write_text(json.dumps(dict(python=python,node=node)))
