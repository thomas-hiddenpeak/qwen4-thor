"""Inputs for identity and multi-agent message boundary checks."""
from copy import deepcopy


def batches():
    call = dict(type="function_call", name="read", arguments="{}", call_id="call_1")
    result = dict(type="function_call_output", call_id="call_1", output="42")
    part = dict(type="output_text", text="中🌱", annotations=[])
    message = dict(type="message", role="assistant", status="completed", content=[part])
    # The in-process fixture keeps the same isolated store for this sequence.
    yield "seed", [dict(message, id="saved")]
    yield "reference", [dict(id="saved")]
    yield "implicit", [call, result]
    yield "paired", [dict(call, id="one"), dict(result, id="two")]
    yield "same_call_id", [dict(call, id="call_1"), dict(result, id="answer")]
    yield "different_case", [dict(call, id="C"), dict(result, id="c")]
    yield "limit", [dict(call, id="Z" * 128), dict(result, id="item_2")]
    yield "opaque_text", [dict(call, id="data_a"), dict(result, id="data_b", output='{"id":"data_a"}')]
    yield "repeated_item", [dict(call, id="both"), dict(result, id="both")]
    yield "reference_pair", [dict(id="saved"), dict(id="saved")]
    yield "reference_null", [dict(type=None, id="saved"), dict(type="item_reference", id="saved")]
    yield "reference_message", [dict(id="saved"), dict(message, id="saved")]
    yield "message_reference", [dict(message, id="saved"), dict(type="item_reference", id="saved")]
    yield "reference_call", [dict(id="saved"), dict(call, id="saved"), result]
    yield "reference_result", [dict(id="saved"), call, dict(result, id="saved")]
    for name, invalid in (("empty", ""), ("slash", "a/b"), ("unicode", "图"), ("long", "a"*129),
                          ("newline", "item\n")):
        yield name, [dict(call, id=invalid), result]
        yield "ref_" + name, [dict(type="item_reference", id=invalid)]


def agents():
    ref = dict(type="url_citation", title="source", url="doc:a", start_index=1, end_index=2)
    content = dict(type="output_text", text="中🌱", annotations=[ref])
    msg = dict(id="msg_a", type="message", role="assistant", status="completed",
               agent=dict(agent_name="reviewer"), content=[content])
    token = dict(bytes=[97], token="a", logprob=-0.1, top_logprobs=[])
    yield "omitted", msg
    for name, value in (("null", None), ("empty", []), ("valid", [token]),
                        ("byte", [dict(token, bytes=[256])]), ("score", [dict(token, logprob=1)])):
        yield name, dict(msg, content=[dict(content, logprobs=value)])
    yield "bounds", dict(msg, content=[dict(content, annotations=[dict(ref, end_index=3)])])
    mixed = deepcopy(msg)
    mixed["content"].append(dict(type="refusal", refusal="no"))
    yield "mixed", mixed
