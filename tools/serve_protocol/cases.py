"""Reviewed positive/negative input contracts, independent of schema execution."""
from copy import deepcopy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEX = "a" * 64
EMPTY = dict(type="object", properties={}, required=[], additionalProperties=False)


def base():
    return dict(messages=[dict(role="user", content="q")], enable_thinking=False)


def tool(name="read", *, strict=False, parameters=None):
    return dict(type="function", function=dict(name=name, strict=strict,
        parameters=deepcopy(EMPTY if parameters is None else parameters)))


def history():
    return dict(messages=[dict(role="user", content="q"), dict(role="assistant",
        content=None, tool_calls=[dict(id="a", type="function", function=dict(
            name="read", arguments="{}")), dict(id="b", type="function",
            function=dict(name="read", arguments={}))]),
        dict(role="tool", tool_call_id="b", content="second"),
        dict(role="tool", tool_call_id="a", content="first")], enable_thinking=False)


def history_boundaries():
    """Expected Chat history shapes and the next turn's tool dialect."""
    rows = {}
    call = dict(id="call_1", type="function",
                function=dict(name="read", arguments='{"key":"页"}'))
    custom = dict(id="call_2", type="custom",
                  custom=dict(name="lookup", input="value\n"))
    result = dict(role="tool", tool_call_id="call_1", content="ok")
    old = dict(role="function", name="read", content=None)
    audio = dict(id="audio_saved")

    def add(name, message, *outputs, accepted=True, lookup=False,
            legacy=False, parallel=True, **options):
        messages = [dict(role="user", content="first"),
                    dict(role="assistant", **message), *outputs,
                    dict(role="user", content="next")]
        rows[name] = dict(body=dict(model="qwen3.8-flash-next", messages=messages,
                                    **options), accepted=accepted, lookup=lookup,
                          plan=dict(legacy_output=legacy, parallel_tool_calls=parallel))

    add("no-content", {}, accepted=False)
    add("null-content", dict(content=None, name=None, refusal=None, tool_calls=None))
    add("empty-text", dict(content="", audio=None, tool_calls=[]))
    add("no-payload", dict(audio=None, tool_calls=[], function_call=None,
                           refusal=None), accepted=False)
    add("refusal", dict(refusal="no"))
    add("refusal-parts", dict(content=[dict(type="refusal", refusal="no"),
                                      dict(type="text", text="explanation")]))
    add("omitted-call", dict(tool_calls=[call]), result)
    add("reordered", dict(content=None, tool_calls=[call, custom]),
        dict(result, tool_call_id="call_2", content="custom"), result)
    add("foreign-id", dict(tool_calls=[call]), dict(result, tool_call_id="other"),
        accepted=False)
    add("duplicate-id", dict(tool_calls=[call, call]), result, accepted=False)
    add("null-result", dict(tool_calls=[call]), dict(result, content=None), accepted=False)
    add("rejected-args", dict(tool_calls=[dict(call, function=dict(
        name="read", arguments="not JSON"))]), dict(result, content="rejected"))
    add("legacy-history", dict(function_call=call["function"], tool_calls=[]), old)
    add("wrong-name", dict(function_call=call["function"]), dict(old, name="other"),
        accepted=False)
    add("audio-only", dict(audio=audio), lookup=True)
    add("audio-with-tool", dict(audio=audio, content=None, tool_calls=[call]), result,
        lookup=True)
    add("bad-audio-id", dict(audio=dict(id="audio_")), accepted=False)
    add("extra-audio-field", dict(audio=dict(audio, transcript="hidden")), accepted=False)
    # A historical call must not select the output dialect for this turn.
    prior = dict(function_call=call["function"], content=None, tool_calls=None)
    defs = [dict(name="read")]
    add("null-legacy", prior, old, functions=None, function_call=None)
    add("legacy-default", prior, old, functions=defs, tools=None, tool_choice=None,
        legacy=True, parallel=False)
    add("legacy-parallel", prior, old, functions=defs, parallel_tool_calls=True)
    add("modern-single", prior, old, tools=[tool()], parallel_tool_calls=False,
        parallel=False)
    add("null-parallel", prior, old, functions=defs, parallel_tool_calls=None, accepted=False)
    add("null-choice", prior, old, tools=[tool()], tool_choice=None, accepted=False)
    return rows


def cases():
    rows = []

    def add(name, request, expected=True, *, field=None, semantic=False, raw=None, **config):
        rows.append(dict(id=name, expected=expected,
            shape_expected=None if semantic else expected, field=field,
            fixture=dict(raw=json.dumps(request, ensure_ascii=False, separators=(",", ":"))
                         if raw is None else raw, **config)))

    for label, options in [('empty', {}), ('implicit', dict(mode='implicit')),
                           ('explicit', dict(mode='explicit', ttl='30m'))]:
        add('chat-cache-options-'+label, dict(base(), prompt_cache_options=options))
    for label, options in [('null', None), ('ttl-12h', dict(ttl='12h')),
                           ('mode-null', dict(mode=None)), ('prewarm', dict(prewarm=False)),
                           ('comparison', dict(comparison_response_id=None))]:
        add('chat-cache-options-'+label, dict(base(), prompt_cache_options=options),
            False, field='prompt_cache_options')
    for role in ('developer', 'system', 'user', 'assistant'):
        add('chat-cache-marker-'+role, dict(base(), messages=[dict(role=role,
            content=[dict(type='text', text='q', prompt_cache_breakpoint=dict(
                mode='explicit', ttl='12h'))])]))
    for label, marker in [('null', None), ('empty', {}), ('bad-mode', dict(mode='auto')),
                          ('ttl-null', dict(mode='explicit', ttl=None)),
                          ('unknown', dict(mode='explicit', other=0))]:
        add('chat-cache-marker-'+label, dict(base(), messages=[dict(role='user',
            content=[dict(type='text', text='q', prompt_cache_breakpoint=marker)])]),
            False, field='messages')
    marked = dict(base(), messages=[dict(role='user', content=[dict(type='text', text='q',
        prompt_cache_breakpoint=dict(mode='explicit'))])])
    add('chat-cache-marker-default', marked)
    add('chat-cache-marker-native-conflict', dict(marked, prefix_cache_scope=HEX),
        False, field='prefix_cache_scope', prefix_cache=True)
    add('chat-cache-options-native-conflict', dict(base(), prefix_cache_scope=HEX,
        prompt_cache_options={}), False, field='prefix_cache_scope', prefix_cache=True)

    custom_ref = dict(type="custom", custom=dict(name="read"))
    for tier in ["auto", "default", "flex", "scale", "priority", "fast", None]:
        add("attribution-tier-"+str(tier),dict(base(),service_tier=tier))
    for label,value in [("null",None),("empty",""),("unicode128","用"*128)]:
        add("attribution-id-"+label,dict(base(),safety_identifier=value))
    for label,value in [("unicode129","用"*129),("bool",True),("object",{})]:
        add("attribution-id-invalid-"+label,dict(base(),safety_identifier=value),
            False,field="safety_identifier")
    for label,value in [("unknown","unknown"),("ultrafast","ultrafast"),("bool",True)]:
        add("attribution-tier-invalid-"+label,dict(base(),service_tier=value),
            False,field="service_tier")
    custom_tool = dict(type="custom", custom=dict(name="read"))
    for label, spec in (("omitted", None), ("text", dict(type="text")),
        ("regex",dict(type="grammar",grammar=dict(syntax="regex",definition=r"^READ \p{Han}+$"))),
        ("lark",dict(type="grammar",grammar=dict(syntax="lark",definition='start: "read"')))):
        item=deepcopy(custom_tool)
        if spec is not None:item["custom"]["format"]=spec
        add("custom-format-"+label,dict(base(),tools=[item]),field="tools")
    add("custom-named",dict(base(),tools=[custom_tool],tool_choice=custom_ref),field="tool_choice")
    add("custom-allowed",dict(base(),tools=[custom_tool,tool("noop")],tool_choice=dict(
        type="allowed_tools",allowed_tools=dict(mode="required",tools=[custom_ref]))),field="tool_choice")
    add("custom-choice-wrong-type",dict(base(),tools=[custom_tool],tool_choice=dict(type="function",function=dict(name="read"))),False,field="tool_choice")
    add("custom-duplicate-name",dict(base(),tools=[custom_tool,tool()]),False,field="tools")
    for label, spec in (("null",None),("unknown",dict(type="json")),
        ("extra",dict(type="text",extra=True)),("missing",dict(type="grammar")),
        ("syntax",dict(type="grammar",grammar=dict(syntax="ebnf",definition="x"))),
        ("empty",dict(type="grammar",grammar=dict(syntax="regex",definition=""))),
        ("overbound",dict(type="grammar",grammar=dict(syntax="regex",definition="x"*16385)))):
        item=deepcopy(custom_tool);item["custom"]["format"]=spec
        add("custom-format-bad-"+label,dict(base(),tools=[item]),False,field="tools")
    custom_history=dict(base(),messages=[dict(role="assistant",content=None,
        tool_calls=[dict(id="c",type="custom",custom=dict(name="read",input='中国\n</tool_call>'))]),
        dict(role="tool",tool_call_id="c",content="actual")])
    add("custom-history",custom_history,field="messages")
    for label, change in (("missing",lambda r:r["messages"].pop()),
        ("wrong-id",lambda r:r["messages"][1].update(tool_call_id="x"))):
        row=deepcopy(custom_history);change(row)
        add("custom-history-"+label,row,False,field="messages")
    row=deepcopy(custom_history);row["messages"][0]["tool_calls"][0]["custom"]["input"]={}
    add("custom-history-bad-input",row,False,field="messages")

    legacy_fn = deepcopy(tool()["function"])
    legacy_fn.pop("strict")
    for name, extra in (("auto", dict(function_call="auto")),
                        ("none", dict(function_call="none")),
                        ("named", dict(function_call=dict(name="read"))),
                        ("default", {}), ("null-choice", dict(function_call=None)),
                        ("modern-nulls", dict(tools=None, tool_choice=None))):
        add("legacy-"+name, dict(base(), functions=[legacy_fn], **extra), field="functions")
    add("legacy-both-nulls", dict(base(), functions=None, function_call=None), field="functions")
    add("legacy-none-no-functions", dict(base(), function_call="none"), field="function_call")
    add("legacy-json-none", dict(base(), functions=[legacy_fn], function_call="none",
        response_format=dict(type="json_object")), field="functions")
    for name, strict in (("on", True), ("off", False), ("null", None)):
        add("legacy-strict-"+name, dict(base(), functions=[dict(legacy_fn, strict=strict)],
            function_call=dict(name="read")), field="functions")
    add("legacy-strict-open-schema", dict(base(), functions=[dict(legacy_fn, strict=True,
        parameters=dict(EMPTY, additionalProperties=True))]), False, field="functions")
    add("legacy-strict-bad-type", dict(base(), functions=[dict(legacy_fn, strict="true")]),
        False, field="functions")
    for name, functions in (("empty", []), ("too-many", [legacy_fn]*129),
                            ("scalar", 3), ("bad-name", [dict(name="bad name")]),
                            ("bad-parameters", [dict(name="read", parameters=3)]),
                            ("unknown-field", [dict(legacy_fn, extra=1)])):
        add("legacy-functions-"+name, dict(base(), functions=functions), False, field="functions")
    for name, extra in (("default", {}), ("auto", dict(function_call="auto")),
                        ("named", dict(function_call=dict(name="read"))),
                        ("none", dict(function_call="none")),
                        ("modern-nulls", dict(tools=None, tool_choice=None))):
        add("legacy-parallel-"+name, dict(base(), functions=[legacy_fn],
                                         parallel_tool_calls=True, **extra), field="functions")
    add("legacy-parallel-strict", dict(base(), functions=[dict(legacy_fn, strict=True)],
        parallel_tool_calls=True, stream=True), field="functions")
    add("legacy-serial-explicit", dict(base(), functions=[legacy_fn],
        parallel_tool_calls=False), field="functions")
    for name, extra in (("parallel-null", dict(parallel_tool_calls=None)),
                        ("parallel-int", dict(parallel_tool_calls=1)),
                        ("parallel-string", dict(parallel_tool_calls="true")),
                        ("parallel-mixed", dict(parallel_tool_calls=True, tools=[])),
                        ("tools", dict(tools=[])), ("choice", dict(tool_choice="auto")),
                        ("required", dict(function_call="required")),
                        ("bad-choice", dict(function_call=dict(name="read", extra=1))),
                        ("unparsed", dict(parse_response=False)),
                        ("prediction", dict(prediction=dict(type="content", content="x")))):
        add("legacy-conflict-"+name, dict(base(), functions=[legacy_fn], **extra), False, field="functions")
    # Preserve the case IDs used for earlier comparisons. These controls now
    # participate in final-frame validation, including on the legacy wire.
    add("legacy-conflict-stop", dict(base(), functions=[legacy_fn], stop="END"), field="functions")
    add("legacy-conflict-json", dict(base(), functions=[legacy_fn],
        response_format=dict(type="json_object")), field="functions")
    add("legacy-invalid-stop", dict(base(), functions=[legacy_fn], stop=12), False, field="functions")
    add("legacy-invalid-format", dict(base(), functions=[legacy_fn],
        response_format=dict(type="unknown")), False, field="functions")
    add("legacy-unknown-choice", dict(base(),functions=[legacy_fn],
        function_call=dict(name="missing")), False, field="function_call")
    legacy_history = dict(messages=[dict(role="assistant", function_call=dict(name="read",arguments="{}")),
        dict(role="function",name="read",content="record")],enable_thinking=False)
    add("legacy-history",legacy_history,field="messages")
    add("legacy-parallel-history", dict(legacy_history, functions=[legacy_fn],
        parallel_tool_calls=True), field="messages")
    null_result=deepcopy(legacy_history);null_result["messages"][1]["content"]=None
    add("legacy-history-null-result",null_result,field="messages")
    add("legacy-history-modern-controls",dict(legacy_history,tools=[tool()]),field="messages")
    for label,modify in (("wrong-name",lambda r:r["messages"][1].update(name="wrong")),
        ("orphan",lambda r:r["messages"].pop(0)),
        ("missing",lambda r:r["messages"].pop())):
        row=deepcopy(legacy_history);modify(row)
        add("legacy-history-"+label,row,False,field="messages")
    # A rejected argument string can be quoted in history for correction.
    # It is never a newly executable tool plan.
    for name, args, accepted in (("bad-json", "[1]", True), ("array", [1], False)):
        row = deepcopy(legacy_history)
        row["messages"][0]["function_call"]["arguments"] = args
        add("legacy-history-"+name, row, accepted, field="messages")
    empty = deepcopy(legacy_history)
    empty["messages"][0]["tool_calls"] = []
    add("legacy-history-empty-call-list", empty, field="messages")
    for suffix, call in (("mixed-message", dict(type="function",
                            function=dict(name="read", arguments="{}"))),
                         ("mixed-custom", dict(type="custom",
                            custom=dict(name="lookup", input="x")))):
        both = deepcopy(legacy_history)
        both["messages"][0]["tool_calls"] = [dict(call, id="modern")]
        add("legacy-history-" + suffix, both, False, field="messages")

    references = [dict(type="function", function=dict(name="read"))]
    def allowed(mode="auto", refs=None):
        return dict(type="allowed_tools", allowed_tools=dict(mode=mode,
            tools=deepcopy(references if refs is None else refs)))
    for mode in ("auto", "required"):
        add("allowed-tools-"+mode, dict(base(), tools=[tool(),tool("noop")],
            tool_choice=allowed(mode)), field="tool_choice")
    add("allowed-tools-empty-auto", dict(base(), tool_choice=allowed(refs=[])), field="tool_choice")
    add("allowed-tools-empty-required", dict(base(), tools=[tool()],
        tool_choice=allowed("required",[])), False, field="tool_choice")
    for name,choice in (("mode",allowed("none")),
        ("missing",dict(type="allowed_tools")),
        ("scalar",dict(type="allowed_tools",allowed_tools=1)),
        ("missing-list",dict(type="allowed_tools",allowed_tools=dict(mode="auto"))),
        ("ref-type",allowed(refs=[dict(type="other",function=dict(name="read"))])),
        ("ref-fields",allowed(refs=[dict(type="function",function=dict(name="read",extra=1))]))):
        add("allowed-tools-bad-"+name, dict(base(),tools=[tool()],tool_choice=choice),
            False,field="tool_choice")
    for name,refs in (("unknown",[dict(type="function",function=dict(name="absent"))]),
                       ("duplicate",references*2)):
        add("allowed-tools-"+name,dict(base(),tools=[tool()],tool_choice=allowed(refs=refs)),
            False,field="tool_choice")

    prediction = dict(type="content", content="ok")
    for label, value in (("string", prediction), ("empty", dict(type="content", content="")),
            ("parts", dict(type="content", content=[dict(type="text", text="a"), dict(type="text", text="b")]))):
        add("prediction-"+label, dict(base(), prediction=value), field="prediction")
    for label, value in (("scalar", 1), ("missing-type", dict(content="a")),
            ("wrong-type", dict(type="other", content="a")), ("missing-content", dict(type="content")),
            ("empty-parts", dict(type="content", content=[])),
            ("bad-part", dict(type="content", content=[dict(type="text", text=4)])),
            ("unknown", dict(type="content", content="a", extra=True))):
        add("prediction-"+label, dict(base(), prediction=value), False, field="prediction")
    for key,value in (("n", 2), ("logprobs", True), ("presence_penalty", 0.5),
            ("frequency_penalty", 1), ("tools", [tool()]), ("max_completion_tokens", 4)):
        add("prediction-conflict-"+key, dict(base(), prediction=prediction, **{key:value}), False, field="prediction")
    add("prediction-negative-penalties", dict(base(), prediction=prediction,
        frequency_penalty=-1, presence_penalty=-2, max_tokens=8), field="prediction")
    add("prediction-null-with-sampling", dict(base(), prediction=None, n=2, logprobs=True), field="prediction")

    values = dict(model="qwen3.8-flash-next", prompt="q", messages=base()["messages"],
        max_tokens=2, max_completion_tokens=2, stream=True,
        stream_options=dict(include_usage=True), request_id="client-1", cancel_token=HEX,
        request_timeout_ms=500, tools=[tool()], functions=[legacy_fn], function_call="auto",
        chat_template_kwargs=dict(enable_thinking=False),
        enable_thinking=False, preserve_thinking=True, reasoning_effort="low", verbosity="low",
        add_vision_id=True, reasoning_field="reasoning", include_reasoning=False,
        thinking_token_budget=1, temperature=0, top_p=1, n=1, frequency_penalty=0,
        presence_penalty=0, repetition_penalty=1, seed=42, stop="END", logprobs=False,
        prediction=dict(type="content", content="ok"),
        top_logprobs=0, logit_bias={}, response_format=dict(type="json_object"), user="audit",
        session_id=HEX, prefix_cache_scope=HEX, prefix_cache_write_tokens=1024,
        parse_response=False, tool_choice="auto", parallel_tool_calls=False)
    nulls = {"max_tokens", "max_completion_tokens", "stream", "stream_options", "tools",
        "thinking_token_budget", "temperature", "top_p", "n", "frequency_penalty",
        "presence_penalty", "seed", "stop", "logprobs", "top_logprobs", "logit_bias",
        "response_format", "user", "prediction", "functions", "function_call",
        "reasoning_effort", "verbosity"}
    for field, valid in values.items():
        request, config = base(), {}
        if field == "top_logprobs":
            request["logprobs"] = True
        if field == "stream_options":
            request["stream"] = True
        if field == "prompt":
            request = {}
        if field in ("request_id", "cancel_token"):
            request.update(request_id="client-1", cancel_token=HEX)
        if field in ("session_id", "prefix_cache_scope", "prefix_cache_write_tokens"):
            config = dict(session_cache=True, prefix_cache=True)
        if field == "prefix_cache_write_tokens":
            request["prefix_cache_scope"] = HEX
        for label, value, accepted in (("valid", valid, True), ("null", None, field in nulls),
                                        ("wrong-shape", {"unexpected": True}, False)):
            body = dict(request, **{field: value})
            add(field+"-"+label, body, accepted, field=field, **config)
        request.pop(field, None)
        add(field+"-omitted", request, field not in ("messages", "prompt", "request_id", "cancel_token"),
            field=field, **config)
    for effort in ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'):
        add('chat-style-effort-'+effort, dict(base(), reasoning_effort=effort))
        add('chat-style-nested-'+effort,
            dict(base(), chat_template_kwargs=dict(reasoning_effort=effort)))
    for style in ('medium', 'high'):
        add('chat-style-verbosity-'+style, dict(base(), verbosity=style))
    for padding in (True, False):
        add('chat-style-padding-'+str(padding), dict(base(), stream=True,
            stream_options=dict(include_usage=True, include_obfuscation=padding)))
    add('chat-style-stream-options-without-stream', dict(base(), stream_options={}), False)
    add('chat-style-null-padding', dict(base(), stream=True,
        stream_options=dict(include_obfuscation=None)), False)
    for key, candidates in {
        "temperature": [(-0.1, False), (0.5, True), (2, True), (2.1, False)],
        "top_p": [(0, True), (0.5, True), (1, True), (1.1, False)],
        "n": [(2, True), (128, True), (129, False), (1.1, False)],
        "presence_penalty": [(-2, True), (2, True), (2.1, False)],
        "frequency_penalty": [(-2, True), (2, True), (-2.1, False)],
    }.items():
        for index, (value, accepted) in enumerate(candidates):
            add(f"sampling-{key}-{index}", dict(base(), **{key: value}), accepted)
    add("sampling-logprobs-top20", dict(base(), logprobs=True, top_logprobs=20))
    add("sampling-top-without-logprobs", dict(base(), top_logprobs=0), False)
    add("sampling-top21", dict(base(), logprobs=True, top_logprobs=21), False)
    add("sampling-bias", dict(base(), logit_bias={"22": 100, "0": -100}))
    add("sampling-bias-alias", dict(base(), logit_bias={"1": 1, "01": 2}), False)
    add("sampling-bias-oov", dict(base(), logit_bias={"100": 0}), False, semantic=True, token_vocab=100)
    add("sampling-seed-int64-exponent", None, True,
        raw=json.dumps(base())[:-1]+',"seed":9.223372036854775807e18}')
    add("sampling-underflow", None, False, semantic=True,
        raw=json.dumps(base())[:-1]+',"temperature":1e-400}')
    add("root-array", [], False)
    add("unknown-field", dict(base(), unknown=True), False)
    add("both-inputs", dict(base(), prompt="q"), False)
    add("raw-template-option", dict(prompt="q", enable_thinking=False), False)
    add("raw-null-thinking-budget", dict(prompt="q", thinking_token_budget=None))
    add("raw-active-thinking-budget", dict(prompt="q", thinking_token_budget=0), False)
    add("raw-unparsed", dict(prompt="q", parse_response=False))
    add("raw-parsed", dict(prompt="q", parse_response=True), False)
    add("limit-both-active", dict(base(), max_tokens=1, max_completion_tokens=2), False)
    for left, right in ((None, 2), (2, None), (None, None)):
        add(f"limit-null-alias-{left}-{right}", dict(base(), max_tokens=left, max_completion_tokens=right))
    for key, numbers in (("max_completion_tokens", (0, 1, 2147483647, 2147483648)),
                         ("thinking_token_budget", (-1, 0, 2147483647, 2147483648)),
                         ("request_timeout_ms", (0, 1, 10800000, 10800001)),
                         ("seed", (-9223372036854775809, -9223372036854775808, 9223372036854775807, 9223372036854775808))):
        for index, number in enumerate(numbers):
            add(f"{key}-edge-{index}", dict(base(), **{key: number}), index in (1, 2))
    for spelling, accepted in (("2.0", True), ("2e0", True), ("20e-1", True),
                               ("2.0000000000000000001", False), ("1.9999999999999999999", False)):
        raw = json.dumps(dict(base(), max_completion_tokens="NUMBER")).replace('"NUMBER"', spelling)
        add("exact-number-"+spelling, None, accepted, raw=raw)
    for raw in ('{"prompt":"q","prompt":"r"}', '{"prompt":"q","temperature":NaN}',
                '{"prompt":"q"} trailing', '{"prompt":"\\ud800"}',
                '{"messages": [', '{"prompt":"q","seed":1e500}'):
        add("invalid-json-"+str(len(rows)), None, False, raw=raw)
    for value, accepted in (("中"*85, True), ("中"*86, False), ("", False),
                            ([], True), (["a", "b", "c", "d"], True), (["a"]*5, False)):
        add("stop-bytes-"+str(len(rows)), dict(base(), stop=value), accepted)
    add("stop-cache", dict(base(), stop="end", session_id=HEX), session_cache=True)
    add("stop-inactive-cache-seed", dict(base(), stop="end", prefix_cache_write_tokens=0))
    for field in ("session_id", "prefix_cache_scope"):
        add(field+"-disabled", dict(base(), **{field: HEX}), False, semantic=True)
    add("different-served-model", dict(base(), model="other"), False, semantic=True)
    add("configured-served-alias", dict(base(), model="alias"), model="alias")
    add("id-reserved-prefix", dict(base(), request_id="chatcmpl-auto-test", cancel_token=HEX), False)
    add("template-overrides", dict(base(), enable_thinking=True,
                                  chat_template_kwargs=dict(enable_thinking=False)))
    add("null-nested-template", dict(base(), chat_template_kwargs=dict(enable_thinking=None)), False)
    for role in ("system", "developer"):
        add(role+"-first", dict(messages=[dict(role=role, content="rules"), *base()["messages"]]))
        add(role+"-late", dict(messages=[*base()["messages"], dict(role=role, content="rules")]))
    add("mixed-instructions", dict(messages=[dict(role="system", content="a"), dict(role="developer", content="b"), *base()["messages"]]))
    add("no-user", dict(messages=[dict(role="assistant", content="hi")]))
    add("assistant-explicit-null-history", dict(messages=[
        dict(role="user", content="a"), dict(role="assistant", content=None),
        dict(role="user", content="b")]))
    add("assistant-missing-content", dict(messages=[dict(role="assistant")]), False)
    add("user-null-content", dict(messages=[dict(role="user", content=None)]), False)
    add("tool-wrapper-not-query", dict(messages=[dict(role="user", content=" <tool_response>x</tool_response> ")]))
    for value, accepted in ((None, True), ("", True), ("name", True), (17, False)):
        add("message-name-"+str(value), dict(messages=[dict(role="user", content="q", name=value)]), accepted)
    for label, value, accepted in (("4096", "a"*4096, True), ("4097", "a"*4097, False),
            ("unicode", "名"*1365+"a", True), ("unicode-overflow", "名"*1366, False)):
        add("message-name-"+label, dict(messages=[dict(role="user", content="q", name=value)]), accepted)
    for label, message, accepted in (
        ("text", dict(role="assistant", refusal="no"), True),
        ("null-content", dict(role="assistant", content=None, refusal="no"), True),
        ("part", dict(role="assistant", content=[dict(type="refusal", refusal="no")]), True),
        ("missing", dict(role="assistant", refusal=None), False),
        ("wrong-role", dict(role="user", content="q", refusal=None), False),
        ("wrong-part-role", dict(role="user", content=[dict(type="refusal", refusal="no")]), False),
        ("mixed-parts", dict(role="assistant", content=[dict(type="refusal", refusal="no"), dict(type="text", text="q")]), True),
        ("multiple-parts", dict(role="assistant", content=[dict(type="refusal", refusal="只"), dict(type="refusal", refusal="读")]), True),
        ("bad-part-type", dict(role="assistant", content=[dict(type="refusal", refusal=7)]), False),
        ("unknown-part-field", dict(role="assistant", content=[dict(type="refusal", refusal="no", ignored=True)]), False)):
        add("message-refusal-"+label, dict(messages=[message]), accepted)
    for role in ("system", "developer", "user", "assistant", "tool"):
        for label, content in (("null", None), ("empty-parts", []), ("number", 4)):
            # Explicit null is valid for an assistant even without a call.
            # Omitting the field instead requires another assistant payload.
            add("message-content-"+role+"-"+label, dict(messages=[dict(role=role, content=content)]),
                role == "assistant" and content is None)
        add("message-content-"+role+"-missing", dict(messages=[dict(role=role)]), False)
    add("text-parts", dict(messages=[dict(role="user", content=[dict(text="q"), dict(type="text", text="more")])]))
    add("media-disabled", dict(messages=[dict(role="user", content=[dict(type="image_url", image_url=dict(url="AA=="))])]), False, semantic=True)
    for aliases, accepted in ((dict(reasoning="r", reasoning_content="r"), True),
                              (dict(reasoning=None, reasoning_content="r"), True),
                              (dict(reasoning="r", reasoning_content="different"), False)):
        add("reason-alias-"+str(len(rows)), dict(messages=[dict(role="assistant", content="a", **aliases), *base()["messages"]]), accepted)
    add("reason-on-user", dict(messages=[dict(role="user", content="q", reasoning=None)]), False)
    add("history-reordered", history())
    changed = history(); changed["messages"].pop()
    add("history-missing-result", changed, False)
    changed = history(); changed["messages"][2]["tool_call_id"] = "a"
    add("history-duplicate-result", changed, False)
    changed = history(); changed["messages"][2]["tool_call_id"] = "foreign"
    add("history-foreign-result", changed, False)
    changed = history(); changed["messages"][1]["tool_calls"][1]["id"] = "a"
    add("history-duplicate-call", changed, False)
    changed = history(); del changed["messages"][1]["tool_calls"][1]["id"]
    add("history-mixed-ids", changed, False)
    changed = history(); del changed["messages"][1]["tool_calls"][1]["type"]
    add("history-id-missing-type", changed, False)
    changed = history(); changed["messages"][2]["content"] = None
    add("history-null-result", changed, False)
    changed = history(); changed["messages"] += deepcopy(changed["messages"][1:])
    add("history-id-reused-next-batch", changed)
    # These calls carry IDs. Rejected argument strings must survive as text.
    for arguments, accepted in (("{}", True), ({}, True), ("[]", True),
        ('{"a":1,"a":2}', True), ('{"bad<name":1}', True), (None, False)):
        changed = history(); changed["messages"][1]["tool_calls"][0]["function"]["arguments"] = arguments
        add("history-args-"+str(len(rows)), changed, accepted)
    add("legacy-flat-history", dict(messages=[*base()["messages"], dict(role="assistant",
        tool_calls=[dict(name="read", arguments={})]), dict(role="tool", content="result")]))
    add("orphan-tool-id", dict(messages=[*base()["messages"], dict(role="tool", content="x", tool_call_id="a")]), False)
    add("tools-duplicate-names", dict(base(), tools=[tool(), tool()]), False)
    add("tools-unicode-name", dict(base(), tools=[tool("函"*85)]))
    add("tools-name-byte-overflow", dict(base(), tools=[tool("函"*86)]), False)
    advisory = dict(type="object", properties={}, unsupported="advisory")
    add("advisory-schema", dict(base(), tools=[tool(parameters=advisory)]))
    add("none-ignores-argument-schema", dict(base(), tools=[tool(strict=True, parameters=advisory)], tool_choice="none"))
    add("strict-compiles-schema", dict(base(), tools=[tool(strict=True, parameters=advisory)]), False)
    for choice in ("none", "required", dict(type="function", function=dict(name="read"))):
        add("tool-choice-"+str(len(rows)), dict(base(), tools=[tool()], tool_choice=choice))
    add("named-not-declared", dict(base(), tools=[tool()], tool_choice=dict(type="function", function=dict(name="other"))), False)
    add("required-no-tools", dict(base(), tool_choice="required"), False)
    add("strict-unparsed", dict(base(), tools=[tool(strict=True)], parse_response=False), False)
    add("none-backend-missing", dict(base(), tool_choice="none"), False, semantic=True, structured=False)
    add("none-stop", dict(base(), tool_choice="none", stop="END"))
    add("none-empty-stop", dict(base(), tool_choice="none", stop=[]))
    add("json-with-tools-auto", dict(base(), tools=[tool()], response_format=dict(type="json_object")))
    add("json-with-tools-none", dict(base(), tools=[tool()], response_format=dict(type="json_object"), tool_choice="none"))
    for schema, accepted in ((EMPTY, True), (dict(EMPTY, maximum=1), False),
        (dict(EMPTY, properties=dict(a=dict(type="string"))), True),
        (dict(EMPTY, properties=dict(a=dict(type="integer", enum=[1]))), True),
        (dict(type="object", properties={}, additionalProperties=True), False)):
        add("output-schema-"+str(len(rows)), dict(base(), response_format=dict(type="json_schema",
            json_schema=dict(name="answer", schema=schema))), accepted)
    schema = dict(EMPTY, properties=dict(a=dict(type="string")))
    add("strict-all-required", dict(base(), response_format=dict(type="json_schema",
        json_schema=dict(name="answer", strict=True, schema=schema))), False)
    xml = dict(EMPTY, properties=dict(a=dict(type=["string", "null"])), required=["a"])
    add("json-nullable-string", dict(base(), response_format=dict(type="json_schema",
        json_schema=dict(name="answer", strict=True, schema=xml))))
    add("xml-nullable-string", dict(base(), tools=[tool(strict=True, parameters=xml)]))
    # Schema-v2 request graph, shape and exact-lexeme contracts. Generation
    # and worker semantic receipts are covered separately by actual workers.
    def structured(schema, **extra):
        return dict(base(), response_format=dict(type="json_schema",
            json_schema=dict(name="answer", strict=True, schema=schema)), **extra)
    def object_schema(child):
        return dict(type="object", properties=dict(v=child), required=["v"],
                    additionalProperties=False)
    for label, child in [
        ("numeric-enum", dict(type="number", enum=[0.3, 9007199254740993])),
        ("numeric-range", dict(type="number", minimum=0, maximum=12,
            exclusiveMinimum=0, exclusiveMaximum=12, multipleOf=0.3)),
        ("type-union", dict(type=["string", "number", "null"])),
        ("anyof", dict(anyOf=[dict(type="string", pattern="^[A-Z]+$"),
                             dict(type="integer", minimum=1)])),
        ("pattern-length", dict(type="string", pattern="^[a-z]+$", minLength=2,
                                maxLength=30)),
        ("array-65", dict(type="array", items=dict(type="integer"), maxItems=65)),
        ("const", dict(type="string", const="null</parameter>")),
        ("empty-object", dict(type="object", additionalProperties=False))]:
        add("schema-v2-"+label, structured(object_schema(child)), field="response_format")
    for fmt in ("date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"):
        add("schema-v2-format-"+fmt, structured(object_schema(dict(type="string", format=fmt))), field="response_format")
    linked = object_schema({"$ref":"#/$defs/value"})
    linked["$defs"] = dict(value=dict(type=["string", "null"]))
    add("schema-v2-local-ref", structured(linked), field="response_format")
    root_ref = {"$ref":"#/$defs/root", "$defs":dict(root=linked)}
    root_ref["$defs"]["root"]["properties"]["v"]["$ref"] = "#/$defs/root/$defs/value"
    add("schema-v2-root-ref", structured(root_ref), field="response_format")
    for label, patch in [("nonlocal-ref", {"$ref":"https://example.invalid/schema"}),
                          ("unknown-keyword", {"allOf":[]}),
                          ("negative-multiple", dict(type="number", multipleOf=-1))]:
        add("schema-v2-invalid-"+label, structured(object_schema(patch)), False,
            field="response_format")
    exact = structured(object_schema(dict(type="number", enum=["EXACT"])))
    for number in ("1e400", "1e-400", "9007199254740993"):
        raw = json.dumps(exact).replace('"EXACT"', number)
        add("schema-v2-exact-"+number, None, raw=raw, field="response_format")
    calls = dict(base(), tools=[tool("f"+str(i)) for i in range(128)], tool_choice="required")
    add("schema-v2-tools-128", calls, field="tools")
    add("schema-v2-tools-129", dict(calls, tools=calls["tools"]+[tool("f128")]), False, field="tools")
    add("schema-v2-json-required-tool", structured(EMPTY, tools=[tool()], tool_choice="required"), field="response_format")
    add("schema-v2-json-custom-auto", structured(EMPTY, tools=[custom_tool]), field="response_format")
    for field in ("session_id", "prefix_cache_scope"):
        request = structured(EMPTY, **{field: HEX})
        add("schema-v2-cache-"+field, request, field="response_format",
            session_cache=True, prefix_cache=True)
        add("schema-v2-cache-disabled-"+field, request, False, semantic=True,
            field="response_format")
    add("schema-v2-json-legacy-tool", structured(EMPTY,
        functions=[dict(name="read", parameters=EMPTY)], function_call="auto"),
        field="response_format")
    data_history = history()
    data_history["messages"][1]["tool_calls"][0]["function"]["arguments"] = {"":None, "bad<name": "</tool_call>"}
    add("schema-v2-arbitrary-history-keys", data_history, field="messages")
    for request, accepted in ((dict(request_id="client", cancel_token=HEX), True),
        (dict(request_id="client"), False), (dict(request_id="client", cancel_token=HEX, unknown=True), False)):
        add("cancel-"+str(len(rows)), request, accepted, kind="cancel")
    for body, accepted in ((dict(request=base()), True), (dict(request=base(), include_prompt=True), True),
        (dict(request=base(), include_prompt=None), False), (dict(request=base(), unknown=True), False)):
        add("preflight-"+str(len(rows)), body, accepted, kind="preflight")
    # The November 3 archive predates ordered instructions and JSON-quoted
    # participant names. Reuse its requests, preserving the original results.
    # See tools/serve_chat_input/template_check.py for the rendering contract.
    prior = json.loads((ROOT / "docs/evidence/serve-preflight-20261103/cpu/template-diff/cases.json").read_text())
    adapted = {
        "mixed-system-first", "mixed-developer-first", "repeated-system",
        "repeated-developer", "late-system", "late-developer",
        "user-name", "empty-name", "tool-name",
    }
    for row in prior:
        accepted = "reject_param" not in row or row["id"] in adapted
        add("reused-shape-"+row["id"], row["request"], accepted)
    # An explicit null does not constrain output. Each entry point must
    # still enforce independently constrained tools and JSON requests.
    unparsed = dict(base(), parse_response=False)
    for name, request, accepts in (
        ("prompt", dict(prompt="q", response_format=None), True),
        ("raw", dict(prompt="q", parse_response=False, response_format=None), True),
        ("messages", dict(unparsed, response_format=None), True),
        ("tools", dict(unparsed, tools=[tool()], response_format=None), True),
        ("history", dict(history(), parse_response=False, response_format=None), True),
        ("text", dict(unparsed, response_format=dict(type="text")), True),
        ("strict", dict(unparsed, tools=[tool(strict=True)], response_format=None), False),
        ("forced", dict(unparsed, tools=[tool()], tool_choice="required", response_format=None), False),
        ("object", dict(unparsed, response_format=dict(type="json_object")), False),
        ("schema", dict(unparsed, response_format=dict(type="json_schema",
            json_schema=dict(name="result", strict=True, schema=EMPTY))), False),
        ("empty", dict(unparsed, response_format={}), False),
        ("nested-null", dict(unparsed, response_format=dict(type=None)), False),
    ):
        add("format-mode-"+name, request, accepts, field="response_format")
        add("preflight-format-mode-"+name, dict(request=request), accepts,
            kind="preflight", field="response_format")
    from tools.serve_protocol.completion_cases import cases as completion_cases
    rows.extend(completion_cases())
    assert len(rows) <= 750
    return rows
