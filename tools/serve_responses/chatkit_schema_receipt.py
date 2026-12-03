"""Check a single-field release lookup in the durable Responses and ChatKit views."""
import json

from tools.serve_responses.agent_program_receipt import digest
from tools.serve_service.package import require


def message_output(data, browser_item):
    """Read a single native segment and verify its matching browser and terminal views."""
    response = data["response"]
    require(response["status"] == "completed" and data["events_retained"] is True,
            "the original terminal response and events are required")
    messages = [item for item in response["output"]
                if item["type"] == "message" and item["role"] == "assistant"]
    require(len(messages) == 1 and len(messages[0]["content"]) == 1,
            "expected one assistant output segment")
    message = messages[0]
    part = message["content"][0]
    kind = part["type"]
    require(kind in ("output_text", "refusal"), "wrong durable output type")
    key = "text" if kind == "output_text" else "refusal"
    value = part.get(key)
    require(isinstance(value, str) and value and browser_item["type"] == "chatkit.assistant_message" and
            browser_item["id"] == message["id"] and len(browser_item["content"]) == 1 and
            browser_item["content"][0]["type"] == "output_text" and browser_item["content"][0]["text"] == value,
            "browser and durable message are different")
    events = data["events"]
    endings = [event for event in events if event.get("item_id") == message["id"] and
               event["type"] in ("response.output_text.done", "response.refusal.done")]
    require(len(endings) == 1 and endings[0]["type"] == "response." + kind + ".done" and
            endings[0]["content_index"] == 0 and endings[0].get(key) == value and
            events[-1]["type"] == "response.completed" and events[-1]["response"]["id"] == response["id"],
            "the terminal event does not confirm the stored output kind and content")
    return dict(outcome=kind, content_sha256=digest(value.encode()),
                item=message["id"], response=response["id"]), value


def record_output(data, browser_item, issued_format, expected):
    """Distinguish a typed refusal from malformed output that merely looks like one."""
    response = data["response"]
    require(response["text"] == data["request"]["text"] and
            response["text"]["format"] == {**issued_format, "name": "agent_output", "strict": True},
            "the persisted request or Response lost the issued strict format")
    result, value = message_output(data, browser_item)
    if result["outcome"] == "refusal":
        return result
    try:
        pairs = json.loads(value, object_pairs_hook=list)
    except ValueError as error:
        raise ValueError("a structured output_text reply contains invalid JSON") from error
    require(len(expected) == 1, "expected one field in the release record")
    # Use key-value pairs so a repeated key cannot conceal an extra value.
    require(isinstance(pairs, list) and len(pairs) == 1 and isinstance(pairs[0], tuple) and
            list(expected.items()) == pairs and not isinstance(pairs[0][1], bool),
            "the generated JSON did not return the requested release record field")
    return {**result, "value": expected}
