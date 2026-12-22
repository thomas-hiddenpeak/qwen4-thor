"""Audit saved outcomes offline without opening any journal or dispatching tools."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEVICE = dict(arch="aarch64", model="NVIDIA Jetson AGX Thor Developer Kit")
INVALID = "RECORDS_INVALID"


def expected():
    plain = dict(active="ACTIVE_RUN", old=INVALID, state=INVALID)
    pending = dict(plain, old="TOOLS_PENDING", state="TOOLS_PENDING",
                   requests=1, attempted_tool_calls=0, completed_tool_calls=0)
    ready = dict(pending, old=INVALID, state="READY_TO_REQUEST", rejected_tool_calls=1)
    unknown = dict(ready, requests=2, state="TOOL_OUTCOME_UNKNOWN", attempted_tool_calls=1)
    done = dict(unknown, requests=3, state="COMPLETED", completed_tool_calls=1, revision=762)
    cases = {}
    for mode in ("json", "sse"):
        for arguments in ("valid", "bad"):
            cuts = {"before": pending if arguments == "valid" else plain,
                    "link-before": plain, "link-after": plain,
                    "published": ready, "history": ready, "unmarked": plain,
                    "unknown": unknown, "wrong-type": plain, "complete": done}
            if mode == "sse":
                cuts["truncated"] = plain
            for cut, fields in cuts.items():
                cases[f"{mode}-{arguments}-{cut}"] = fields
    return cases


if __name__ == "__main__":
    results = json.loads((BASE / "outcomes.json").read_bytes())
    assert DEVICE == json.loads((BASE / "device.json").read_bytes()) == results["device"]
    assert results["old_reader"] == "e0b7f547d8f7c7e666c0aeae2178108921d7398824ddf5c45779cddc3cac0da7"
    assert len(results["cases"]) == 38
    assert json.dumps(expected(), sort_keys=True) == json.dumps(results["cases"], sort_keys=True)
    print("38 locked writers interrupted, 8 resumable, 4 unknown outcomes, 4 typed answers")
