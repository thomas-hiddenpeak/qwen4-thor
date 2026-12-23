"""Check a single-field release lookup in the durable Responses and ChatKit views."""
import json

from tools.serve_responses.agent_program_receipt import digest
from tools.serve_service.package import require


def record_output(data, browser_item, issued_format, expected):
    """Distinguish a typed refusal from malformed output that merely looks like one."""
    response = data["response"]
    require(response["status"] == "completed" and data["events_retained"] is True,
            "the original terminal response and events are required")
    require(response["text"] == data["request"]["text"] and
            response["text"]["format"] == {**issued_format, "name": "agent_output", "strict": True},
            "the persisted request or Response lost the issued strict format")
    messages = [item for item in response["output"]
                if item["type"] == "message" and item["role"] == "assistant"]
    require(len(messages) == 1 and len(messages[0]["content"]) == 1,
            "expected one assistant output segment for the release query")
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
    result = dict(outcome=kind, content_sha256=digest(value.encode()), item=message["id"], response=response["id"])
    if kind == "refusal":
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


def workflow_publication_output(data, client, publication):
    """Verify that a browser workflow carried one real tool result to its typed reply."""
    revision = publication["publication_revision"]
    require(type(revision) is int, "the source publication revision must be an integer")
    expected = {"publication_revision": revision}
    schema = {"type": "object", "properties": {"publication_revision": {"type": "integer"}},
              "required": ["publication_revision"], "additionalProperties": False}
    issued = {"type": "json_schema", "schema": schema}
    require(client["revisionFormat"] == issued and data["chatkit_thread_id"] == client["thread"],
            "the response belongs to a different workflow or output contract")
    own = data["own_input"]
    require(len(own) == 1 and own[0].get("type") == "function_call_output" and
            own[0].get("call_id") == client["call"] and json.loads(own[0]["output"]) == publication,
            "the stored tool result differs from the source publication")
    items = [event["item"] for event in client["second"] if event["type"] == "thread.item.replaced"
             and event["item"]["type"] == "client_tool_call"]
    require(len(items) == 1 and items[0]["name"] == "read_project_publication" and
            items[0]["status"] == "completed" and items[0]["id"] == client["item"] and
            items[0]["call_id"] == client["call"] and items[0]["output"] == publication,
            "the browser did not complete the original publication call")
    messages = [e["item"] for e in client["second"] if e["type"] == "thread.item.done"
                and e["item"]["type"] == "assistant_message"]
    require(len(messages) == 1, "expected one terminal browser message")
    message = messages[0]
    def page_message(key, kind):
        items = [item for item in client[key]["data"] if item["id"] == message["id"]]
        require(len(items) == 1 and items[0]["type"] == kind and
                items[0]["content"] == message["content"],
                "the terminal browser message differs from its persisted page")
        return items[0]

    require(client["answerText"] == "".join(part["text"] for part in message["content"]),
            "the client changed the generated text")
    page_message("final", "assistant_message")
    managed = page_message("managementPage", "chatkit.assistant_message")
    outcome = record_output(data, managed, issued, expected)
    require(outcome["outcome"] == "output_text" and client["answer"] == str(revision),
            "the workflow did not return the source revision")
    return outcome
