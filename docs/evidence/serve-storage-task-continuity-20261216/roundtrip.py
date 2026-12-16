"""Reopen the same SQLite task across explicit role changes and verify shared budgets."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, protocol, runner, store, test_protocol as fixture


def run(start, boundary):
    packages = json.loads((HERE / "baseline.json").read_bytes())["packages"]
    first = packages[start]["protocol"]
    second = "reserve" if start == "main" else "main"
    case = fixture.Protocol("test_saved_tool_wire_history_budget_and_duplicate_execution")
    try:
        with patch.object(fixture, "BEFORE", first):
            case.setUp()
        case.break_at(boundary)
        original = deepcopy(case.binding)
        def captures(log):
            return {p.name: p.read_bytes() for p in log.path.glob("*.bin")}

        with store.open_task(case.root, case.name) as log:
            prefix = log.events()
            raw = captures(log)
            assert ("wire-001.bin" in raw) == (boundary != "request")
        plans = []
        for number in range(8):
            target = packages[second if number % 2 == 0 else start]["protocol"]
            previous = deepcopy(case.binding)
            before = case.status()
            case.plan(dict(previous, protocol_sha256=target), "switch-" + str(number))
            moved = case.apply()
            assert moved["migration_applied"] and moved["no_execution"]
            assert moved["migrations"] == number + 1 and moved["requests"] == before["requests"]
            assert moved["state"] == before["state"] and moved["tool_attempts"] == before["tool_attempts"]
            assert moved["saved_tool_results"] == before["saved_tool_results"]
            assert case.apply()["already_applied"]
            case.binding = case.target
            with store.open_task(case.root, case.name) as log:
                assert log.events()[:len(prefix)] == prefix and captures(log) == raw
                assert engine.replay(log)["execution_spec"]["binding"] == case.binding
                plan = log.events()[-1]["payload"]["plan"]
                assert plan["protocol_review"] == protocol.reviewed(previous, case.binding)
                plans.append(plan["protocol_review"]["release"])
        assert case.binding == original and len(set(plans)) == 2
        try:
            case.plan(dict(original, protocol_sha256=packages[second]["protocol"]), "overflow")
        except store.ContractError as error:
            assert error.code == "task_budget"
        else:
            raise AssertionError("round trip reset the shared migration allowance")
        client = fixture.Client(original)
        if boundary == "tool_result":
            (case.project / "docs/current.md").write_text("new content after a saved read\n")
            result = case.execute(client)
            assert "initial value" in result["answer"] and result["state"] == "COMPLETED"
            assert (result["requests"], case.count(), len(client.calls)) == (2, 1, 1)
        else:
            result = runner.resume(case.root, original, "key", client)
            assert result["state"] == {"request": "REQUEST_UNKNOWN", "tool_started": "TOOL_UNKNOWN"}[boundary]
            assert not client.cap_calls and not client.calls and not client.preflight_calls and not case.count()
        return dict(origin=start, boundary=boundary, grants=plans, refused_extra="task_budget",
                    final=result["state"], new_generations=len(client.calls), reads=case.count())
    finally:
        case.doCleanups()


if __name__ == "__main__":
    print(json.dumps([run(label, cut) for label in ("main", "reserve")
                      for cut in ("request", "tool_started", "tool_result")], indent=2))
