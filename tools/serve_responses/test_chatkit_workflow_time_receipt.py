"""Exercise the delegated clock receipt with independently generated fixture data."""

import json
import unittest

from tools.serve_responses.chatkit_workflow_time_receipt import (
    assistant_text, clock_recovery_output, verify_child, verify_selected,
)


class DirectClockRecoveryTest(unittest.TestCase):
    minute = "2026-12-02T23:36Z"

    def views(self, value, kind="output_text"):
        column = "text" if kind == "output_text" else "refusal"
        item = {"id": "one", "role": "assistant", "type": "message",
                "content": [{"type": kind, column: value}]}
        common = {"item_id": "one", "output_index": 0, "content_index": 0}
        events = [dict(common, type=f"response.{kind}.delta", delta=part)
                  for part in (value[:3], value[3:])]
        events.append(dict(common, type=f"response.{kind}.done", **{column: value}))
        events.append({"type": "response.completed", "response": {"id": "resp"}})
        for sequence, event in enumerate(events):
            event["sequence_number"] = sequence
        data = {"response": {"id": "resp", "status": "completed", "output": [item]},
                "events_retained": True, "events": events}
        browser = {"type": "chatkit.assistant_message", "id": "one",
                   "content": [{"type": "output_text", "text": value}]}
        turn = {"answer_id": "one", "thread": "first", "wire_answer": value,
                "earliest": self.minute, "latest": self.minute}
        return data, browser, turn

    def test_capture_correct_wrong_and_clock_disabled(self):
        for text, enabled, passed in ((self.minute, True, True),
                                     ("2026-12-02T23:35Z", True, False),
                                     ("<q4t_answer>" + self.minute + "</q4t_answer>", True, False),
                                     ("I need more context.", True, False),
                                     ("NO_CLOCK", False, True), (self.minute, False, False)):
            with self.subTest(text=text, enabled=enabled):
                row = clock_recovery_output(*self.views(text), enabled)
                self.assertEqual((row["raw_answer"], row["task_passed"]), (text, passed))

    def test_true_refusal_preserves_matching_time_without_passing(self):
        row = clock_recovery_output(*self.views(self.minute, "refusal"), True)
        self.assertEqual(row["outcome"], "refusal")
        self.assertTrue(row["answer_matches"])
        self.assertFalse(row["task_passed"])

    def test_wrong_delta_channel_position_value_or_order_fails(self):
        for key, value in (("output_index", 1), ("content_index", 1), ("item_id", "other"),
                           ("delta", "replaced"), ("type", "response.refusal.delta"),
                           ("sequence_number", 3)):
            with self.subTest(key=key):
                data, item, turn = self.views(self.minute)
                data["events"][0][key] = value
                with self.assertRaises(RuntimeError):
                    clock_recovery_output(data, item, turn, True)

    def test_wrong_browser_bytes_or_reversed_interval_fails(self):
        for field, value in (("wire_answer", self.minute + "\n"), ("latest", "2026-12-02T23:35Z")):
            data, item, turn = self.views(self.minute)
            turn[field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                clock_recovery_output(data, item, turn, True)


class DelegatedTimeEvidenceTest(unittest.TestCase):
    minute = "2026-11-30T16:15Z"

    def transcript(self, task="Read the current UTC minute."):
        def call(action, identifier, **arguments):
            return {"type": "multi_agent_call", "action": action, "call_id": identifier,
                    "arguments": json.dumps(arguments)}

        def outcome(action, identifier, **fields):
            fields["agent_name"] = "root/reader"
            return {"type": "multi_agent_call_output", "action": action,
                    "call_id": identifier, "output": [{"text": json.dumps(fields)}]}

        message = {"id": "child-message", "type": "message", "role": "assistant",
                   "agent": {"agent_name": "root/reader"}, "status": "completed",
                   "content": [{"type": "output_text", "text": self.minute}]}
        return {
            "response": {"output": [
                call("spawn_agent", "spawn", name="reader", task=task),
                outcome("spawn_agent", "spawn", status="queued"), message,
                call("wait_agent", "wait", target="root/reader"),
                outcome("wait_agent", "wait", status="completed", output=self.minute),
            ]},
            "agent_tree": [{"name": "root/reader", "parent": "root", "status": "completed",
                            "messages": [{"role": "user", "content": task},
                                         {"role": "assistant", "content": self.minute}]}],
        }

    def test_independent_child_result(self):
        proof = verify_child(self.transcript(), self.minute)
        self.assertEqual((proof["child_item"], proof["waits"]), ("child-message", ["wait"]))

    def test_correct_minute_in_a_refusal_is_not_a_text_answer(self):
        item = self.transcript()["response"]["output"][2]
        item["content"] = [{"type": "refusal", "refusal": self.minute}]
        with self.assertRaisesRegex(RuntimeError, "nontext"):
            assistant_text(item)
        item["content"] = []
        with self.assertRaisesRegex(RuntimeError, "nontext"):
            assistant_text(item)

    def test_turn_selection_rejects_empty_duplicate_and_unknown_names(self):
        for labels in ((), ("direct", "direct"), ("alternate",)):
            with self.subTest(labels=labels), self.assertRaisesRegex(RuntimeError, "selection"):
                verify_selected(None, {}, labels)

    def test_parent_supplied_time(self):
        with self.assertRaisesRegex(RuntimeError, "concrete time"):
            verify_child(self.transcript("Return the UTC minute " + self.minute), self.minute)

    def test_wait_belongs_to_another_agent(self):
        data = self.transcript()
        data["response"]["output"][-1]["agent"] = {"agent_name": "root/other"}
        with self.assertRaisesRegex(RuntimeError, "wait result"):
            verify_child(data, self.minute)

    def test_private_clock_in_saved_history(self):
        data = self.transcript()
        data["agent_tree"][0]["messages"].insert(
            0, {"role": "system", "content": "Current UTC time: " + self.minute})
        with self.assertRaisesRegex(RuntimeError, "stored transcript"):
            verify_child(data, self.minute)

    def test_wait_does_not_match_child(self):
        data = self.transcript()
        reply = data["response"]["output"][-1]["output"][0]
        reply["text"] = json.dumps({"agent_name": "root/reader", "status": "completed",
                                    "output": "2026-11-30T16:14Z"})
        with self.assertRaisesRegex(RuntimeError, "wait result"):
            verify_child(data, self.minute)
