"""Refusals are valid typed service results and do not fulfill the release lookup."""
import copy
import json
import unittest

from tools.serve_responses.chatkit_schema_receipt import record_output, workflow_publication_output


FORMAT = {"type": "json_schema", "schema": {
    "type": "object", "properties": {"revision": {"type": "integer"}},
    "required": ["revision"], "additionalProperties": False}}


def views(kind, text):
    key = "text" if kind == "output_text" else "refusal"
    message = {"id": "m", "type": "message", "role": "assistant", "content": [{"type": kind, key: text}]}
    options = {"format": {**FORMAT, "name": "agent_output", "strict": True}}
    response = {"id": "r", "output": [message], "status": "completed", "text": options}
    item = {"type": "chatkit.assistant_message", "id": "m", "content": [{"type": "output_text", "text": text}]}
    events = [{"type": "response." + kind + ".done", "item_id": "m", "content_index": 0, key: text},
              {"type": "response.completed", "response": {"id": "r"}}]
    return {"request": {"text": options}, "response": response, "events": events, "events_retained": True}, item


class ChatKitSchemaReceiptTest(unittest.TestCase):
    def test_checked_output_and_refusal_have_distinct_outcomes(self):
        result = record_output(*views("output_text", '{"revision":650}'), FORMAT, {"revision": 650})
        self.assertEqual(result["value"], {"revision": 650})
        refused = record_output(*views("refusal", "Unable to read the document."), FORMAT, {"revision": 650})
        self.assertEqual(refused["outcome"], "refusal")
        self.assertNotIn("value", refused)

    def test_invalid_output_text_is_never_treated_as_a_refusal(self):
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            record_output(*views("output_text", "I refuse the task."), FORMAT, {"revision": 650})
        for payload in ('{"revision":false}', '{"revision":650,"revision":650}', '{"other":650}'):
            with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                record_output(*views("output_text", payload), FORMAT, {"revision": 650})

    def test_relabelled_events_or_altered_browser_text_fail(self):
        data, item = views("refusal", "Declined.")
        data["events"][0]["type"] = "response.output_text.done"
        with self.assertRaises(RuntimeError):
            record_output(data, item, FORMAT, {"revision": 650})
        data, item = views("refusal", "Declined.")
        item["content"][0]["text"] = '{"revision":650}'
        with self.assertRaises(RuntimeError):
            record_output(data, item, FORMAT, {"revision": 650})

    def test_response_requires_the_issued_schema_and_terminal_event(self):
        data, item = views("output_text", '{"revision":650}')
        data["response"]["text"]["format"]["strict"] = False
        with self.assertRaises(RuntimeError):
            record_output(data, item, FORMAT, {"revision": 650})
        data, item = views("output_text", '{"revision":650}')
        data["events"].pop()
        with self.assertRaises(RuntimeError):
            record_output(data, item, FORMAT, {"revision": 650})


class WorkflowPublicationTest(unittest.TestCase):
    @staticmethod
    def capture(revision=731, text=None):
        source = {"publication_revision": revision, "desired": "STOPPED"}
        if text is None:
            text = json.dumps({"publication_revision": revision})
        data, managed = views("output_text", text)
        browser = {**copy.deepcopy(managed), "type": "assistant_message"}
        schema = {"type": "object", "properties": {"publication_revision": {"type": "integer"}},
                  "required": ["publication_revision"], "additionalProperties": False}
        fmt = {"type": "json_schema", "schema": schema}
        data["request"]["text"]["format"] = {**fmt, "name": "agent_output", "strict": True}
        data.update(chatkit_thread_id="thread", own_input=[
            {"type": "function_call_output", "call_id": "call", "output": json.dumps(source)}])
        tool = {"type": "client_tool_call", "id": "item", "call_id": "call", "status": "completed",
                "name": "read_project_publication", "output": source.copy()}
        client = dict(revisionFormat=fmt, thread="thread", call="call", item="item",
                      answer=str(revision), answerText=text, final={"data": [copy.deepcopy(browser)]},
                      managementPage={"data": [managed]}, second=[
                          {"type": "thread.item.replaced", "item": tool},
                          {"type": "thread.item.done", "item": browser}])
        return data, client, source

    def test_revision_comes_from_tool(self):
        for revision in (375, 731):
            with self.subTest(revision=revision):
                result = workflow_publication_output(*self.capture(revision))
                self.assertEqual(result["value"], {"publication_revision": revision})

    def test_wrong_and_ambiguous_replies_rejected(self):
        for text in ('{"publication_revision":510}', '{"publication_revision":"731"}',
                     '{"publication_revision":false}', '{"publication_revision":731,"extra":0}',
                     '{"publication_revision":1,"publication_revision":731}', 'The answer is 731'):
            with self.subTest(text=text), self.assertRaises((ValueError, RuntimeError)):
                workflow_publication_output(*self.capture(text=text))

    def test_cross_thread_call_and_changed_page_rejected(self):
        for mutation in ("thread", "call", "page"):
            data, client, source = self.capture()
            if mutation == "page":
                client["final"]["data"][0]["content"][0]["text"] = "731"
            else:
                client[mutation] = "other"
            with self.subTest(mutation=mutation), self.assertRaises(RuntimeError):
                workflow_publication_output(data, client, source)
