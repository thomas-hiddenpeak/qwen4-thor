"""A projected failure can omit output before there are any message events."""
import asyncio
import json
from pathlib import Path
import sys

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path.cwd())]
import matrix

sample = matrix.sample


def short(beta, structured, kind):
    f = sample(beta, structured, "incomplete" if kind.endswith("-incomplete") else "failed")
    frames = f["events"]
    response = frames[-2]["response"]
    if kind == "verified-partial-incomplete":
        frames[-3]["item"]["status"] = "incomplete"
        response["output"][0]["status"] = "incomplete"
        return f
    if kind.startswith("extra-"):
        response["output"].append(None)
        return f
    if kind.startswith("diagnostic-"):
        for key in ("error", "incomplete_details", "created_at", "completed_at"):
            response.pop(key, None)
        response["output"] = []
    elif kind == "bad-item":
        response["output"] = [dict(type="message")]
    elif kind == "partial-incomplete":
        response["output"][0].update(status="incomplete")
    elif kind == "missing":
        del response["output"]
    else:
        response["output"] = None if kind == "null" else []
    f["events"] = [*frames[:2], dict(frames[-2], sequence_number=2),
                   dict(frames[-1], sequence_number=3)]
    return f


async def exercise(node):
    matrix.sample = short
    groups = {}
    for beta in (False, True):
        for node_first in (False, True):
            key = ("node" if node_first else "python") + ("/beta" if beta else "/ordinary")
            kinds = (("extra-failed", "extra-incomplete", "bad-item", "diagnostic-failed",
                      "diagnostic-incomplete", "partial-incomplete") if "--more" in sys.argv
                     else ("missing", "null", "empty"))
            if "--partial" in sys.argv:
                kinds = ("verified-partial-incomplete",)
            for kind in kinds:
                try:
                    trace = await matrix.pair(node, beta, beta, beta, kind, node_first)
                except KeyError as error:
                    assert error.args == ("output",)
                    trace = dict(uncategorized="KeyError(output)")
                groups[key + "/" + kind] = trace
    print(json.dumps(groups, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(exercise(sys.argv[1]))
