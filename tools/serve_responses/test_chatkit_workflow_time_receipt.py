"""Exercise the delegated clock receipt with independently generated fixture data."""

import json
import unittest

from tools.serve_responses.chatkit_workflow_time_receipt import (
    assistant_text, verify_child, verify_selected,
)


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
