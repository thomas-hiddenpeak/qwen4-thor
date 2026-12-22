"""Offline crash-boundary contracts. No requests or tool dispatch."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import chat_client as client
import tool_recovery as recovery
from test_chat_client import CALL, MESSAGE, capabilities, chunk, frame, whole


class RecoveryContracts(unittest.TestCase):
    def setUp(self):
        network = patch("urllib.request.OpenerDirector.open",
                        side_effect=AssertionError("network forbidden"))
        network.start()
        self.addCleanup(network.stop)
        root = Path(os.environ.get("Q4T_TEST_OUTPUT_DIR",
                                   recovery.ROOT / "build/tool-recovery-contracts"))
        root.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        with recovery.journal_lock(self.directory, create=True):
            pass
        self.history = [dict(role="user", content="lookup")]
        self.start = dict(journal_version=1, initial_messages=self.history,
            max_requests=4, max_tool_calls=8, model="qwen3.8-flash-next")
        self.save("run-started.json", self.start)
        self.save("capabilities.json", capabilities())
        tools = [dict(type="function", function=dict(name="lookup"))]
        self.request = client.make_request(self.history, tools, stream=False)

    def legacy_request(self):
        self.request["functions"] = [self.request.pop("tools")[0]["function"]]
        self.request.pop("tool_choice")
        self.request["parallel_tool_calls"] = False

    def two_choices(self, *, count=2, first_finish="tool_calls", tool_index=0):
        self.request["n"] = count
        self.submitted()
        response = whole(identifier=self.request["request_id"], finish=first_finish)
        # Position in the array must not determine the selected candidate.
        response["choices"][0]["index"] = tool_index
        response["choices"].insert(0, dict(index=1 - tool_index, finish_reason="stop",
            message=dict(role="assistant", content="finished")))
        wire = json.dumps(response).encode()
        (self.directory / "round-00-wire.bin").write_bytes(wire)
        parsed = client.read_json(io.BytesIO(wire))
        self.save("round-00-response.json", asdict(parsed))
        return parsed, wire

    def test_incorrect_arguments_cannot_become_pending_even_with_matching_saved_plan(self):
        self.request["tools"][0]["function"].update(strict=True, parameters={
            "type": "object", "properties": {"key": {"enum": ["other"]}}, "required": ["key"]})
        self.planned()
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertFalse(result.get("pending_tool_calls"))

    def test_choice_missing_and_explicit_tool_selection(self):
        parsed, wire = self.two_choices()
        result = self.inspect()
        self.assertEqual(result["state"], "CHOICE_REQUIRED")
        self.assertNotIn("incomplete_tool_batch", result)
        self.assertEqual(result["choice_count"], 2)
        self.assertEqual(result["pending_tool_calls"], [])
        self.assertEqual(result["attempted_tool_calls"], 0)
        self.assertEqual(result["messages"], self.history)
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 0))
        result = self.inspect()
        self.assertEqual(result["state"], "TOOLS_PENDING")
        self.assertEqual([p["call_id"] for p in result["pending_tool_calls"]], [CALL["id"]])
        plan = result["pending_tool_calls"]
        self.save("round-00-plan.json", plan)
        self.save("round-00-tool-000-started.json", plan[0])
        self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"], content="known"))
        after = self.inspect()
        self.assertEqual(after["state"], "READY_TO_REQUEST")
        self.assertNotIn("incomplete_tool_batch", after)
        self.assertEqual(after["messages"][-1]["content"], "known")
        self.assertEqual(after["completed_tool_calls"], 1)

    def test_incomplete_batch_reports_only_the_saved_choice(self):
        parsed, wire = self.two_choices(tool_index=1)
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 1))
        batch = self.inspect()["incomplete_tool_batch"]
        self.assertEqual(batch, dict(round_index=0, choice_index=1,
            calls=[dict(index=0, call_id=CALL["id"], state="NOT_STARTED")]))

    def test_explicit_final_choice_does_not_authorize_other_candidate(self):
        parsed, wire = self.two_choices()
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 1))
        result = self.inspect()
        self.assertEqual(result["state"], "FINAL_RESPONSE_SAVED")
        self.assertEqual(result["pending_tool_calls"], [])
        self.assertEqual(result["messages"][-1]["content"], "finished")
        self.save("round-00-plan.json", [])
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_unselected_choices_cannot_have_a_saved_plan(self):
        self.two_choices()
        self.save("round-00-plan.json", [])
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_selecting_text_cannot_hide_a_disabled_tool_in_another_choice(self):
        self.request["tool_choice"] = "none"
        parsed, wire = self.two_choices()
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 1))
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertEqual(result["error"], "tool outside request selection")

    def test_selected_truncated_turn_does_not_produce_a_tool_plan(self):
        parsed, wire = self.two_choices(first_finish="length")
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 0))
        result = self.inspect()
        self.assertEqual(result["state"], "LENGTH_LIMIT")
        self.assertEqual(result["pending_tool_calls"], [])
        self.assertEqual(result["messages"], self.history)

    def test_choice_tied_to_index_request_and_wire(self):
        parsed, wire = self.two_choices()
        selection = recovery.choice_receipt(parsed, wire, 0)
        for patch in (dict(request_id="other"), dict(wire_sha256="a"*64),
                      dict(index=False), dict(index=-1), dict(index=2), dict(index="0"),
                      dict(index=1.0), dict(extra=True)):
            with self.subTest(patch=patch):
                self.save("round-00-choice.json", dict(selection, **patch))
                result = self.inspect()
                self.assertEqual(result["state"], "RECORDS_INVALID")
                self.assertNotIn("pending_tool_calls", result)
                (self.directory / "round-00-choice.json").unlink()

    def test_choice_count_cannot_authorize_missing_or_extra_candidates(self):
        self.two_choices(count=1)
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_one_wire_choice_cannot_fill_two_or_rounded_count(self):
        self.request["n"] = 2
        self.response()
        for n in (2, True, 0, Decimal("1.0000000000000000000001"), None):
            with self.subTest(n=n):
                (self.directory / "round-00-request.json").unlink()
                self.save("round-00-request.json", dict(self.request, n=n))
                expected = "TOOLS_PENDING" if n is None else "RECORDS_INVALID"
                self.assertEqual(self.inspect()["state"], expected)

    def test_choice_receipt_is_invalid_on_a_single_completion(self):
        parsed = self.response()
        with self.assertRaises(client.ProtocolError):
            recovery.choice_receipt(parsed, b"", 0)
        self.save("round-00-choice.json", dict(index=0))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_consistent_reserved_request_id_cannot_authorize_a_saved_tool(self):
        self.request["request_id"] = "chatcmpl-auto-client"
        self.response()
        row = self.inspect()
        self.assertEqual(row["state"], "RECORDS_INVALID")
        self.assertFalse(row.get("pending_tool_calls"))
        self.assertNotIn(self.request["cancel_token"], str(row))

    def test_invalid_deadline_cannot_authorize_saved_tools(self):
        self.response()
        for value in (None, False, 0, 10800001, Decimal("1.0000000000000000000001")):
            with self.subTest(value=value):
                (self.directory / "round-00-request.json").unlink()
                self.save("round-00-request.json", dict(self.request, request_timeout_ms=value))
                row = self.inspect()
                self.assertEqual(row["state"], "RECORDS_INVALID")
                self.assertNotIn("pending_tool_calls", row)

    def test_spoken_tool_turn_must_match_the_saved_request(self):
        self.request.update(modalities=["text", "audio"], audio={"voice": "ryan", "format": "pcm16"})
        self.response(dict(MESSAGE, content="ready"))
        reply = self.inspect()
        self.assertEqual(reply["state"], "RECORDS_INVALID")
        self.assertEqual(reply["error"], "missing requested Chat audio")
        self.assertNotIn("pending_tool_calls", reply)

    def test_citation_uri_in_initial_history_is_checked_before_recovery(self):
        self.planned()
        cite = dict(url="doc:record", title="", start_index=0, end_index=2)
        prior = dict(role="assistant", content=[dict(type="text", text="甲🌱")],
                     annotations=[dict(type="url_citation", url_citation=cite)])
        saved = (("run-started.json", "initial_messages"),
                 ("round-00-request.json", "messages"))
        for name, key in saved:
            path = self.directory / name
            record = json.loads(path.read_bytes())
            record[key].insert(0, prior)
            path.write_text(json.dumps(record))
        self.assertEqual(self.inspect()["state"], "TOOLS_PENDING")
        for name, _ in saved:
            path = self.directory / name
            path.write_bytes(path.read_bytes().replace(b"doc:record", b"doc/record"))
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertFalse(result.get("pending_tool_calls"))

    def test_citation_uri_invalid_even_when_saved_receipts_agree(self):
        cite = dict(url="doc:record", title="记录", start_index=0, end_index=1)
        self.planned(dict(MESSAGE, content="🌱",
                          annotations=[dict(type="url_citation", url_citation=cite)]))
        self.assertEqual(self.inspect()["state"], "TOOLS_PENDING")
        for suffix in ("wire.bin", "response.json"):
            path = self.directory / ("round-00-" + suffix)
            raw = path.read_bytes()
            self.assertEqual(raw.count(b"doc:record"), 1)
            path.write_bytes(raw.replace(b"doc:record", b"doc/record"))
        recovered = self.inspect()
        self.assertEqual(recovered["state"], "RECORDS_INVALID")
        self.assertIn("citation", recovered["error"])
        self.assertFalse(recovered.get("pending_tool_calls"))

    def test_saved_plan_cannot_authorize_an_unreturnable_tool_id(self):
        self.planned()
        # Model an old reader that persisted the same bad ID in all records.
        for suffix in ("wire.bin", "response.json", "plan.json"):
            path = self.directory / ("round-00-" + suffix)
            data = path.read_bytes()
            self.assertEqual(data.count(b'"call-0"'), 1)
            path.write_bytes(data.replace(b'"call-0"', b'"' + b'x' * 257 + b'"'))
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertIn("256 bytes", result["error"])
        self.assertFalse(result.get("pending_tool_calls"))

    def test_saved_plan_cannot_exceed_original_serial_request(self):
        self.request["parallel_tool_calls"] = False
        self.planned(dict(MESSAGE, tool_calls=[CALL, dict(deepcopy(CALL), id="b")]))
        reply = self.inspect()
        self.assertEqual(reply["state"], "RECORDS_INVALID")
        self.assertEqual(reply["error"], "unexpected parallel tool calls")
        self.assertNotIn("pending_tool_calls", reply)

    def test_saved_wire_cannot_override_disabled_selection(self):
        self.request["tool_choice"] = "none"
        self.response()
        reply = self.inspect()
        self.assertEqual(reply["state"], "RECORDS_INVALID")
        self.assertEqual(reply["error"], "tool outside request selection")
        self.assertNotIn("pending_tool_calls", reply)

    def save(self, name, value):
        recovery.save_receipt(self.directory / name, value)

    def inspect(self):
        before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
        result = recovery.inspect_recovery(self.directory)
        self.assertFalse(result["automatic_retry"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.iterdir()})
        return result

    def submitted(self):
        self.save("round-00-request.json", self.request)
        self.save("round-00-submitted.json", dict(request_id=self.request["request_id"]))

    def response(self, message=MESSAGE, finish="tool_calls"):
        self.submitted()
        raw = json.dumps(whole(message, finish, self.request["request_id"])).encode()
        (self.directory / "round-00-wire.bin").write_bytes(raw)
        result = client.read_json(io.BytesIO(raw))
        self.save("round-00-response.json", asdict(result))
        return result

    def planned(self, message=MESSAGE):
        result = self.response(message)
        plan = [asdict(call) for call in client.prepare_tool_calls(result,
                                                           {"lookup": lambda a: None})]
        self.save("round-00-plan.json", plan)
        return result, plan

    def decline(self, errors, **options):
        return recovery.rejection_receipt(
            (self.directory / "round-00-request.json").read_bytes(),
            (self.directory / "round-00-wire.bin").read_bytes(), errors, **options)

    def test_rejection_rebuilds_only_the_matching_batch_in_call_order(self):
        first = dict(CALL, function=dict(name="lookup", arguments="{"))
        second = dict(type="custom", id="second", custom=dict(name="plain", input="query"))
        self.request["tools"].append(dict(type="custom", custom=dict(name="plain")))
        self.submitted()
        wire = json.dumps(whole(dict(MESSAGE, tool_calls=[first, second]),
                                identifier=self.request["request_id"])).encode()
        (self.directory / "round-00-wire.bin").write_bytes(wire)
        completion = client.read_json(io.BytesIO(wire), preserve_tool_arguments=True)
        self.save("round-00-response.json", asdict(completion))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
        feedback = {"second": [dict(type="text", text="batch rejected")], first["id"]: "invalid JSON"}
        for wrong in ({}, {"second": "no"}, dict(feedback, unknown="no"), dict(feedback, second=None)):
            with self.assertRaises(client.ProtocolError):
                self.decline(wrong)
        plan = self.decline(feedback)
        self.save("round-00-plan.json", plan)
        expected = client.append_tool_errors(self.history, completion, feedback)
        feedback["second"][0]["text"] = "changed"
        self.assertEqual(plan["errors"]["second"][0]["text"], "batch rejected")
        result = self.inspect()
        self.assertEqual(result["state"], "READY_TO_REQUEST")
        self.assertEqual(result["messages"], expected)
        self.assertEqual(result["pending_tool_calls"], [])
        self.assertEqual(result["known_results"], {})
        self.assertEqual(result["rejected_tool_calls"], 2)
        self.assertEqual(result["attempted_tool_calls"], 0)
        self.assertEqual(result["completed_tool_calls"], 0)
        self.assertEqual(result["remaining_tool_calls"], 8)
        self.assertEqual(result["remaining_requests"], 3)
        self.save("round-00-history.json", expected)
        self.assertEqual(self.inspect(), result)

    def test_rejection_still_uses_a_request(self):
        (self.directory / "run-started.json").write_text(json.dumps(dict(self.start, max_requests=1)))
        self.response()
        self.save("round-00-plan.json", self.decline({CALL["id"]: "denied"}))
        result = self.inspect()
        self.assertEqual(result["state"], "REQUEST_BUDGET_EXHAUSTED")
        self.assertEqual(result["remaining_requests"], 0)
        self.assertEqual(result["messages"][-1]["content"], "denied")
        self.assertFalse(result["automatic_retry"])

    def test_rejection_does_not_replace_a_plan_or_a_started_tool(self):
        _, plan = self.planned()
        self.save("round-00-tool-000-started.json", plan[0])
        with self.assertRaises(FileExistsError):
            self.save("round-00-plan.json", self.decline({CALL["id"]: "denied"}))
        self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")

    def test_rejection_cannot_hide_execution_or_altered_evidence(self):
        self.response()
        record = self.decline({CALL["id"]: "denied"})
        self.save("round-00-plan.json", record)
        self.assertEqual(self.inspect()["rejected_tool_calls"], 1)
        for field in ("request.json", "wire.bin"):
            path = self.directory / ("round-00-" + field)
            original = path.read_bytes()
            path.write_bytes(b" " + original)
            self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
            path.write_bytes(original)
        for field in ("tool-000-started.json", "tool-000-result.json", "history.json"):
            self.save("round-00-" + field, {})
            self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
            (self.directory / ("round-00-" + field)).unlink()
        path = self.directory / "round-00-plan.json"
        for change in (dict(errors={CALL["id"]: "new"}), dict(errors={}), dict(choice_index=True),
                       dict(choice_index=1), dict(choice_index=0.0), dict(decision_sha256="a"*64),
                       dict(kind="rejected"), dict(extra=True)):
            path.write_text(json.dumps(dict(record, **change)))
            self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_rejection_needs_a_durable_choice_and_cannot_target_an_answer(self):
        parsed, wire = self.two_choices(tool_index=1)
        errors = {CALL["id"]: "denied"}
        for index in (None, 0, True, 2):
            with self.assertRaises(client.ProtocolError):
                self.decline(errors, index=index)
        self.save("round-00-plan.json", self.decline(errors, index=1))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 1))
        self.assertEqual(self.inspect()["state"], "READY_TO_REQUEST")
        (self.directory / "round-00-choice.json").write_text(json.dumps(
            recovery.choice_receipt(parsed, wire, 0)))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_legacy_rejection_is_not_a_completed_invocation(self):
        self.legacy_request()
        message = dict(role="assistant", content=None, tool_calls=[],
                       function_call=dict(name="lookup", arguments="{}"))
        reply = self.response(message, finish="function_call")
        feedback = {"lookup": "not authorized"}
        with self.assertRaises(client.ProtocolError):
            self.decline(feedback, index=0)
        self.save("round-00-plan.json", self.decline(feedback))
        result = self.inspect()
        self.assertEqual(result["messages"], client.append_tool_errors(self.history, reply, feedback))
        self.assertEqual(result["rejected_tool_calls"], 1)
        self.assertEqual(result["completed_tool_calls"], 0)
        self.assertEqual(result["messages"][-1]["role"], "function")

    def test_rejection_does_not_override_strict_argument_validation(self):
        self.request["tools"][0]["function"].update(strict=True, parameters={
            "type": "object", "properties": {"key": {"enum": ["other"]}}, "required": ["key"]})
        self.response()
        with self.assertRaisesRegex(client.ProtocolError, "arguments do not match"):
            self.decline({CALL["id"]: "denied"})

    def test_unmatched_reasoning_controls_cannot_open_a_valid_tool_receipt(self):
        self.response()
        self.assertEqual(self.inspect()["state"], "TOOLS_PENDING")
        path = self.directory / "round-00-request.json"
        for change in (dict(thinking_token_budget=0), dict(include_reasoning=False),
                       dict(reasoning_field="reasoning")):
            path.write_text(json.dumps(dict(self.request, **change)))
            with self.subTest(change=change):
                result = self.inspect()
                self.assertEqual(result["state"], "RECORDS_INVALID")
                self.assertFalse(result.get("pending_tool_calls"))

    def test_custom_pending_unknown_and_results_never_replay(self):
        self.request["tools"] = [dict(type="custom", custom=dict(name="read"))]
        message=dict(role="assistant",content=None,tool_calls=[dict(id="custom-a",type="custom",
            custom=dict(name="read",input="READ docs/MODEL.md 1 8"))])
        result=self.response(message)
        plan=[asdict(p) for p in client.prepare_tool_calls(result,{},custom_validators={"read":lambda value:None})]
        self.save("round-00-plan.json",plan)
        self.assertEqual(self.inspect()["state"],"TOOLS_PENDING")
        self.save("round-00-tool-000-started.json",plan[0])
        self.assertEqual(self.inspect()["state"],"TOOL_OUTCOME_UNKNOWN")
        self.assertEqual(self.inspect()["incomplete_tool_batch"]["calls"],
                         [dict(index=0, call_id="custom-a", state="OUTCOME_UNKNOWN")])
        self.save("round-00-tool-000-result.json",dict(tool_call_id="custom-a",content="actual"))
        state=self.inspect()
        self.assertEqual(state["completed_tool_calls"],1)
        self.assertEqual(state["messages"][-1],dict(role="tool",tool_call_id="custom-a",content="actual"))

    def test_parallel_functions_resume_only_the_missing_id(self):
        self.legacy_request()
        self.request["parallel_tool_calls"] = True
        _, plan = self.planned(dict(MESSAGE, tool_calls=[CALL, dict(CALL, id="second")]))
        self.assertEqual(self.inspect()["pending_tool_calls"], plan)
        self.save("round-00-tool-000-started.json", plan[0])
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"], content="A"))
        self.assertEqual(self.inspect()["pending_tool_calls"], [plan[1]])
        self.save("round-00-tool-001-started.json", plan[1])
        self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")
        self.save("round-00-tool-001-result.json", dict(tool_call_id="second", content="B"))
        self.assertEqual(self.inspect()["messages"][-2:], [
            dict(role="tool", tool_call_id=CALL["id"], content="A"),
            dict(role="tool", tool_call_id="second", content="B")])
        (self.directory / "round-00-request.json").unlink()
        self.save("round-00-request.json", dict(self.request, parallel_tool_calls=False))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_legacy_function_journal_keeps_name_association(self):
        self.legacy_request()
        message=dict(role="assistant",content=None,function_call=dict(name="lookup",arguments='{"key":"x"}'))
        result=self.response(message,finish="function_call")
        plan=[asdict(p) for p in client.prepare_tool_calls(result,{"lookup":lambda value:None})]
        self.save("round-00-plan.json",plan)
        self.assertEqual(self.inspect()["state"],"TOOLS_PENDING")
        self.save("round-00-tool-000-started.json",plan[0])
        self.save("round-00-tool-000-result.json",dict(tool_call_id="lookup",content="actual"))
        self.assertEqual(self.inspect()["messages"][-1],dict(role="function",name="lookup",content="actual"))

    def test_old_empty_call_list_history_keeps_wire_and_result_identity(self):
        self.legacy_request()
        message = dict(role="assistant", content=None, tool_calls=[],
                       function_call=dict(name="lookup", arguments='{"key":"x"}'))
        turn = self.response(message, finish="function_call")
        plan = [asdict(p) for p in client.prepare_tool_calls(turn, {"lookup": lambda args: None})]
        self.save("round-00-plan.json", plan)
        self.save("round-00-tool-000-started.json", plan[0])
        self.save("round-00-tool-000-result.json", dict(tool_call_id="lookup", content="known"))
        history = self.history + [message, dict(role="function", name="lookup", content="known")]
        self.save("round-00-history.json", history)
        next_request = client.make_request(history, [], stream=False)
        next_request["messages"] = history
        self.save("round-01-request.json", next_request)
        result = self.inspect()
        self.assertEqual(result["state"], "REQUEST_NOT_SUBMITTED")
        self.assertEqual(result["completed_tool_calls"], 1)
        self.assertEqual(result["messages"][-1], history[-1])
        self.assertNotIn("tool_calls", result["messages"][-2])
        # Receipt validation still compares the original response with the wire.
        receipt = asdict(turn)
        del receipt["message"]["tool_calls"]
        (self.directory / "round-00-response.json").unlink()
        self.save("round-00-response.json", receipt)
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_persisted_text_parts_survive_a_partial_batch(self):
        second = dict(deepcopy(CALL), id="call-1")
        _, plan = self.planned(dict(MESSAGE, tool_calls=[CALL, second]))
        self.save("round-00-tool-000-started.json", plan[0])
        parts = [{"type": "text", "text": "first"}, {"type": "text", "text": "第二"}]
        record = "round-00-tool-000-result.json"
        self.save(record, dict(tool_call_id=CALL["id"], content=parts))
        pending = self.inspect()
        self.assertEqual(pending["state"], "TOOLS_PENDING")
        self.assertEqual(pending["known_results"], {CALL["id"]: parts})
        self.assertEqual(pending["pending_tool_calls"], [plan[1]])
        (self.directory / record).write_text(json.dumps(dict(tool_call_id=CALL["id"], content=[])))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_legacy_null_receipt_is_a_completed_result(self):
        self.legacy_request()
        message = dict(role="assistant", content=None, function_call=CALL["function"])
        result = self.response(message, finish="function_call")
        item, = client.prepare_tool_calls(result, {"lookup": lambda value: None})
        self.save("round-00-plan.json", [asdict(item)])
        self.save("round-00-tool-000-started.json", asdict(item))
        self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")
        self.assertEqual(self.inspect()["incomplete_tool_batch"]["calls"],
                         [dict(index=0, call_id="lookup", state="OUTCOME_UNKNOWN")])
        self.save("round-00-tool-000-result.json", dict(tool_call_id="lookup", content=None))
        state = self.inspect()
        self.assertEqual(state["completed_tool_calls"], 1)
        self.assertNotIn("incomplete_tool_batch", state)
        self.assertEqual(state["messages"][-1], dict(role="function", name="lookup", content=None))

    def test_json_recovery_rejects_sse_options_before_exposing_tools(self):
        self.response()
        path = self.directory / "round-00-request.json"
        for options, expected in ((None, "TOOLS_PENDING"), ({}, "RECORDS_INVALID"),
                                  ({"include_usage": False}, "RECORDS_INVALID"),
                                  ({"include_obfuscation": True}, "RECORDS_INVALID")):
            path.write_text(json.dumps(dict(self.request, stream_options=options)))
            with self.subTest(options=options):
                result = self.inspect()
                self.assertEqual(result["state"], expected)
                self.assertEqual(bool(result.get("pending_tool_calls")), options is None)
        for missing in (dict(stream=None), {}):
            request = dict(self.request)
            del request["stream"]
            path.write_text(json.dumps({**request, **missing}))
            self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_stream_recovery_uses_the_persisted_usage_request(self):
        self.request["stream"] = True
        self.request.pop("stream_options", None)
        self.submitted()
        rid = self.request["request_id"]
        wire = b"".join(frame(event) for event in (
            chunk({"role": "assistant"}, identifier=rid),
            chunk({"tool_calls": [dict(index=0, **CALL)]}, identifier=rid),
            chunk({}, "tool_calls", rid))) + b"data: [DONE]\n\n"
        path = self.directory / "round-00-wire.bin"
        path.write_bytes(wire)
        result = client.read_sse(io.BytesIO(wire), require_usage=False)
        self.save("round-00-response.json", asdict(result))
        self.assertEqual(self.inspect()["state"], "TOOLS_PENDING")
        for options, expected in ((None, "TOOLS_PENDING"), ({}, "TOOLS_PENDING"),
                                  ({"include_usage": False}, "TOOLS_PENDING"),
                                  ({"include_usage": True}, "RECORDS_INVALID"),
                                  ({"include_usage": 0}, "RECORDS_INVALID")):
            (self.directory / "round-00-request.json").write_text(json.dumps(dict(self.request, stream_options=options)))
            self.assertEqual(self.inspect()["state"], expected)
        (self.directory / "round-00-request.json").write_text(json.dumps(self.request))
        path.write_bytes(wire.split(b"data: [DONE]")[0])
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_exact_numeric_plan_and_started_receipt_survive_reopen(self):
        value = "0.100000000000000000000000000001"
        args = '{"nested":[1,' + value + ',1e400],"verified":true}'
        call = dict(CALL, function=dict(name="lookup", arguments=args))
        _, plan = self.planned(dict(MESSAGE, tool_calls=[call]))
        numbers = plan[0]["arguments"]["nested"]
        self.assertEqual(numbers, [1, Decimal(value), Decimal("1e400")])
        self.assertEqual(self.inspect()["pending_tool_calls"], plan)
        stored = (self.directory / "round-00-plan.json").read_text()
        self.assertIn(value, stored)
        self.assertNotIn('"' + value + '"', stored)
        self.save("round-00-tool-000-started.json", plan[0])
        self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"], content="done"))
        self.assertEqual(self.inspect()["state"], "READY_TO_REQUEST")

    def test_numeric_and_boolean_corruption_is_detected_at_both_receipts(self):
        call = dict(CALL, function=dict(name="lookup", arguments='{"rate":0.1,"flags":[true,1]}'))
        _, plan = self.planned(dict(MESSAGE, tool_calls=[call]))
        self.save("round-00-tool-000-started.json", plan[0])
        for name in ("round-00-plan.json", "round-00-tool-000-started.json"):
            path = self.directory / name
            original = path.read_bytes()
            good = path.read_text().replace("0.1", "1e-1")
            path.write_text(good)
            self.assertEqual(self.inspect()["state"], "TOOL_OUTCOME_UNKNOWN")
            for bad in (good.replace("1e-1", str(Decimal.from_float(0.1))), good.replace("true", "1"),
                        good.replace("1e-1", "0.1000000000000000000001")):
                path.write_text(bad)
                self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
            path.write_bytes(original)

    def test_exact_receipts_use_the_journal_byte_budget(self):
        value = {"rate": Decimal("0.123456789012345678901"), "text": "a" * (16 * 1024 * 1024)}
        path = self.directory / "large.json"
        with self.assertRaisesRegex(client.ProtocolError, "16 MiB"):
            client.dump_json(value)
        recovery.save_receipt(path, value)
        self.assertEqual(client.load_json(path.read_bytes(), exact_numbers=True), value)
        rejected = self.directory / "too-large.json"
        with patch.object(recovery, "MAX_FILE_BYTES", 128), self.assertRaises(client.ProtocolError):
            recovery.save_receipt(rejected, value)
        self.assertFalse(rejected.exists())

    def test_no_request_or_submission_is_not_an_unknown_execution(self):
        self.assertEqual(self.inspect()["state"], "READY_TO_REQUEST")
        self.save("round-00-request.json", self.request)
        self.assertEqual(self.inspect()["state"], "REQUEST_NOT_SUBMITTED")

    def test_submitted_without_response_is_unknown_even_with_wire(self):
        self.submitted()
        (self.directory / "round-00-wire.bin").write_bytes(b"data: partial")
        result = self.inspect()
        self.assertEqual(result["state"], "REQUEST_OUTCOME_UNKNOWN")
        self.assertEqual(result["requests"], 1)
        self.assertEqual(result["messages"], self.history)

    def test_null_request_receipts_cannot_erase_submission(self):
        self.submitted()
        for name in ("capabilities.json", "round-00-request.json",
                     "round-00-submitted.json"):
            with self.subTest(receipt=name):
                path = self.directory / name
                original = path.read_bytes()
                try:
                    path.write_text("null\n")
                    result = self.inspect()
                    self.assertEqual(result["state"], "RECORDS_INVALID")
                    self.assertIn("null receipt: " + name, result["error"])
                finally:
                    path.write_bytes(original)

    def test_length_never_commits_or_executes_calls(self):
        self.response(finish="length")
        result = self.inspect()
        self.assertEqual(result["state"], "LENGTH_LIMIT")
        self.assertEqual(result["messages"], self.history)

    def test_started_tool_without_result_is_unknown(self):
        _, plan = self.planned()
        self.assertEqual(self.inspect()["state"], "TOOLS_PENDING")
        self.save("round-00-tool-000-started.json", plan[0])
        result = self.inspect()
        self.assertEqual(result["state"], "TOOL_OUTCOME_UNKNOWN")
        self.assertEqual(result["attempted_tool_calls"], 1)
        self.assertEqual(result["remaining_tool_calls"], 7)
        self.assertEqual(result["messages"], self.history)

    def test_null_tool_receipts_cannot_make_started_call_pending(self):
        _, plan = self.planned()
        self.save("round-00-tool-000-started.json", plan[0])
        for name in ("round-00-response.json", "round-00-plan.json",
                     "round-00-tool-000-started.json"):
            with self.subTest(receipt=name):
                path = self.directory / name
                original = path.read_bytes()
                try:
                    path.write_text("null\n")
                    result = self.inspect()
                    self.assertEqual(result["state"], "RECORDS_INVALID")
                    self.assertIn("null receipt: " + name, result["error"])
                finally:
                    path.write_bytes(original)

    def test_durable_results_reconstruct_missing_history(self):
        response, plan = self.planned()
        self.save("round-00-tool-000-started.json", plan[0])
        self.save("round-00-tool-000-result.json",
                  dict(tool_call_id=CALL["id"], content='{"code":"831907"}'))
        result = self.inspect()
        self.assertEqual(result["state"], "READY_TO_REQUEST")
        self.assertEqual(result["completed_tool_calls"], 1)
        self.assertEqual(result["remaining_requests"], 3)
        self.assertEqual(result["messages"], client.append_tool_results(
            self.history, response, {CALL["id"]: '{"code":"831907"}'}))

    def test_mixed_batch_distinguishes_unknown_calls_without_changing_pending(self):
        calls = [dict(CALL, id=f"private-{i}") for i in range(3)]
        _, plan = self.planned(dict(MESSAGE, tool_calls=calls))
        self.save("round-00-tool-000-started.json", plan[0])
        self.save("round-00-tool-000-result.json", dict(tool_call_id="private-0", content=""))
        for index in (1, 2):
            started = f"round-00-tool-{index:03d}-started.json"
            self.save(started, plan[index])
            report = self.inspect()
            self.assertEqual(report["state"], "TOOL_OUTCOME_UNKNOWN")
            self.assertEqual(report["pending_tool_calls"], plan[1:])
            self.assertEqual(report["known_results"], {"private-0": ""})
            self.assertEqual(report["remaining_tool_calls"], self.start["max_tool_calls"] - 2)
            self.assertEqual(report["messages"], self.history)
            states = ["RESULT_RECORDED", "NOT_STARTED", "NOT_STARTED"]
            states[index] = "OUTCOME_UNKNOWN"
            self.assertEqual(report["incomplete_tool_batch"], dict(round_index=0, choice_index=0,
                calls=[dict(index=i, call_id=c["id"], state=states[i]) for i, c in enumerate(calls)]))
            (self.directory / started).unlink()

    def test_later_round_does_not_inherit_a_result_for_a_reused_id(self):
        _, plan = self.planned()
        self.save("round-00-tool-000-started.json", plan[0])
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"], content="first"))
        history = self.inspect()["messages"]
        body = client.make_request(history, self.request["tools"], stream=False)
        self.save("round-01-request.json", body)
        self.save("round-01-submitted.json", dict(request_id=body["request_id"]))
        raw = json.dumps(whole(identifier=body["request_id"])).encode()
        (self.directory / "round-01-wire.bin").write_bytes(raw)
        self.save("round-01-response.json", asdict(client.read_json(io.BytesIO(raw))))
        report = self.inspect()
        self.assertEqual(report["known_results"], {})
        self.assertEqual(report["completed_tool_calls"], 1)
        self.assertEqual(report["incomplete_tool_batch"], dict(round_index=1, choice_index=0,
            calls=[dict(index=0, call_id=CALL["id"], state="NOT_STARTED")]))

    def test_invalid_receipt_details_stay_in_the_private_report(self):
        name = "private-call-id.json"
        self.save(name, {})
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertIn(name, result["error"])
        stdout = io.StringIO()
        args = ["tool_recovery.py", "--directory", str(self.directory)]
        with patch("sys.argv", args), redirect_stdout(stdout):
            recovery.main()
        self.assertNotIn(name, stdout.getvalue())
        self.assertEqual(json.loads(stdout.getvalue())["state"], "RECORDS_INVALID")

    def test_cli_path_errors_do_not_echo_private_arguments(self):
        with tempfile.TemporaryDirectory(dir=self.directory.parent) as folder:
            work = Path(folder) / ".q4t-work"
            work.mkdir()
            existing = work / "private-receipt.json"
            existing.write_bytes(b"unchanged")
            missing = work / "private-run"
            before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
            for source, output in ((missing, None), (self.directory, existing),
                                   (self.directory, missing / "plan.json"),
                                   (self.directory, self.directory / "private.json")):
                args = ["tool_recovery.py", "--directory", str(source)]
                if output is not None:
                    args.extend(["--output", str(output)])
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch.object(recovery, "ROOT", Path(folder)), \
                        patch("sys.argv", args), redirect_stdout(stdout), redirect_stderr(stderr), \
                        self.assertRaises(SystemExit) as failure:
                    recovery.main()
                self.assertNotEqual(failure.exception.code, 0)
                self.assertEqual(stdout.getvalue(), "")
                self.assertNotIn("private", stderr.getvalue())
                self.assertNotIn("Traceback", stderr.getvalue())
                self.assertNotIn(str(self.directory.parent), stderr.getvalue())
                self.assertIn("--directory" if output is None else "--output", stderr.getvalue())
            self.assertEqual(existing.read_bytes(), b"unchanged")
            self.assertEqual(list(work.iterdir()), [existing])
            self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.iterdir()})

    def test_batch_is_private_and_budget_exhaustion_does_not_permit_execution(self):
        (self.directory / "run-started.json").unlink()
        self.save("run-started.json", dict(self.start, max_requests=1))
        self.response(dict(MESSAGE, tool_calls=[dict(CALL, id="private-id")]))
        expected = self.inspect()
        self.assertEqual(expected["state"], "REQUEST_BUDGET_EXHAUSTED")
        self.assertEqual(expected["incomplete_tool_batch"]["calls"][0]["state"], "NOT_STARTED")
        with tempfile.TemporaryDirectory(dir=self.directory.parent) as folder:
            work = Path(folder) / ".q4t-work"
            work.mkdir()
            path = work / "private.json"
            stdout = io.StringIO()
            before = {p.name: p.read_bytes() for p in self.directory.iterdir()}
            args = ["tool_recovery.py", "--directory", str(self.directory), "--output", str(path)]
            with patch.object(recovery, "ROOT", Path(folder)), patch("sys.argv", args), redirect_stdout(stdout):
                recovery.main()
            self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.iterdir()})
            self.assertEqual(json.loads(path.read_bytes()), expected)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            public = json.loads(stdout.getvalue())
            for key in ("incomplete_tool_batch", "pending_tool_calls", "known_results", "messages"):
                self.assertNotIn(key, public)
            for secret in ("private-id", self.request["request_id"], self.request["cancel_token"], "lookup"):
                self.assertNotIn(secret, stdout.getvalue())
        self.assertEqual(self.inspect(), expected)

    def test_partial_batch_preserves_known_results_without_replay(self):
        message = deepcopy(MESSAGE)
        second = deepcopy(CALL)
        second["id"] = "second"
        message["tool_calls"].append(second)
        _, plan = self.planned(message)
        for i in range(2):
            self.save(f"round-00-tool-{i:03d}-started.json", plan[i])
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"],
                                                        content="known"))
        result = self.inspect()
        self.assertEqual(result["state"], "TOOL_OUTCOME_UNKNOWN")
        self.assertEqual(result["known_results"], {CALL["id"]: "known"})
        self.assertEqual([c["call_id"] for c in result["pending_tool_calls"]], ["second"])

    def test_structured_sibling_must_validate_before_tool_selection(self):
        self.request["response_format"] = {"type": "json_object"}
        parsed, wire = self.two_choices()
        self.save("round-00-choice.json", recovery.choice_receipt(parsed, wire, 0))
        result = self.inspect()
        self.assertEqual(result["state"], "RECORDS_INVALID")
        self.assertFalse(result.get("pending_tool_calls"))

    def test_final_completion_requires_consistent_receipts(self):
        response = self.response(dict(role="assistant", content="answer"), "stop")
        self.assertEqual(self.inspect()["state"], "FINAL_RESPONSE_SAVED")
        history = client.append_final(self.history, response)
        self.save("round-00-history.json", history)
        self.save("completed.json", dict(requests=1, tool_calls=0, messages=history))
        self.assertEqual(self.inspect()["state"], "COMPLETED")

    def test_active_writer_blocks_inspection(self):
        with (self.directory / ".journal.lock").open("r") as writer:
            recovery.fcntl.flock(writer, recovery.fcntl.LOCK_EX | recovery.fcntl.LOCK_NB)
            self.assertEqual(self.inspect()["state"], "ACTIVE_RUN")
            self.assertNotIn("incomplete_tool_batch", self.inspect())

    def test_torn_unexpected_and_symlink_receipts_fail_closed(self):
        bad = self.directory / "failed.json"
        bad.write_bytes(b'{"automatic_retry":')
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
        self.assertNotIn("incomplete_tool_batch", self.inspect())
        bad.unlink()
        bad.symlink_to(self.directory / "run-started.json")
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
        bad.unlink()
        self.save("round-02-request.json", self.request)
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_result_cannot_exist_without_start_or_matching_wire(self):
        self.planned()
        self.save("round-00-tool-000-result.json", dict(tool_call_id=CALL["id"], content="x"))
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")
        (self.directory / "round-00-tool-000-result.json").unlink()
        (self.directory / "round-00-wire.bin").write_bytes(b"{}")
        self.assertEqual(self.inspect()["state"], "RECORDS_INVALID")

    def test_receipts_are_no_replace_and_not_published_before_fsync(self):
        path = self.directory / "receipt.json"
        recovery.save_receipt(path, {"n": 1})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            recovery.save_receipt(path, {"n": 2})
        self.assertEqual(json.loads(path.read_text()), {"n": 1})
        other = self.directory / "not-published.json"
        with patch.object(recovery.os, "fsync", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                recovery.save_receipt(other, {"n": 1})
        self.assertFalse(other.exists())


if __name__ == "__main__":
    unittest.main()
