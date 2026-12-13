"""Inspect on-disk tool journals after killing only this fixture's writer."""
import argparse
from dataclasses import asdict
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools/examples"))
import chat_client as chat
from tool_recovery import journal_lock, save_receipt

RELEASE = ROOT / "docs/evidence/serve-chatkit-workflow-browser-20261208/issued.json"
CAPS = ROOT / "docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json"
MINIMUM = "722.0000000000000000000000000001"
STATES = {"plan": "TOOLS_PENDING", "started": "TOOL_OUTCOME_UNKNOWN", "result": "READY_TO_REQUEST"}


def write_until(directory, stage):
    def save(suffix, value):
        save_receipt(directory / ("round-00-" + suffix + ".json"), value)

    history = [dict(role="user", content="Check the publication revision against my exact threshold.")]
    name = "compare_revision"
    tools = [dict(type="function", function=dict(name=name, parameters=dict(type="object",
             properties={"minimum": {"type": "number"}}, required=["minimum"])))]
    body = chat.make_request(history, tools, stream=False)
    call = dict(id="revision-check", type="function", function=dict(name=name, arguments='{"minimum":' + MINIMUM + '}'))
    message = dict(role="assistant", content=None, tool_calls=[call])
    wire = json.dumps(dict(id=body["request_id"], model=body["model"], object="chat.completion",
                      choices=[dict(index=0, message=message, finish_reason="tool_calls")],
                      usage=dict(prompt_tokens=5, completion_tokens=2, total_tokens=7))).encode()
    result = chat.read_json(io.BytesIO(wire))
    with journal_lock(directory, create=True):
        save_receipt(directory / "run-started.json", dict(journal_version=1, initial_messages=history,
                     max_requests=2, max_tool_calls=1, model=body["model"]))
        save_receipt(directory / "capabilities.json", json.loads(json.loads(CAPS.read_bytes())["raw"]))
        save("request", body)
        save("submitted", {"request_id": result.id})
        (directory / "round-00-wire.bin").write_bytes(wire)
        save("response", asdict(result))
        item, = chat.prepare_tool_calls(result, {name: lambda args: None})
        save("plan", [asdict(item)])
        if stage != "plan":
            save("tool-000-started", asdict(item))
            revision = json.loads(RELEASE.read_bytes())["publication"]["publication_revision"]
            meets = revision >= item.arguments["minimum"]
            assert revision == 722 and not meets and revision >= float(MINIMUM)
            save_receipt(directory.parent / (stage + "-executed.json"), {"meets_minimum": meets})
            if stage == "result":
                save("tool-000-result", dict(tool_call_id=item.call_id, content=json.dumps({"meets_minimum": meets})))
        os.kill(os.getpid(), signal.SIGKILL)


def observe():
    scratch = ROOT / ".q4t-work"
    scratch.mkdir(exist_ok=True)
    checks = {}
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        for stage, expected in STATES.items():
            directory = root / stage
            directory.mkdir()
            writer = subprocess.run([sys.executable, "-IB", __file__, "--writer", str(directory), stage], timeout=15)
            assert writer.returncode == -signal.SIGKILL
            before = {p.name: p.read_bytes() for p in directory.iterdir()}
            command = [sys.executable, "-B", ROOT / "tools/examples/tool_recovery.py", "--directory", directory]
            output = root / (stage + "-inspect.json")
            subprocess.run(command + ["--output", output], check=True, capture_output=True, timeout=15)
            result = chat.load_json(output.read_bytes(), exact_numbers=True)
            assert result["state"] == expected and not result["automatic_retry"]
            assert before == {p.name: p.read_bytes() for p in directory.iterdir()}
            if stage != "result":
                assert result["pending_tool_calls"][0]["arguments"]["minimum"] == Decimal(MINIMUM)
            else:
                assert json.loads(result["messages"][-1]["content"]) == {"meets_minimum": False}
            checks[stage] = dict(state=expected, writer_exit=writer.returncode,
                                 tool_read=(root / (stage + "-executed.json")).exists(),
                                 completed=result["completed_tool_calls"], automatic_retry=result["automatic_retry"])
        plan = directory / "round-00-plan.json"
        original = plan.read_text()
        assert MINIMUM in original
        plan.write_text(original.replace(MINIMUM, "722.0"))
        stale = json.loads(subprocess.check_output(command, timeout=15))
        assert stale["state"] == "RECORDS_INVALID" and not stale["automatic_retry"]
    return dict(checks=checks, changed_threshold=stale["state"], exact_minimum=MINIMUM,
                record_sha256=hashlib.sha256(RELEASE.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writer", nargs=2, metavar=("JOURNAL", "STAGE"))
    parser.add_argument("--exercise", type=Path, help="write an observation from this host")
    args = parser.parse_args()
    if args.writer:
        write_until(Path(args.writer[0]), args.writer[1])
    elif args.exercise:
        args.exercise.write_text(json.dumps(observe(), indent=2) + "\n")
    else:
        saved = json.loads((HERE / "observed.json").read_bytes())
        for stage, state in STATES.items():
            assert saved["checks"][stage] == dict(state=state, writer_exit=-signal.SIGKILL,
                   tool_read=stage != "plan", completed=int(stage == "result"), automatic_retry=False)
        assert saved["changed_threshold"] == "RECORDS_INVALID" and saved["exact_minimum"] == MINIMUM
        assert saved["record_sha256"] == hashlib.sha256(RELEASE.read_bytes()).hexdigest()
        print("Verified the three writer exits, exact threshold and recovery states.")
