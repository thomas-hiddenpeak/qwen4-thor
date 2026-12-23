"""Compare the browser's terminal events with their original persistent Responses."""
from tools.serve_responses.agent_program_receipt import digest, only, stored
from tools.serve_service.package import require


def terminal_history(objects, sdk, output_limit):
    """Verify five actual model turns and the ownership of the two continuations."""
    turns = sdk["turns"]

    def read(owner, kind, identifier):
        return stored(objects, digest(("client:" + owner).encode()), kind, identifier)

    def response(owner, thread_id, response_id):
        record = read(owner, "response", response_id)
        item = record["response"]
        require(record["chatkit_thread_id"] == thread_id and item["id"] == response_id,
                "Response belongs to another thread")
        return item

    def latest(owner, thread_id):
        thread = read(owner, "chatkit_thread", thread_id)
        rid = thread["last_response"]
        require(not thread.get("pending_response") and thread["checked_client_calls_for"] == rid,
                "thread has not reconciled its terminal Response")
        return response(owner, thread_id, rid)

    def public_text(item):
        return ["".join(part["text"] for part in message["content"] if part["type"] == "output_text")
                for message in item["output"] if message["type"] == "message"
                and message.get("role") == "assistant"]

    text_thread = turns["limitedText"]["thread"]
    cut_thread = turns["limitedCall"]["thread"]
    tool_thread = turns["confirmed"]["thread"]
    text = latest("limited", text_thread)
    follow = latest("limited", cut_thread)
    answer = latest("alpha", tool_thread)
    cut = response("limited", cut_thread, follow["previous_response_id"])
    ready = response("alpha", tool_thread, answer["previous_response_id"])
    require(len({v["id"] for v in (text, cut, follow, ready, answer)}) == 5,
            "expected five different generations")
    for item in (text, cut):
        require(item["status"] == "incomplete" and item["incomplete_details"]["reason"] == "max_output_tokens"
                and 0 < item["usage"]["output_tokens"] <= output_limit,
                "persistent Response does not confirm an output cutoff")
    require(all(v["status"] == "completed" for v in (ready, follow, answer)),
            "a continuation or the confirmed call did not complete")
    require(public_text(text) == turns["limitedText"]["partial"] and
            [s.strip() for s in public_text(follow)] == [turns["limitedCall"]["continuation"]] and
            [s.strip() for s in public_text(answer)] == [turns["confirmed"]["answer"]],
            "stored text differs from what the browser received")
    partial = only(cut["output"], "function_call")
    confirmed = only(ready["output"], "function_call")
    require(partial["status"] == "incomplete" and confirmed["status"] == "completed" and
            partial["name"] == confirmed["name"] == "read_release" and
            confirmed["id"] == turns["confirmed"]["item"] and
            confirmed["call_id"] == turns["confirmed"]["call"],
            "the published tool call does not match the model's confirmed item")
    return dict(limited_text=text["id"], limited_call=cut["id"], limited_next=follow["id"],
                confirmed=ready["id"], answer=answer["id"], partial_item=partial["id"],
                partial_call_id=partial["call_id"], partial_arguments=partial["arguments"],
                partial_output_tokens=cut["usage"]["output_tokens"], confirmed_call_id=confirmed["call_id"],
                cutoff_text_tokens=text["usage"]["output_tokens"])
