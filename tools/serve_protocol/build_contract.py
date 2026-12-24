"""Publish reviewed request shapes; production semantics remain authoritative."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DRAFT = "https://json-schema.org/draft/2020-12/schema"


def obj(properties, required=()):
    return dict(type="object", properties=properties, required=list(required),
                additionalProperties=False)


def ref(name):
    return {"$ref": "#/$defs/" + name}


def nullable(value):
    return dict(anyOf=[value, dict(type="null")])


def present(key, value=None):
    return dict(required=[key], properties={key: {} if value is None else value})


def any_present(keys):
    return dict(anyOf=[present(key) for key in keys])


def forbid(keys):
    return {"not": any_present(keys)}


def when(condition, consequence):
    return {"if": condition, "then": consequence}


def legacy_tool_exclusion():
    """Ignore an unused modern list, but never admit two active dialects."""
    return when(present("function_call", dict(type="object")),
                dict(properties=dict(tool_calls=nullable(dict(type="array", maxItems=0)))))


# A dollar anchor can match just before a final LF in Python. Reject a
# forbidden character anywhere, including at the end, without consuming it.
def ascii_identifier(limit=128):
    return dict(type="string", minLength=1, maxLength=limit,
                **{"not": dict(pattern="[^A-Za-z0-9_-]")})


def hex64():
    return dict(type="string", minLength=64, maxLength=64,
                **{"not": dict(pattern="[^0-9a-f]")})


def request_credentials():
    # ValidateRequestCredentials shares the same reserved prefixes in Chat,
    # Completions, Responses and explicit cancellation.
    identifier = ascii_identifier()
    identifier["not"] = dict(anyOf=[identifier["not"], dict(pattern="^(chatcmpl|cmpl)-auto-")])
    return dict(request_id=identifier, cancel_token=hex64())


def model_identifier():
    return dict(type="string", minLength=1, maxLength=256,
                **{"not": dict(pattern=r"[\u0000-\u0020\u007f]"),
                   "x-q4t-max-utf8-bytes": 256, "x-q4t-registered-model-or-alias": True})


def text_name(limit=256):
    return dict(type="string", minLength=1, maxLength=limit,
                **{"not": dict(pattern=r"[\u0000-\u001f\u007f<>]"),
                   "x-q4t-max-utf8-bytes": limit})


def schema_node(*, tool_result=False):
    child = "response_result_node" if tool_result else "schemaNode"
    types = ["object", "array", "string", "integer", "number", "boolean", "null"]
    typed = lambda kind: present("type", dict(anyOf=[dict(const=kind),
        dict(type="array", contains=dict(const=kind))]))
    bound = dict(type="integer", minimum=0, maximum=2147483647)
    node = obj(dict(type=dict(anyOf=[dict(enum=types), dict(type="array",
        minItems=1, maxItems=7, uniqueItems=True, items=dict(enum=types))]),
        title=dict(type="string"), description=dict(type="string"),
        properties=dict(type="object", maxProperties=5000,
            additionalProperties=ref(child)),
        required=dict(type="array", uniqueItems=True, items=dict(type="string")),
        additionalProperties=ref(child) if tool_result else dict(const=False), items=ref(child),
        minItems=bound, maxItems=bound, minLength=bound, maxLength=bound,
        minimum=dict(type="number"), maximum=dict(type="number"),
        exclusiveMinimum=dict(type="number"), exclusiveMaximum=dict(type="number"),
        multipleOf=dict(type="number", exclusiveMinimum=0),
        pattern=dict(type="string"), format=dict(enum=["date-time", "time", "date",
            "duration", "email", "hostname", "ipv4", "ipv6", "uuid"]),
        enum=dict(type="array", minItems=1, maxItems=1000, uniqueItems=True),
        const={}, default={}, examples=dict(type="array"),
        anyOf=dict(type="array", minItems=1, items=ref(child)),
        **{"$ref": dict(type="string", pattern="^#"),
           "$defs": dict(type="object", additionalProperties=ref(child)),
           "$comment": dict(type="string"), "$schema": dict(type="string")}))
    reference = any_present(["$ref", "anyOf"])
    node["allOf"] = [] if tool_result else [
        any_present(["type", "$ref", "anyOf", "enum", "const"]),
        when(dict(anyOf=[present("properties"),
            dict(allOf=[typed("object"), {"not": reference}])]),
            dict(required=["additionalProperties"])),
        when(dict(allOf=[typed("array"), {"not": reference}]),
            dict(required=["items"]))]
    for kind, fields in [("object", ["properties", "required", "additionalProperties"]),
                         ("array", ["items", "minItems", "maxItems"]),
                         ("string", ["minLength", "maxLength", "pattern", "format"])]:
        node["allOf"].append(when(dict(allOf=[present("type"), {"not": typed(kind)}]),
                                  forbid(fields)))
    node["allOf"].append(when(dict(allOf=[present("type"),
        {"not": dict(anyOf=[typed("number"), typed("integer")])}]),
        forbid(["minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"])))
    # Results can be open and have boolean subschemas. The declaration
    # itself must still be an object or null on the public function.
    return dict(anyOf=[dict(type="boolean"), node]) if tool_result else node


def generation_root_schema():
    # The effective root after following local references must be an object.
    # A reference itself may carry sibling constraints, including anyOf.
    return dict(allOf=[ref("schemaNode"), dict(anyOf=[present("$ref"),
        dict(allOf=[present("type", dict(const="object")), {"not": present("anyOf")}])])])


def compiled_parameters():
    # PlanOutputConstraints can defer checking an open argument schema
    # until completion. Its graph must still be valid at planning time.
    return {
        "if": present("strict", dict(const=True)),
        "then": {"properties": dict(parameters=generation_root_schema()),
                 "x-q4t-generation-schema": "parameters"},
        "else": {"properties": dict(parameters=ref("response_result_node")),
                 "x-q4t-tool-result-schema": "parameters"}}


def audio_part_limit(limit):
    # Standard JSON Schema can count audio parts in each array. The companion
    # also enforces the shared totals across messages.
    return dict(contains=present("type", dict(const="input_audio")),
                minContains=0, maxContains=limit)


def chat_schema():
    from tools.serve_protocol.voice_contract import speech_voice_schema
    from tools.serve_responses.web_contract import chat_options
    safe = ascii_identifier(64)
    breakpoint = obj(dict(mode=dict(const="explicit"),
        ttl=dict(enum=["30m", "12h"])), ("mode",))
    text_part = obj(dict(type=dict(const="text"), text=dict(type="string"),
        prompt_cache_breakpoint=breakpoint), ("text",))
    refusal_part = obj(dict(type=dict(const="refusal"),
                            refusal=dict(type="string")), ("type", "refusal"))
    audio_part = obj(dict(type=dict(const="input_audio"),
        input_audio=obj(dict(data=dict(type="string", minLength=1),
            format=dict(enum=["wav", "mp3"])), ("data", "format")),
        prompt_cache_breakpoint=breakpoint), ("type", "input_audio"))
    citation = obj(dict(type=dict(const="url_citation"), url_citation=obj(dict(
        start_index=dict(type="integer", minimum=0),
        end_index=dict(type="integer", minimum=0), title=dict(type="string"),
        url=dict(type="string", pattern=r"^[A-Za-z][A-Za-z0-9+.-]*:",
                 **{"not": dict(pattern=r"[\u0000-\u0020\u007f]"),
                    "x-q4t-max-utf8-bytes": 8192})),
        ("start_index", "end_index", "title", "url"))),
        ("type", "url_citation"))
    audio_limits = dict(source="input", limit=8, max_bytes=25 << 20)
    content = dict(anyOf=[dict(type=["string", "null"]),
        dict(type="array", minItems=1, **audio_part_limit(audio_limits["limit"]),
             items=dict(oneOf=[ref("textPart"), ref("refusalPart"), ref("audioPart")]))])
    raw_arguments = dict(type="string", **{"x-q4t-max-utf8-bytes": 16777216})
    historical_arguments = dict(anyOf=[dict(type="object"), raw_arguments])
    native_arguments = dict(anyOf=[dict(type="object"),
        dict(type="string", **{"x-q4t-json-object-text": True})])
    function = obj(dict(name=text_name(), arguments=historical_arguments), ("name", "arguments"))
    native_function = obj(dict(name=text_name(), arguments=native_arguments), ("name", "arguments"))
    call = dict(oneOf=[
        obj(dict(id=dict(type="string", minLength=1, maxLength=256, **{"x-q4t-max-utf8-bytes": 256}),
                 type=dict(const="function"), function=function), ("id", "type", "function")),
        obj(dict(type=dict(const="function"), function=native_function), ("function",)),
        obj(dict(type=dict(const="function"), name=text_name(), arguments=native_arguments), ("name", "arguments"))])
    call["oneOf"].append(obj(dict(id=dict(type="string", minLength=1, maxLength=256,
        **{"x-q4t-max-utf8-bytes": 256}), type=dict(const="custom"),
        custom=obj(dict(name=safe, input=dict(type="string")), ("name", "input"))),
        ("id", "type", "custom")))
    legacy_call = obj(dict(name=safe, arguments=raw_arguments), ("name", "arguments"))
    audio_id = dict(type="string", minLength=7, maxLength=256, pattern="^audio_",
                    **{"not": {"pattern": "[^A-Za-z0-9_-]"}})
    message = obj(dict(role=dict(enum=["system", "developer", "user", "assistant", "tool", "function"]),
        content=content, name=dict(type=["string", "null"],
            **{"x-q4t-max-utf8-bytes": 4096}),
        refusal=dict(type=["string", "null"]),
        audio=nullable(obj(dict(id=audio_id), ("id",))),
        annotations=nullable(dict(type="array", items=citation)),
        function_call=nullable(legacy_call),
        reasoning=dict(type=["string", "null"]), reasoning_content=dict(type=["string", "null"]),
        tool_calls=nullable(dict(type="array", maxItems=128, items=ref("historyCall"),
            **when(dict(contains=present("id")), dict(items=present("id"))))),
        tool_call_id=dict(type="string", minLength=1, maxLength=256,
                          **{"x-q4t-max-utf8-bytes": 256})), ("role",))
    message["x-q4t-assistant-history"] = "input"
    message["allOf"] = [
        when(present("role", {"not": dict(const="user")}),
            dict(properties=dict(content=dict(anyOf=[dict(type=["string", "null"]),
                dict(type="array", items={"not": present("type", dict(const="input_audio"))})])))),
        when(present("role", {"not": dict(const="assistant")}),
             forbid(["reasoning", "reasoning_content", "tool_calls", "refusal", "function_call"])),
        when(present("role", {"not": dict(const="assistant")}),
             dict(properties=dict(audio=dict(type="null")))),
        when(present("role", {"not": dict(const="tool")}), forbid(["tool_call_id"])),
        when(dict(allOf=[{"not": present("role", dict(const="function"))},
          {"not": dict(allOf=[present("role", dict(const="assistant")),
            dict(anyOf=[present("content", dict(type="null")),
                        present("tool_calls", dict(type="array", minItems=1)),
                        present("refusal", dict(type="string")),
                        present("audio", dict(type="object")),
                        present("function_call", dict(type="object"))])])}]),
            dict(required=["content"],
                 properties=dict(content=dict(type=["string", "array"])))),
        legacy_tool_exclusion(),
        when(present("role", dict(const="function")),
            dict(required=["name", "content"], properties=dict(
                name=safe, content=dict(type=["string", "null"])),
                **forbid(["audio", "annotations", "tool_call_id"]))),
        when(present("role", {"not": dict(const="assistant")}),
            dict(properties=dict(content=dict(anyOf=[dict(type=["string", "null"]),
                dict(type="array", items={"not": present("type", dict(const="refusal"))})])))),
        when(present("role", {"not": dict(const="assistant")}),
            dict(properties=dict(annotations=dict(type="null")))),
        when(present("annotations", dict(type="array", minItems=1)),
            dict(required=["content"],
                 properties=dict(content=dict(type=["string", "array"]))))]
    fn = obj(dict(name=text_name(), description=dict(type="string"),
        strict=dict(type=["boolean", "null"]), parameters=dict(type="object",
            properties=dict(properties=dict(type="object")))), ("name",))
    tool = obj(dict(type=dict(const="function"), function=fn), ("type", "function"))
    custom_format = dict(oneOf=[obj(dict(type=dict(const="text")), ("type",)),
        obj(dict(type=dict(const="grammar"), grammar=obj(dict(
            syntax=dict(enum=["regex", "lark"]), definition=dict(type="string", minLength=1,
                **{"x-q4t-max-utf8-bytes": 16384})), ("syntax", "definition"))), ("type", "grammar"))])
    tool = dict(oneOf=[tool, obj(dict(type=dict(const="custom"), custom=obj(dict(
        name=safe, description=dict(type="string"), format=custom_format), ("name",))),
        ("type", "custom"))])
    tool_reference = dict(oneOf=[obj(dict(type=dict(const=kind), **{
        kind: obj(dict(name=safe), ("name",))}), ("type", kind))
        for kind in ("function", "custom")])
    legacy_fn = obj({**fn["properties"], "name": safe}, ("name",))
    legacy_active = dict(anyOf=[present(key, {"not": dict(type="null")})
                               for key in ("functions", "function_call")])
    node = schema_node()
    root_schema = generation_root_schema()
    output = obj(dict(name=safe, description=dict(type="string"),
        strict=dict(type=["boolean", "null"]), schema=root_schema), ("name", "schema"))
    output["x-q4t-generation-schema"] = "schema"
    response_format = nullable(dict(oneOf=[obj(dict(type=dict(enum=["text", "json_object"])), ("type",)),
        obj(dict(type=dict(const="json_schema"), json_schema=output), ("type", "json_schema"))]))
    template = obj(dict(enable_thinking=dict(type="boolean", default=True),
        preserve_thinking=dict(type="boolean", default=True),
        reasoning_effort=dict(enum=["none", "minimal", "low", "medium", "high",
                                   "xhigh", "max", None], default="medium"),
        add_vision_id=dict(type="boolean", default=False)))
    nonempty_tools = dict(type="array", minItems=1)
    parsed = dict(required=["messages"], properties=dict(parse_response=dict(const=True)))
    # JSON Schema ignores required/properties on null. Only an actual JSON
    # format object activates the parsed-message constraint.
    json_output = present("response_format", dict(type="object",
        **present("type", dict(enum=["json_object", "json_schema"]))))
    forced = present("tool_choice", dict(anyOf=[dict(const="required"),
        dict(type="object", **present("type", dict(enum=["function", "custom"]))),
        dict(type="object", allOf=[present("type", dict(const="allowed_tools")),
                    present("allowed_tools", present("mode", dict(const="required")))])]))
    strict_tools = present("tools", dict(type="array", contains=present("function", present("strict", dict(const=True)))))
    constrained = dict(anyOf=[json_output, forced, strict_tools,
        present("tools", dict(type="array", contains=present("type", dict(const="custom")))),
        present("functions", nonempty_tools),
        present("function_call", dict(anyOf=[dict(const="none"), dict(type="object")])),
        present("tool_choice", dict(type="object", **present("type", dict(const="allowed_tools")))),
        present("tool_choice", dict(const="none")), dict(allOf=[present("parallel_tool_calls", dict(const=False)),
            present("tools", nonempty_tools)])])
    # PlanOutputConstraints skips argument compilation for none and an
    # empty automatic allowlist. A nonempty subset still compiles every
    # definition before filtering, including names outside the subset.
    skip_tools = present("tool_choice", dict(anyOf=[dict(const="none"),
        dict(type="object", **present("allowed_tools", present("tools", dict(maxItems=0))))]))
    compiled = dict(properties=dict(tools=dict(items=dict(properties=dict(
        function=dict(properties=dict(name=safe), **ref("compiledParameters")))))))
    # NormalizeLegacyTools defaults parallel_tool_calls to false. With
    # explicit true, auto is advisory unless another constraint is active.
    legacy_compiled = dict(allOf=[
        present("functions", nonempty_tools),
        {"not": present("function_call", dict(const="none"))},
        dict(anyOf=[{"not": present("parallel_tool_calls", dict(const=True))},
                    present("function_call", dict(type="object")), json_output,
                    present("functions", dict(contains=present("strict", dict(const=True))))])])
    stops = nullable(dict(anyOf=[dict(type="string", minLength=1, maxLength=256,
        **{"x-q4t-max-utf8-bytes": 256}), dict(type="array", maxItems=4,
            items=dict(type="string", minLength=1, maxLength=256,
                       **{"x-q4t-max-utf8-bytes": 256}))]))
    properties = dict(
        model=model_identifier(),
        prompt=dict(type="string", minLength=1),
        messages=dict(type="array", minItems=1, items=ref("message"),
                      **{"x-q4t-tool-results": True, "x-q4t-audio-items": audio_limits}),
        modalities=nullable(dict(type="array", minItems=1, maxItems=2,
            uniqueItems=True, items=dict(enum=["text", "audio"]))),
        audio=nullable(obj(dict(voice=speech_voice_schema(),
            format=dict(enum=["wav", "mp3", "aac", "flac", "opus", "pcm16"])),
            ("voice", "format"))),
        max_tokens=nullable(dict(type="integer", minimum=1, maximum=2147483647)),
        max_completion_tokens=nullable(dict(type="integer", minimum=1, maximum=2147483647)),
        stream=dict(type=["boolean", "null"], default=False),
        store=dict(type=["boolean", "null"], default=False),
        web_search_options=chat_options(),
        moderation=nullable(obj(dict(
            model=dict(type="string", minLength=1,
                **{"x-q4t-registered-model-or-alias": True}),
            policy=nullable(obj({direction: nullable(obj(dict(
                mode=dict(enum=["score", "block"])), ("mode",)))
                for direction in ("input", "output")}))), ("model",))),
        metadata=nullable(dict(type="object", maxProperties=16,
            propertyNames=dict(maxLength=64),
            additionalProperties=dict(type="string", maxLength=512))),
        stream_options=nullable(obj(dict(include_usage=dict(type="boolean", default=False),
            include_obfuscation=dict(type="boolean", default=True)))),
        verbosity=dict(enum=["low", "medium", "high", None], default="medium"),
        **request_credentials(),
        request_timeout_ms=dict(type="integer", minimum=1, maximum=10800000),
        tools=nullable(dict(type="array", maxItems=128, items=ref("tool"))),
        functions=nullable(dict(type="array", minItems=1, maxItems=128, items=legacy_fn)),
        function_call=nullable(dict(oneOf=[dict(enum=["auto", "none"]),
            obj(dict(name=safe), ("name",))])),
        chat_template_kwargs=template, **template["properties"],
        reasoning_field=dict(enum=["reasoning_content", "reasoning"], default="reasoning_content"),
        include_reasoning=dict(type="boolean", default=True),
        thinking_token_budget=nullable(dict(type="integer", minimum=0, maximum=2147483647)),
        temperature=nullable(dict(type="number", minimum=0, maximum=2, default=1)),
        top_p=nullable(dict(type="number", minimum=0, maximum=1, default=1)),
        n=nullable(dict(type="integer", minimum=1, maximum=128, default=1)),
        frequency_penalty=nullable(dict(type="number", minimum=-2, maximum=2, default=0)),
        presence_penalty=nullable(dict(type="number", minimum=-2, maximum=2, default=0)),
        repetition_penalty=dict(const=1), seed=nullable(dict(type="integer",
            minimum=-9223372036854775808, maximum=9223372036854775807)), stop=stops,
        logprobs=nullable(dict(type="boolean", default=False)),
        top_logprobs=nullable(dict(type="integer", minimum=0, maximum=20)),
        logit_bias=nullable(dict(type="object",
            propertyNames=dict(minLength=1, **{"not": dict(pattern="[^0-9]")}),
            additionalProperties=dict(type="number", minimum=-100, maximum=100))),
        prediction=nullable(obj(dict(type=dict(const="content"), content=dict(anyOf=[
            dict(type="string"), dict(type="array", minItems=1, items=obj(
                dict(type=dict(const="text"), text=dict(type="string")), ("type", "text")))])),
            ("type", "content"))),
        response_format=response_format, user=dict(type=["string", "null"]),
        safety_identifier=dict(type=["string", "null"], maxLength=128),
        service_tier=dict(enum=["auto", "default", "flex", "scale", "priority",
                                "fast", None], default="auto"),
        session_id=hex64(), prefix_cache_scope=hex64(),
        prompt_cache_key=nullable(dict(type="string", maxLength=512)),
        prompt_cache_retention=nullable(dict(enum=["in_memory", "in-memory", "24h"])),
        prompt_cache_options=obj(dict(
            mode=dict(enum=["implicit", "explicit"], default="implicit"),
            ttl=dict(const="30m", default="30m"))),
        prefix_cache_write_tokens=dict(anyOf=[dict(const=0), dict(type="integer", minimum=1024, maximum=131072)]),
        parse_response=dict(type="boolean"),
        tool_choice=nullable(dict(oneOf=[dict(enum=["auto", "none", "required"]),
            tool_reference,
            obj(dict(type=dict(const="allowed_tools"), allowed_tools=obj(dict(
                mode=dict(enum=["auto", "required"]), tools=dict(type="array", maxItems=128,
                    items=tool_reference)), ("mode", "tools"))), ("type", "allowed_tools"))])),
        parallel_tool_calls=dict(type="boolean", description=(
            "Defaults to false for non-null functions or function_call and true otherwise. "
            "Explicit true uses tool_calls with IDs, including for a single function.")))
    properties['stop']['default'] = None
    properties['logit_bias']['default'] = None
    properties['logit_bias']['x-q4t-distinct-token-ids'] = 2147483647
    result = obj(properties)
    result.update({"$schema": DRAFT, "$id": "urn:q4t:serve-chat-request:v1",
        "title": "Q4T Chat request structure v1",
        "description": "Text and audio modalities with optional native ASR and speech synthesis. Required semantic and runtime checks are enumerated by x-q4t; schema validation alone is not admission or execution acceptance.",
        "$defs": dict(cacheBreakpoint=breakpoint, textPart=text_part, refusalPart=refusal_part,
                       audioPart=audio_part,
                       message=message, historyCall=call,
                       tool=tool, schemaNode=node, compiledParameters=compiled_parameters(),
                       response_result_node=schema_node(tool_result=True)),
        "oneOf": [present("messages"), present("prompt")],
        "x-q4t-tool-selection": True,
        "dependentRequired": dict(request_id=["cancel_token"], cancel_token=["request_id"]),
        "allOf": [
            {"if": present("modalities", dict(type="array", contains=dict(const="audio"))),
             "then": present("audio", dict(type="object")),
             "else": dict(properties=dict(audio=dict(type="null")))},
            when(present("stream_options", dict(type="object")),
                 present("stream", dict(const=True))),
            when(present("verbosity"), dict(required=["messages"])),
            when(present("store", dict(const=True)),
                 dict(properties=dict(messages=dict(maxItems=4096)))),
            when(present("tool_choice", dict(type="null")), legacy_active),
            {"if": legacy_active, "then": dict(allOf=[parsed, dict(properties=dict(
                tools=dict(type="null"), tool_choice=dict(type="null"),
                parallel_tool_calls=dict(default=False)))]),
             "else": dict(properties=dict(parallel_tool_calls=dict(default=True)))},
            when(present("function_call", dict(type="object")),
                present("functions", nonempty_tools)),
            when(present("prediction", dict(type="object")), dict(properties=dict(
                n=dict(enum=[None, 1]), logprobs=dict(enum=[None, False]),
                presence_penalty=dict(type=["number", "null"], maximum=0),
                frequency_penalty=dict(type=["number", "null"], maximum=0),
                tools=dict(enum=[None, []]), functions=dict(type="null"),
                max_completion_tokens=dict(type="null")))),
            when(present("top_logprobs", {"not": dict(type="null")}), present("logprobs", dict(const=True))),
            {"not": dict(required=["max_tokens", "max_completion_tokens"],
                properties={key: {"not": dict(type="null")} for key in ("max_tokens", "max_completion_tokens")})},
            when(present("prompt"), forbid(["tools", "chat_template_kwargs", *template["properties"]])),
            when(present("parse_response", dict(const=True)), dict(required=["messages"])),
            when(any_present(["reasoning_field", "include_reasoning", "tool_choice", "parallel_tool_calls"]), parsed),
            when(present("thinking_token_budget", {"not": dict(type="null")}), parsed),
            when(present("prefix_cache_write_tokens", dict(type="integer", minimum=1)), dict(required=["prefix_cache_scope"])),
            when(forced, present("tools", nonempty_tools)),
            when(present("tool_choice", dict(type="object", allOf=[
                present("type", dict(const="allowed_tools")),
                present("allowed_tools", present("mode", dict(const="required")))])),
                present("tool_choice", present("allowed_tools", present("tools", dict(minItems=1))))),
            when(constrained, dict(allOf=[parsed, {"if": skip_tools, "else": compiled}])),
            when(legacy_compiled, dict(properties=dict(
                functions=dict(items=ref("compiledParameters"))))),
            when(dict(anyOf=[present(key, {"not": dict(type="null")})
                for key in ("prompt_cache_key", "prompt_cache_retention", "prompt_cache_options")]),
                 {"not": dict(required=["prefix_cache_scope"])}),
            when(present("prefix_cache_scope"), dict(properties=dict(messages=dict(
                items=dict(properties=dict(content=dict(items=forbid(["prompt_cache_breakpoint"]))))))))],
        "x-q4t": dict(profile="qwen3.8-openai-v4", scope="text; experimental media excluded",
            semantic_contract="serve-input-semantics-v1.json", required_semantic_validation=True,
            runtime_preflight="POST /v1/chat/preflight", defaults_are_annotations=True,
            raw_prompt_always_unparsed=True, parsed_messages_default=True,
            template_option_precedence="chat_template_kwargs overrides top level after both are validated",
            model_omitted="effective served model", output_omitted_or_null="effective configured output default",
            deadline_omitted="effective configured request deadline",
            exact_decimal_data=True, finite_numeric_controls=True,
            duplicate_keys="reject in JSON objects and unlabelled native argument mappings. "
                           "Identified and legacy API calls retain rejected argument text as data.")})
    return result



def completion_schema():
    chat = chat_schema()["properties"]
    token_ids = dict(type="array", items=dict(type="integer", minimum=0,
        maximum=2147483647), **{"x-q4t-vocabulary-check": True})
    prompt = dict(anyOf=[dict(type=["string", "null"]), token_ids,
        dict(type="array", minItems=1, maxItems=128, items=dict(type="string")),
        dict(type="array", minItems=1, maxItems=128, items=token_ids)])
    fields = {k: chat[k] for k in ("temperature", "top_p", "seed", "logit_bias",
        "presence_penalty", "frequency_penalty", "stop", "user",
        "request_id", "cancel_token", "request_timeout_ms")}
    fields.update(model=model_identifier(), prompt=prompt,
        n=nullable(dict(type="integer", minimum=1, maximum=128, default=1)),
        best_of=nullable(dict(type="integer", minimum=1, maximum=20,
            description="Defaults to n, including when n exceeds the explicit best_of limit.")),
        echo=nullable(dict(type="boolean", default=False)),
        stream=nullable(dict(type="boolean", default=False)),
        logprobs=nullable(dict(type="integer", minimum=0, maximum=5)),
        max_tokens=nullable(dict(type="integer", minimum=0, maximum=2147483647,
                                 default=16)), suffix=nullable(dict(type="string")),
        stream_options=nullable(obj(dict(include_usage=dict(type="boolean"),
            include_obfuscation=dict(type="boolean", default=True)))))
    result = obj(fields, ("model",))
    result.update({"$schema": DRAFT, "$id": "urn:q4t:serve:completion-request:v1",
        "title": "Native OpenAI Completions request",
        "x-q4t-completion-candidates": 128,
        "dependentRequired": dict(request_id=["cancel_token"], cancel_token=["request_id"]),
        "allOf": [when(present("stream_options", dict(type="object")),
                       present("stream", dict(const=True)))],
        "x-q4t": dict(profile="q4t-completions-v1", endpoint="/v1/completions",
            required_semantic_validation=True, max_batch_candidates=128,
            best_of_default="n", best_of_selection_streaming=False,
            max_tokens_default=16, prompt_omitted_or_null="empty document",
            empty_document_seed="<|endoftext|>; counted as one actual input token",
            prompt_array_empty="one empty token prompt",
            model_lookup="registry including explicit aliases; unknown is 404",
            token_input="execute exact IDs without decode/re-encode",
            echo="original string or UTF-8 repaired decoded IDs",
            suffix="native FIM prefix/suffix/middle tokens; no Chat template",
            limits="all prompts checked before execution; total candidate output and input quota",
            semantic_contract="serve-input-semantics-v1.json")})
    return result


def completion_transport():
    number = dict(type="number", maximum=0)
    probabilities = obj(dict(tokens=dict(type="array", items=dict(type="string")),
        token_logprobs=dict(type="array", items=nullable(number)),
        top_logprobs=dict(type="array", items=nullable(dict(type="object",
            additionalProperties=number))),
        text_offset=dict(type="array", items=dict(type="integer", minimum=0))),
        ("tokens", "token_logprobs", "top_logprobs", "text_offset"))
    usage = obj({key: dict(type="integer", minimum=0)
                 for key in ("prompt_tokens", "completion_tokens", "total_tokens")},
                ("prompt_tokens", "completion_tokens", "total_tokens"))
    choice = obj(dict(text=dict(type="string"), index=dict(type="integer", minimum=0),
        logprobs=nullable(ref("logprobs")),
        finish_reason=dict(enum=["stop", "length", "content_filter"])),
        ("text", "index", "logprobs", "finish_reason"))
    envelope = dict(id=dict(type="string"), object=dict(const="text_completion"),
        created=dict(type="integer", minimum=0), model=dict(type="string"),
        choices=dict(type="array", items=choice), usage=ref("usage"))
    completion = obj(envelope, ("id", "object", "created", "model", "choices", "usage"))
    chunk_choice = obj(dict(choice["properties"],
        finish_reason=dict(enum=[None, "stop", "length", "content_filter"])),
        choice["required"])
    chunk = obj(dict(envelope, choices=dict(type="array", items=chunk_choice),
        usage=nullable(ref("usage")), obfuscation=dict(type="string")),
        ("id", "object", "created", "model", "choices"))
    return {"$schema": DRAFT, "$id": "urn:q4t:serve:completion-transport:v1",
        "$defs": dict(completion=completion, chunk=chunk, logprobs=probabilities, usage=usage),
        "x-q4t": dict(equal_probability_array_lengths=True,
            offsets="Unicode scalar positions in returned text, original NFC source alignment",
            selected_logprobs="full raw target distribution; no Chat top20 sentinel",
            best_of="mean generated token probability, includes actual EOS; ties keep candidate order",
            usage="prompt once per input; all generated candidates including discarded ones",
            stream="indexed text deltas, per-choice finish, optional aggregate usage, DONE and EOF")}


def file_part_limit(limit):
    # FileExpansion scans explicit file and image_url discriminators.
    return dict(contains=present("type", dict(enum=["file", "image_url"])),
                minContains=0, maxContains=limit)


def vision_schema():
    result = chat_schema()
    uri = dict(type="string", minLength=1,
        description="Supply a PNG, JPEG or static GIF frame as canonical padded Base64 or a matching data URI. Remote URLs and WebP frames are invalid.")
    url = dict(oneOf=[uri, obj(dict(url=uri, detail=dict(const="auto")), ("url",))])
    image_uri = dict(type="string", minLength=1,
        description="PNG/JPEG/static GIF/WebP bytes in canonical base64 or a data URI, or credential-free HTTP(S) under deployment fetch policy.")
    image_url = dict(oneOf=[image_uri, obj(dict(url=image_uri,
        detail=dict(enum=["auto", "low", "high", "original"])), ("url",))])
    result["$defs"]["imagePart"] = obj(dict(type=dict(const="image_url"), image_url=image_url,
        prompt_cache_breakpoint=ref("cacheBreakpoint")), ("image_url",))
    limits = dict(source="input", limit=32, max_bytes=50000000)
    file = obj(dict(file_id=ascii_identifier(), file_data=dict(type="string", minLength=1,
        **{"not": dict(pattern=r"[\u0000-\u0020\u007f]")},
        description="Inline PDF in canonical padded Base64, optionally with a data URI header."),
        filename=dict(type="string", minLength=1, maxLength=1024,
            **{"not": dict(pattern=r"[\u0000-\u001f\u007f]"),
               "x-q4t-max-utf8-bytes": 1024})))
    file["oneOf"] = [present("file_id"), present("file_data")]
    result["$defs"]["filePart"] = obj(dict(type=dict(const="file"), file=file,
        prompt_cache_breakpoint=ref("cacheBreakpoint")),
        ("type", "file"))
    result["$defs"]["videoPart"] = obj(dict(type=dict(const="video_frames"),
        prompt_cache_breakpoint=ref("cacheBreakpoint"),
        video_frames=dict(type="array", minItems=2, maxItems=32, items=url),
        video_timestamps=dict(type="array", minItems=2, maxItems=32, uniqueItems=True,
            items=dict(type="number", minimum=0, maximum=86400),
            description="One number per frame in [0, 86400] seconds before rounding. Values must increase strictly as doubles. Nonzero times must remain nonzero. Omit for 24 fps from zero."),
        detail=dict(enum=["auto", "low", "high"],
            description="auto/low preserve checkpoint video preprocessing; high requests at least 65536 pixels per frame within the existing aggregate media budget.")), ("video_frames",))
    result["$defs"]["videoPart"]["x-q4t-video-timeline"] = True
    # CollectChatCacheBoundaries only infers the type of a text part.
    for name in ("imagePart", "videoPart"):
        result["$defs"][name]["dependentRequired"] = {"prompt_cache_breakpoint": ["type"]}
    message = result["$defs"]["message"]
    message["properties"]["content"]["anyOf"][1]["allOf"] = [file_part_limit(limits["limit"])]
    message["properties"]["content"]["anyOf"][1]["items"] = dict(oneOf=[
        ref("textPart"), ref("refusalPart"), ref("imagePart"), ref("videoPart"),
        ref("filePart"), ref("audioPart")])
    message["allOf"].append(when(present("role", {"not":dict(const="user")}),
        dict(properties=dict(content=dict(anyOf=[dict(type=["string", "null"]),
            dict(type="array", items=dict(oneOf=[ref("textPart"), ref("refusalPart")]))])))))
    result["x-q4t"].update(profile="q4t-vision-v1", scope="explicit media service profile",
        server_flags=["--allow-media", "--max-seq", "1"],
        text_mtp_may_be_loaded=True, visual_decode="target_only",
        required_semantic_validation=True, acceptance="separate release attestation",
        temporal_patch_size=2, max_media_items=8,
        file_inputs="Chat file parts require actual PDF; original text and pages use common preparation, preflight and stored snapshot ownership",
        state_cache="actual source/processor identity, complete visual blocks, target state and three-axis RoPE/delta",
        media_chunked_prefill=True,
        unsupported=["direct_chat_video_container_part", "visual_request_mtp",
                     "multiple_execution_slots"])
    result["properties"]["messages"]["x-q4t-visual-items"] = dict(
        source="input", limit=result["x-q4t"]["max_media_items"])
    result["properties"]["messages"]["x-q4t-file-sources"] = limits
    return result


def message_schema():
    full = chat_schema()
    return {"$schema": DRAFT, "$id": "urn:q4t:serve:message-profile:v3",
        "title": "Text and speech input message profile v3 with qwen3.8-openai-v4 template",
        "description": "Text and user input_audio shapes. Native ASR preparation, tool association, full request options and runtime admission still require native validation; visual media uses the vision request schema.",
        "type": "object", "required": ["messages"],
        "properties": dict(messages=full["properties"]["messages"]),
        "$defs": {k: full["$defs"][k] for k in
                  ("message", "textPart", "refusalPart", "audioPart", "historyCall")},
        "x-q4t": dict(profile="qwen3.8-openai-v4",
            developer_mapping="ordered system ChatML messages",
            name="JSON quoted participant; angle brackets escaped",
            annotations="assistant url_citation history; original content Unicode character offsets; the companion checks bounds before native preflight; no automatic fetch",
            name_max_utf8_bytes=4096, user_message_required=False,
            full_request_validation=False)}


def publish(path, value, check):
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if check:
        assert path.read_text() == text, "generated contract drift: " + str(path)
    else:
        path.write_text(text)


def semantics():
    # Standard JSON Schema validators ignore x-q4t annotations. These rules
    # are mandatory and evaluated by production C++, never inferred as passed.
    rules = [
        ("chat-audio-input", ["include/q4t/server/chat_audio_inputs.h",
            "src/server/chat_audio_inputs.cpp", "src/server/chat_audio_execution.cpp",
            "src/server/file_audio.cpp", "src/server/file_audio_protocol.h",
            "src/server/file_audio_worker.cpp",
            "src/server/chat_generation.cpp", "src/server/chat_choices.cpp",
            "src/server/chat_preflight.cpp", "src/server/batch_budget.cpp",
            "src/server/batch_preparation.cpp", "src/server/asr_service.cpp"],
         "User input_audio requires canonical inline base64 with matching wav/mp3 headers and the configured native ASR backend. For mp3, skip up to 4096 leading ID3v2.2/3/4 envelopes with bounded sizes and matching declared footers before checking the MPEG header. Metadata alone is not a codec. The original source including tags counts toward the byte limit and is retained on storage. Up to8 clips share25MiB source bytes, the configured audio duration and ASR output budget, one request deadline and RPM lease. All real transcripts replace their source parts atomically as source-tagged JSON data frames in original order, preserving neighboring media/files and cache markers. The frame retains the audio modality and part boundary; recognized control-like strings are escaped as data. The main model consumes text transcripts, not acoustic features. Preparation input/output are charged once across choices and reported in q4t_audio_preparation; prompt audio_tokens are actual encoder positions, not duration estimates. JSON/SSE expose the same final-answer protocol; transcript chunks are not leaked as answer deltas. Batch reserves an explicitly inexact input upper bound, executes ASR only after durable start and never replays started work on recovery. Preflight validates sources and files but reports unresolved audio preparation and no exact context/usage claim. Audio-derived web search follows transcription. Chat output uses the configured native speech engine. Assistant audio IDs resolve an unexpired transcript in the requesting client scope before prompt rendering."),
        ("chat-prompt-cache-controls", ["include/q4t/server/prompt_cache_policy.h",
            "src/server/prompt_cache_policy.cpp", "include/q4t/server/chat_plan.h",
            "src/server/chat_plan.cpp", "src/server/chat_contract.cpp",
            "src/server/chat_template.cpp", "src/server/chat_prompt.cpp",
            "src/server/chat_generation.cpp", "src/server/chat_storage.cpp",
            "src/server/media_cache.cpp", "include/q4t/server/session_media.h",
            "include/q4t/model/vision_positions.h", "src/model/model.cu"],
         "Chat has closed mode/30m request options, exact content breakpoints with inherited or 30m/12h TTL, default implicit mode and a latest-80 unique-boundary lookup. Explicit mode without breakpoints reads/writes nothing. Native prefix scopes cannot mix with standard controls/markers. Final prepared content maps through actual template/token offsets; immutable input history retains markers. Client/key isolation, bounded SSD state and auxiliary-failure miss behavior reuse native cache ownership. Responses retains its separately accepted prewarm/comparison/lookup policy. Media state binds actual source bytes, processor/geometry and complete visual block positions. Target restore retains all effective RoPE rows and their offset; chunked visual prefill uses the full prompt positions and exact feature slice. Append-only later media can reuse an identical completed prefix; changed pixels/frames/parameters inside it cannot. Visual requests never use the text MTP draft. Targeted CPU/business/delivery acceptance is separate."),
        ("chat-file-inputs", ["src/server/chat_file_inputs.cpp",
            "src/server/file_expansion.cpp", "src/server/chat_storage.cpp",
            "src/server/chat_preflight.cpp", "src/server/chat_generation.cpp"],
         "Chat and preflight validate the complete request before acquiring files. Standard user file parts accept PDF file_id or file_data with optional filename. PDF text and all admitted page images enter the actual template; image URL inputs use common bounded PNG/JPEG/static GIF/WebP acquisition and conversion with auto/low/high/original detail. Generation owns cancellation during preparation. Stored Chat retains original content_parts and private immutable snapshot references bound to completion/message identity; an unknown parent publication keeps absolute holds and is never regenerated. Preflight owns prepared bytes only for that call, reports actual rasterized page/source counts and performs no model execution. Combined media, token, decoder and storage budgets remain enforced; this implementation still requires integrated business/release acceptance."),
        ("responses-request-fields", ["src/server/responses_plan.cpp",
            "src/server/responses_execution.cpp", "src/server/responses_tokens.cpp"],
         "Without an Idempotency-Key, a positive X-Stainless-Retry-Count on Responses creation is rejected with 409 response_creation_outcome_unknown before prompt expansion or execution when the validated envelope requests storage (default true), background, a conversation, previous response, prompt, nonempty tools, multi-agent settings or native audio. An original request_id is not the response resource ID. Responses create rejects explicit null for access_programs/input/model/prompt_cache_options/text/tool_choice/tools and reasoning.mode. The deprecated user field accepts a string or null; null uses the same effective options as omission. Input type and original envelope are checked before prompt state lookup, then expanded requests are checked against effective client limits. Count and compact normalize only their separately nullable SDK fields. All seven SDK service-tier values are accepted; execution reports the actual default scheduler tier without claiming hosted pricing, dedicated capacity or latency guarantees."),
        ("responses-input-tokens", ["src/server/responses_tokens.cpp",
            "src/server/chat_input_tokens.cpp", "src/server/responses_plan.cpp",
            "src/server/chat_plan.cpp", "src/server/media_admission.cpp"],
         "POST /v1/responses/input_tokens uses the actual native template, tokenizer and expanded media count. Omitted/null body, null model and empty input use defaults without a dummy message. Strict count-only fields; previous/conversation/encrypted history resolves in the authenticated client scope without beginning or mutating a response. Input/client/context and data concurrency/deadline limits remain. Text, PDF/image and frozen summaries use shared actual file preparation without final-answer generation. New spreadsheet summaries execute real bounded native model steps under the parent admission/cancellation and one RPM/cumulative actual TPM lease. The standard input_tokens value describes the final initial prompt, excluding preparation model usage; X-Q4T-Preparation-Input-Tokens/Output-Tokens/Model-Steps report that actual auxiliary work even on ordinary error responses. No response is begun or mutated, no tools/final answer are run, and no cache write occurs; private file read leases remain possible. Truncation auto protects the current turn and tool dependencies; count has zero final-answer output budget. Existing immutable summaries are reused exactly; independent fresh inputs remain independent requests. Friendly/pragmatic model-owned personality presets enter actual system guidance, shared with native Responses create; no claim of hosted-model prompt or tokenizer equivalence. File counting uses the shared prepared-input path; remaining endpoint executors/business/release remain linked A09/A10/A11 tasks."),
        ("stored-chat", ["src/server/chat_storage.cpp", "src/server/chat_storage_options.cpp",
            "src/server/chat_generation.cpp", "src/server/object_worker.cpp",
            "include/q4t/server/application_routes.h"],
         "store defaults false; null omits it. Metadata is nullable or up to 16 string pairs with 64/512 Unicode scalar limits, never an auth identity. store=true retains actual completed JSON or SSE choices/logprobs/usage and original input messages after a durable receipt, before final success; receipt loss is queried by original completion ID without replay. Without a key, a positive X-Stainless-Retry-Count on a valid store=true Chat creation returns 409 stored_chat_outcome_unknown before generation. The first outcome remains unknown. Disable automatic creation retries even when a proxy may strip this header. Model/filter metadata/list/messaging CRUD are client scoped; asc default, after cursor, limit1..100. Updates preserve original absolute retention, normally30days. No store means no object I/O. At most4096 stored input messages and32MiB complete response; object size, namespace/global quota and deadline may reject independently. Management has bounded observation admission, separate from generation. Stored message reads type shorthand text and images, expand native video to ordered image parts and preserve adapted input in original_content_parts. Original media/tool fields and cursors are retained. Query fields are closed and metadata uses nested URL keys. Stored Chat creation, keyed replay, detail and message GETs return X-Q4T-Chat-History for versioned records. The creation SSE header identifies the intended record before the durable receipt. Require successful terminal validation or an authenticated lookup. Optional q4t_history_id on detail GET, messages GET, metadata POST and DELETE must match the current history. A mismatch or untagged record returns 409 stored_chat_history_changed. Positive SDK delete retries return 409 stored_write_outcome_unknown before storage."),
        ("custom-tools", ["src/server/custom_tools.cpp", "src/server/custom_grammar.cpp",
             "src/server/custom_regex.cpp",
             "src/server/regex_syntax/decimal.cpp",
             "src/server/regex_syntax/grammar.cpp",
             "src/server/regex_syntax/graph.cpp",
             "src/server/regex_syntax/internal.h",
             "src/server/regex_syntax/parser.cpp",
             "src/server/regex_syntax/unicode.cpp",
             "src/server/regex_syntax/unicode.inc",
             "src/server/chat_response_parser.cpp"],
         "Custom tools retain type=custom and custom.name/input, with raw text payloads. Omitted format is text; grammar format accepts regex/Lark with definition 1..16384 UTF-8 bytes. Named and allowed references match declared type and name; names are unique across function/custom. Each custom request uses the existing bounded grammar worker. Model-only definitions and histories use native function tags with one input parameter containing a JSON string literal; declared names determine the outward custom/function type. Rust regex syntax and Lark lexer expressions are mapped to the JSON-string model payload without weakening Unicode, escapes, anchors or word boundaries. Expansion512KiB, assertion graph4096 nodes; existing worker time/memory limits remain. Incremental UTF-8/escape decoding is independently compared to the final parse. Success terminal and EOF gate client execution; custom validators are registered separately. Identified custom/function history may share one batch with exactly one result per ID."),
        ("legacy-functions", ["src/server/legacy_tools.cpp", "src/server/chat_plan.cpp",
             "src/server/chat_response_parser.cpp"],
         "With non-null functions/function_call, omitted or false parallel_tool_calls selects a single ID-free function_call with matching finish_reason and incremental name/arguments deltas. Explicit true selects tool_calls with IDs and matching finish_reason for every tool turn, including a single named call. Return role=tool by tool_call_id. A named choice still selects exactly one call. Non-null tools/tool_choice conflict with legacy controls. The optional functions[].strict extension uses the same grammar and final schema checks as tools[].function.strict. False, null and omission disable strict mode. Legacy assistant.function_call requires a contiguous role=function result with a matching name. A null result means empty text. Internal association IDs never appear on the legacy wire. Errors refer to original legacy input paths. Null functions/function_call are omission."),
        ("prediction", ["src/server/prediction.cpp", "src/server/chat_plan.cpp", "src/server/chat_generation.cpp"],
         "Static string/text parts become target-verified tokens. Prediction never forces the target distribution. Accepted tokens are consumed once; remaining provided tokens count as rejected completion tokens. Effective output/context and client quota include them. n>1/logprobs/positive penalties/tools/max_completion_tokens are incompatible only with a non-null prediction."),
        ("json-lexical", ["src/io/json.cpp", "include/q4t/server/request_json.h", "include/q4t/server/request_limits.h"],
         "UTF-8 JSON; no duplicate keys, NaN/Infinity literals or trailing data; depth64/65536 values. File-bearing Chat/preflight/Responses/Conversations bodies allow96MiB total decoded string bytes; Completions and nested tool-argument/schema JSON parsers retain16MiB. Chat/preflight/schema/history data retain exact decimal lexemes up to16384 characters, including binary64 overflow/underflow. Generation numeric controls separately require finite/range-valid values. Integer fields use exact source lexemes, not rounded binary64 values. Model/config/cancel readers retain their previous limits."),
        ("transport-body", ["src/server/http_request.cpp", "src/server/chat_http.cpp",
             "include/q4t/server/http_request.h", "include/q4t/server/request_limits.h", "include/q4t/server/http_framing.h",
             "include/q4t/server/http_observation.h", "include/q4t/server/http_connection.h"],
         "HTTP/1.1 Content-Length or chunked decoded bodies; CL/TE mixing and ambiguous framing reject before dispatch. Authenticated/admitted 100-continue only; trailers cannot override routing/framing/credentials. Chunk metadata64KiB, line8KiB, trailers128. Sequential keep-alive at most100 requests/5s idle for the core; every request has fresh identity/admission and its own absolute header+body deadline. Finite JSON uses Content-Length; HTTP/1.1 SSE is chunked with a zero terminal only after successful completion. Truncated streams close and never retry or resume onto a new model generation. HTTP/1.0 and explicit close retain close-delimited stream fallback. Native ingress v4 separately configures bounded HTTP limits, path prefix and explicit proxy trust. Files POST is multipart/form-data with incremental parsing, 512MiB file and 512MiB+65536 wire ceilings; private client v4 max_file_body_bytes and native policy v5 file_body_bytes are explicit separate caps. Older policy versions retain their ordinary body limits. Files and Upload parts have fixed working reservations and separately charged persistent storage quotas, not a full-body buffer. Upload JSON create/complete/cancel and streamed64MiB parts use native client-scoped persistence; public expiry3600s, receipt-only grace86400s, final8GiB/8192parts/16384chunks bounds. Completion verifies actual bytes and optional MD5 before atomic File publication; cancellation has independent32MiB working reservation to remain admissible when data reservations fill. Ordinary aggregate is192MiB. GET file content streams original bytes with Content-Length; interrupted download closes without appending JSON/SSE or retrying. 96MiB ordinary application body ceiling with192MiB aggregate reservation; explicit client and ingress caps may be lower, existing configured caps are unchanged; capacity failure is HTTP503/body_capacity_exhausted/param=body before body read. This is not a RAM measurement. Exact GET metrics/config/capabilities/models share four observation connections, independent of four health/cancel controls and business capacity; observation overflow is HTTP503/observation_capacity_exhausted. Primary unclassified headers share its summed handler limit. Explicit operations-port adds a loopback-only independent eight-handler listener (four observation/four control); it rejects generation, preflight and unknown method/path before body, preserving client authentication and cancel authority. Operations headers share only its own eight slots; no local flood isolation. Operations total overflow is HTTP503/operations_capacity_exhausted. Both listeners close on shutdown or setup failure. Cancel body4096. JSON-generation POST uses application/json UTF-8 with no query strings; management GET supports its declared pagination/filter query and no body; methods exact; framing and header limits apply before parsing. Fixed first receive-failure counters exclude business validation."),
        ("model-and-credentials", ["src/server/input_contract.cpp", "src/server/chat_contract.cpp"],
         "If present model equals served identifier. request_id and fresh lowercase64hex cancel_token together; reserved auto prefix forbidden. Active ID registry/cancel authority are runtime checks, not idempotency. Optional immutable gateway policy scopes IDs, cancellation and cache keys by authenticated client. Wire IDs remain unchanged."),
        ("utf8-byte-length", ["src/server/input_contract.cpp", "src/server/text_stop.cpp"],
         "x-q4t-max-utf8-bytes counts encoded bytes, not codepoints/UTF-16. Historical names/parameter keys forbid C0, DEL and angle brackets; stop valid UTF-8 1..256 bytes, up to4."),
        ("message-profile", ["src/server/chat_template.cpp", "src/server/chat_prompt.cpp"],
         "System/developer instruction messages retain order as native system ChatML; no required user role. Participant names are JSON quoted with escaped angle brackets and limited to4096 UTF-8 bytes, never authorization identity. Assistant refusal strings/one refusal content part are rendered as text. An explicit null assistant content preserves the empty turn. Omitting assistant content requires tool calls, a legacy function call, a refusal string or an audio reference. Other media and content shapes remain role-checked. "
         "The x-q4t-assistant-history companion checks reasoning aliases and citation spans against "
         "the original Unicode code points, including refusal parts, before trimming."),
        ("reasoning-aliases", ["src/server/reasoning_options.cpp",
         "src/server/moderation.cpp", "src/server/eval_trajectory.cpp",
         "src/server/eval_stored_inputs.cpp", "src/server/eval_sampling.cpp"],
         "Only an assistant message can carry reasoning aliases. Two strings must agree byte-for-byte. "
         "A null alias defers to the other string in the template, moderation records and Evals replay. "
         "Equal nonempty aliases contribute once. Frozen Chat files retain their original message binding. "
         "A retry retains the saved sampling request. Hidden output preserves computation and usage."),
        ("historical-arguments", ["src/server/chat_tool_history.cpp", "src/server/chat_template.cpp"],
         "Identified API history and deprecated function_call preserve argument strings, including rejected input. Decodable objects use the native mapping when it preserves parameter types. Identified flat-XML history whose parameter types would collapse uses the JSON-quoted original arguments. Other strings are carried verbatim in a JSON-quoted assistant history record associated with the tool result. Unidentified native forms still require a mapping. Argument keys are JSON data, not function identifiers. Exact decimals, arbitrary keys and null/string identity survive rendering, with JSON wrapper and escaped markers when native XML is ambiguous. No silent parameter dropping."),
        ("historical-batches", ["src/server/chat_tool_history.cpp", "src/server/legacy_tools.cpp"],
         "In Chat, any ID in a batch requires valid unique IDs on all function and custom calls. "
         "Exactly one result per ID must follow in a contiguous group, in any order. "
         "IDs may repeat in later batches. Unlabelled native calls allow multiple unlabelled results. "
         "A legacy function_call requires an immediate function result with the same name. "
         "The x-q4t-tool-results companion checks these associations across messages."),
        ("tool-definitions", ["src/server/input_contract.cpp", "src/server/output_constraints.cpp"],
         "Function names unique. allowed_tools references declared unique names, filters template and grammar, and is checked again on actual output; required needs a nonempty subset, auto may be empty. Incremental tool fragments are provisional until successful whole-response terminal and EOF. Auto/raw parameter schemas advisory, but parameters/properties must be objects. A named choice must exist when compiling tool arguments; none mode removes tools and intentionally does not compile their argument schemas."),
        ("constraint-combinations", ["src/server/output_constraints.cpp", "src/server/text_stop.cpp"],
         "JSON output/none/required/named/strict tools/nonparallel nonempty tools activate constraints. Parsed messages required; text state caches use completed target-only snapshots with layout checking, request-local grammar/sampler and successful-response publication. Cache startup configuration must be enabled. Stop combinations validate complete visible JSON/tool values and their exact worker receipts before success; a discarded trailing receipt suffix is not published. Stop-enabled private requests retain a complete prompt snapshot, never an invisible computed output tail. JSON response_format and modern/legacy tools choose a JSON-content or tool-only branch; required/named force tools. Tool declarations max128 with safe names in constrained mode. Compiled description <=2MiB; resource rejection is distinct from invalid syntax. Incremental content/tool/reasoning deltas remain provisional until successful terminal and EOF."),
        ("schema-v2", ["src/server/output_schema.cpp", "src/server/schema_graph.cpp",
             "src/server/schema_grammar.cpp", "src/server/schema_token_guard.cpp",
             "src/server/schema_receipt.cpp", "src/server/schema_string.cpp",
             "src/server/schema_idna.cpp", "src/server/schema_idna.h",
             "src/server/schema_idna_data.inc", "src/server/structured_decoder.cpp"],
         "Messages expose the response schema and annotations as exact delimiter-safe system format data; shared preflight and cache prefix include those tokens. Raw prompt stays caller-owned. Official structured-output graph: local refs/defs/recursion/anyOf; root resolves to object and excludes root anyOf; closed objects and all properties required when strict. 5000 total properties/10 nesting levels/1000 enum values/120000 constrained characters, with15000 for string enums over250 members. Exact decimal enum/const, numeric bounds and multipleOf; Unicode lengths, arrays, patterns and9 formats. Additional bounded graph/grammar/worker resources fail explicitly. Hostname and email A-labels use native IDNA2008 checks with Unicode 15.1. A proven empty required content language fails compilation before generation when no alternative route exists. Native-format checks run only in the isolated worker; parent binds schema/tool/value receipts before successful terminal. Simple unambiguous trained XML is retained; rich tool arguments are one JSON object parameter with refs relocated only in model definitions. Published structural schema requires native semantic validation for refs, aggregate limits, exact relationships and strict requirements."),
        ("response-parser-prefix", ["src/server/chat_response_parser.cpp", "src/server/thinking_budget.cpp"],
         "Production parser and thinking budget initialization must accept native generation prefix. Real thinking closure token preparation remains execution-time validation."),
        ("model-refusal", ["include/q4t/server/refusal_frame.h", "src/server/chat_template.cpp",
             "src/server/chat_response_parser.cpp", "src/server/schema_token_guard.cpp",
             "src/server/schema_receipt.cpp", "src/server/token_logprobs.cpp",
             "src/server/responses_output.cpp"],
         "Parsed messages use the qwen3.8-openai-v4 template and a model-generated explicit refusal frame. Only the initial final-answer prefix recognizes it; ordinary strings, reasoning and tool arguments retain data semantics. Complete nonempty refusal has its own schema-worker receipt domain; missing or wrong receipts cannot bypass schema/tool validation. No keyword inference or moderation substitution. Chat JSON/SSE expose refusal and actual refusal token probabilities; Responses emits refusal parts and delta/done events with stable indices. Truncation/cancellation/error never becomes successful completion. Raw parse_response=false retains its caller-owned protocol."),
        ("sampling-and-choices", ["src/server/sampling.cpp", "src/server/chat_generation.cpp",
             "src/server/token_logprobs.cpp", "src/server/chat_choices.cpp"],
         "Default/null temperature=1; temperature0 is explicit greedy. Per-choice RNG from exact signed64 seed, top_p nucleus, generated-history penalties and token bias are applied to actual target logits after candidate masks. Non-greedy/logprob requests bypass greedy MTP/packed argmax. Token bias IDs must be distinct numerically and in the served vocabulary. Logprobs describe raw finite vocabulary distribution before masks/penalties; selected outside raw top20 is -9999. Hidden-only tokens excluded, boundary-crossing tokens retain actual bytes/probability once. Choices share one request/cancel/admission and prompt charge; output quota/usage sum across choices. JSON response<=32MiB; pending/collected probability storage each<=16MiB."),
        ("chat-model-discovery", ["include/q4t/server/model_catalog.h",
            "src/server/model_catalog.cpp", "src/server/chat_capabilities.cpp",
            "src/server/chat_metrics.cpp", "src/server/chat_plan.cpp"],
         "Capabilities identify the served Chat model and up to 32 exact UTF-8 aliases. "
         "An absent alias list in earlier replies confirms only the canonical name. "
         "Other models listed for embedding, ASR or speech are separate. "
         "Preflight retains the canonical name and echoes a validated alias as requested_model. "
         "Chat completions retain the requested name."),
        ("configured-capabilities", ["src/server/chat_plan.cpp"],
         "Structured backend must actually be built; state caches require their effective enabled configuration. Probe flags describe hypothetical config; they do not prove a running backend or cache."),
        ("token-and-slot-budget", ["src/server/chat_plan.cpp", "include/q4t/server/prefix_cache_policy.h"],
         "Production tokenizer and max_len determine input/output allowance. Uniform clips output, explicit capacity fits full capped budget; prefix seed must match configured checkpoint and fit prompt. Optional preflight preview has conservative encoded8MiB bound."),
        ("startup-memory-admission", ["include/q4t/server/startup_admission.h",
             "src/server/server_options.cpp", "src/server/chat_server.cpp",
             "src/server/chat_plan.cpp"],
         "Fresh global MemAvailable checks before metadata, before either model allocation path, and before readiness. Default2048MiB headroom; preallocation also requires the existing allocation peak estimate. Missing/inconsistent observation, missing estimate or overflow stops startup. Zero or --no-budget explicitly bypasses this guard; request memory admission remains independent. Effective configuration exposes all three snapshots. No reservation, silent capacity retry or physical RAM hard-limit guarantee."),
        ("cuda-allocation-quota", ["include/q4t/runtime/allocation_quota.h",
             "include/q4t/runtime/cuda_allocation_quota.h",
             "src/runtime/cuda_allocation_quota.cpp",
             "src/runtime/cuda_quota_backend.h",
             "include/q4t/server/cuda_quota_policy.h",
             "include/q4t/server/cuda_quota_metrics.h",
             "include/q4t/runtime/reservation_owner.h",
             "include/q4t/runtime/startup_reservation.h",
             "src/runtime/startup_reservation.cpp",
             "cmake/CudaCleanupBoundary.cmake"],
         "Eager startup reservations reject a plan larger than the verified MPS client ceiling or the resolved q4t allocation quota before the first allocation. Production-linked CUDA requested-byte quota covers device, managed, both pinned APIs and async allocations, including startup physical reservations and process caches. Default auto resolves mem_fraction times MemTotal; zero explicitly disables, independently of no-budget. Fixed tables reject before backend. Take does not double charge; async free remains pending until a successful matching-generation stream or device synchronization. Event and stream destruction are not completion credit. Direct recoverable serve buffers report cuda_allocation_quota_exhausted; partial model execution failures keep existing stop policy. Configure once per process. External DSOs, host heap, file cache, driver and retained CUDA pools are excluded: not a physical RAM limit."),
        ("cuda-async-pool", ["src/runtime/cuda_allocation_quota.cpp",
             "src/server/chat_server.cpp", "src/server/chat_plan.cpp",
             "tools/serve_service/capacity.py", "tools/serve_ops/contracts.py"],
         "An explicit cuda-async-pool-limit-mib creates a private CUDA pool for q4t-linked cudaMallocAsync. Startup verifies the exact maximum, and captured or foreign-device allocations are refused. Zero preserves the device allocator. The device default and external libraries keep their own allocation policies. Managed primary and light profiles bind the same maximum."),
        ("device-memory-failure", ["include/q4t/server/device_memory.h",
             "src/server/cuda_memory_backend.h", "src/server/chat_device_memory.cpp",
             "src/server/chat_server.cpp", "src/server/chat_generation.cpp"],
         "Serve-owned text and scheduler buffers distinguish proven capacity exhaustion from other device failures. Only a known OOM indicator may be consumed: optional buffers fall back, required request buffers return device_memory_exhausted (JSON503 or SSE error). Other device or any release failure closes readiness and stops serve with nonzero exit. Release ownership is consumed once and checked before successful terminal/cache publication. Untyped MTP preparation failure drains and stops. Media and model-internal allocations/releases are not fully covered. This is not physical RAM reservation or a hard limit."),
        ("backend-cleanup", ["include/q4t/runtime/cleanup_policy.h",
             "src/runtime/startup_reservation.cpp", "cmake/CudaCleanupBoundary.cmake",
             "src/model/model.cu", "src/model/model_owner.cpp", "src/mtp/mtp.cu",
             "src/server/chat_server.cpp"],
         "Production q4t links checked direct CUDA free/freeAsync/freeHost/eventDestroy/streamDestroy/streamSynchronize/deviceSynchronize/eventSynchronize calls. Unknown cleanup/completion fails closed with immediate exit1, no destructor retry and no guaranteed HTTP error. Only the explicit serving cudaFree owner may receive errors to stop/drain and publish its existing error protocol. External shared-library internals and other executables are outside this link boundary. Successful async free/destroy does not prove completion or physical reclaim. Requested MTP load failure stops either startup path; --no-mtp remains explicit opt-out. Model load completion is checked before source release; failed MTP load drains before loader destruction. No model arithmetic change or complete media allocation guarantee."),
        ("media-admission-v2", ["include/q4t/vision/media_plan.h",
             "src/vision/media_plan.cpp", "include/q4t/vision/processor.h",
             "src/vision/processor.cpp", "src/vision/vision.cu",
             "src/vision/raster.cpp",
             "src/vision/raster_gif.cpp",
             "src/vision/raster_jpeg.cpp",
             "src/vision/raster_png.cpp",
             "include/q4t/vision/raster.h",
             "src/vision/raster_internal.h",
             "src/vision/png_crc.h",
             "src/io/inflate.cpp",
             "include/q4t/io/inflate.h",
             "include/q4t/server/media_admission.h", "src/server/media_admission.cpp",
             "src/server/chat_contract.cpp", "src/server/chat_prompt.cpp",
             "src/server/chat_input.cpp", "src/server/chat_generation.cpp",
             "include/q4t/model/vision_positions.h", "include/q4t/vision/configuration.h"],
         "Direct Chat accepts image_url and video_frames only in user messages. Single images allow auto, low, high or original detail. Videos allow auto, low or high detail. Individual frames allow only auto detail and inline PNG, JPEG or static GIF as canonical padded Base64 or a matching data URI. If supplied, video_timestamps must be within [0,86400] seconds before rounding, with one value per frame, strictly increasing as doubles and no underflow to zero. All item/frame source and geometry limits precede decoding. Video prompt has averaged pair timestamps and one t=1 block per temporal group. Nearest-even geometry matches the fixed reference; odd frames repeat the last frame. Shared host plan expands tokens before preflight/slot/output/client/TPM budgeting; processor reuses the geometry and verifies decoded size. Native raster output and heap workspaces share the 256MiB quota with RAII cleanup before quota400 or actual bad_alloc503. Cancellation checks item/frame boundaries and before GPU, not preemption of a decode/kernel. Attention limit is queried from current device default minus static shared and function dynamic maximum; unknown fails requested media startup. Policy values are exposed in configuration/discovery. These logical limits do not bound allocator internal realloc peaks or reserve whole-server physical RAM. GPU/HTTP acceptance is separate."),
        ("runtime-memory-admission", ["src/runtime/system_memory.cpp",
             "src/server/memory_admission.cpp", "src/server/chat_memory.cpp",
             "src/server/chat_http.cpp", "src/server/chat_admission.cpp"],
         "Configurable Linux-wide MemAvailable gate, independent of startup allocation estimates; default2048MiB floor, 512MiB recovery margin, 250ms cached observation with fresh preparation and slot handoff. Missing/invalid samples reject new chat/preflight work, including queued requests; readiness closes, liveness/control remain available and active generations continue. No byte reservation, CUDA allocation or whole-server/cgroup hard-limit guarantee."),
        ("runtime-admission", ["src/server/chat_generation.cpp", "src/server/chat_preflight.cpp",
             "src/server/chat_admission.cpp", "include/q4t/server/request_admission.h",
             "include/q4t/server/sequence_admission.h", "src/server/server_options.cpp"],
         "Availability/registry/cache lease/GPU health/deadline/cancellation/grammar compilation are not established by schema or offline probe. Chat/preflight share a configured inflight bound through output cleanup; only generation enters the separately bounded capacity-FIFO slot queue after preparation. Queue fullness can reject independently of whole-server RAM and connection/body limits. Preflight does not reserve slots or guarantee execution or answer quality."),
        ("owned-mps-health", ["include/q4t/server/owned_mps_client.h",
             "src/server/chat_health.cpp", "src/server/chat_server.cpp",
             "src/server/chat_metrics.cpp"],
         "A private MPS client receives the bound execution server's live kernel pidfd before loading weights. Its exit closes readiness and rejects new model work with gpu_unhealthy. The administrative endpoint and NVML are not required for this health check."),
        ("permanent-model-health", ["include/q4t/runtime/model_health.h",
             "include/q4t/server/service_health.h", "src/ple/page_reader.cpp",
             "src/ple/linux_read_ring.h",
             "src/ple/ple_embedding.cpp", "src/server/chat_health.cpp",
             "src/server/chat_http.cpp", "src/server/chat_metrics.cpp",
             "src/server/chat_generation.cpp", "src/server/chat_preflight.cpp",
             "src/server/chat_admission.cpp", "src/server/chat_scheduler.cpp"],
         "Permanent PLE read and existing upload failures latch on the dependency instance. Healthy CUDA alone cannot keep readiness open. Ready/health endpoints return503 and q4t_ready=0 while liveness remains independent; pure reader faults do not change gpu_healthy. New Chat/preflight, slot handoff and execution check the same state. Model faults use model_unhealthy; an already-started stream uses the existing single error terminal when writable. Successful short-read retries, memory recovery and NVML observations cannot clear a permanent fault. No automatic dependency reload or request replay. Existing fatal CUDA completion/cleanup can exit1 before HTTP reporting; that boundary is unchanged.")]
    rules.append(("native-optional-cache-isolation", [
        "include/q4t/server/cache_io.h", "include/q4t/server/cache_health.h",
        "src/server/cache_io.cpp", "src/server/cache_protocol.h",
        "src/server/cache_worker.cpp", "src/server/grammar_process.cpp",
        "src/server/session_cache.cpp", "src/server/chat_preflight.cpp",
        "src/server/chat_server.cpp"],
        "Private and prefix snapshots use independent exec-only filesystem workers, not an external gateway. The model owns tensor copies and byte checksums; workers inherit no model/GPU lease descriptors. Each file IPC operation waits at most two seconds and checks cancellation; normal multiblock transfers still obey the request deadline. A missing receipt invalidates that cache generation; no write, request or model work is replayed. One controller and worker per domain retain capacity through unconfirmed cleanup; replacement requires actual reap and at most three starts per minute. Optional cache unavailability does not close core readiness or restart a healthy model. Session leases remain held, partial restores require model-state reset, and only successful completion publishes snapshots. Disk charges include actual allocated blocks. Config cache_io reports availability, recovery and observed RSS without directory/session data; three bounded 8MiB payload buffers plus at most4096 initialization bytes are unified RAM, not a whole-process cap or CPU offload."))
    rules.append(("native-completions-and-models", [
        "include/q4t/server/model_catalog.h", "src/server/model_catalog.cpp",
        "include/q4t/server/completion_plan.h", "src/server/completion_plan.cpp",
        "include/q4t/server/completion_response.h", "src/server/completion_response.cpp",
        "src/server/chat_generation.cpp", "src/server/token_logprobs.cpp",
        "src/server/sampling.cpp", "include/q4t/text/pretokenizer.h",
        "include/q4t/text/unicode.h", "include/q4t/text/unicode_data.h", "src/text/unicode.cpp",
        "include/q4t/text/tokenizer.h", "src/text/tokenizer.cpp",
        "src/server/chat_http.cpp", "src/server/chat_metrics.cpp",
        "src/server/client_request.cpp", "src/service/ingress_main.cpp"],
        "Raw Completions execute strings, homogeneous prompt batches, exact token IDs and token batches. Empty/null document uses one actual endoftext seed. Default/null max_tokens16, zero allowed. n/best_of independent candidates share one request/cancel/quota; at most128 batch candidates. best_of>=n and selection cannot stream; rank by full actual mean generated-token logprob including EOS, stable candidate-order ties; all work charged. No Chat template or reasoning/tool stripping. Echo preserves original string with NFC source offsets or repaired decoded IDs; prompt probabilities are teacher-forced from real target logits in bounded16-row readbacks, first unconditional token null. Sampled probability is full raw distribution, independent of Chat's top20 sentinel. Suffix uses actual model FIM tokens, preserving raw prefix IDs. JSON/SSE text_completion carries parallel probability arrays and Unicode character offsets; successful final usage/DONE only after all choices and cleanup. Optional stream obfuscation defaults on. Models register stable process-lifetime created and explicit aliases; no per-query timestamp. GET detail percent-decodes once; unknown404; loaded base model DELETE403 and never modifies read-only assets. Alias lookup shared by Chat/preflight/Completions; served name/aliases configurable, no external gateway required."))
    rules.append(("stored-write-receipts", [
        "include/q4t/server/stored_write.h", "src/server/stored_write.cpp",
        "src/server/chat_storage.cpp", "src/server/conversation_api.cpp",
        "src/server/conversation_state.cpp", "src/server/object_retention.cpp",
        "src/server/chat_capabilities.cpp",
        "src/server/responses_api.cpp", "src/server/responses_state.cpp",
        "src/server/chat_http.cpp", "src/server/http_request.cpp"],
        "Stored Chat creation and metadata, conversation create, update and append, and "
        "POST /v1/responses with storage enabled support "
        "24-hour owner-scoped Idempotency-Key receipts. q4t_replay_only=true "
        "requires the original key, target and body. A missing or expired receipt "
        "cannot authorize a new write in lookup-only mode or on marked SDK retries. "
        "Chat creation requires store=true. It claims one execution before file or "
        "model work. Lookup requires the same private operation ID on the completed "
        "resource. Missing, pending, deleted and replaced answers remain unknown. "
        "A match returns the current JSON or reconstructs Chat SSE from that answer. "
        "For Responses the key requires store=true (default), binds the multi-agent "
        "selector, and commits with the initial queued or in_progress state. "
        "A match reads the original resource or event stream in its current state "
        "without submitting another generation. A different request conflicts. "
        "Receipts do not pin resources or items. A valid conversation or "
        "conversation item DELETE with positive X-Stainless-Retry-Count returns "
        "409 stored_write_outcome_unknown with X-Should-Retry false before "
        "storage access. Check current membership and revision before deciding "
        "whether to issue a new delete. An absent or zero count is a new intent."))
    rules.append(("native-responses-conversations", [
        "src/server/responses_plan.cpp", "src/server/responses_execution.cpp",
        "src/server/responses_api.cpp", "src/server/responses_state.cpp",
        "src/server/responses_jobs.cpp", "src/server/responses_owner.cpp",
        "src/server/responses_output.cpp", "src/server/conversation_api.cpp",
        "src/server/conversation_state.cpp", "src/server/object_store.cpp",
        "include/q4t/server/tool_result_contracts.h",
        "src/server/tool_result_contracts.cpp", "src/server/tool_result_schema.cpp",
        "src/server/application_query.cpp", "include/q4t/server/application_routes.h",
        "src/server/chat_responses.cpp"],
        "Responses share native model execution and preserve item identities, actual token usage/probabilities and original sequenced events; no Chat DONE. Store defaults true, previous instructions do not carry forward, client-scoped history and conversation commits use isolated bounded object I/O and atomic revision-checked transactions. Background owns its admission permit and original deadline independently of subscribers. Serialized retained input is charged once per live job; default512MiB aggregate, configured by --background-max-input-mib from1 to2048MiB, separate from HTTP and persistent storage quotas; this is not a process RSS bound; cancel is idempotent empty POST returning200, with independent bounded cancellation capacity. Temporary background records cover execution then600 seconds. Recovery proves old execution owner death using boot/PID birth/namespace identity: queued may resume original ID, started fails with saved partial output and is never replayed. Storage/monitor failure cannot restart the model or close healthy core readiness. Conversations support CRUD, item append/list/retrieve/delete and include projection. "
        "Create and append validate new tool declarations and matched results "
        "before committing any items or receipt. String results use the "
        "invocation's output_schema. Content arrays and isolated results "
        "without a matching call retain their own item contracts. References "
        "report only the submitted item index. Application queries use closed per-route fields with exact integers, true/false booleans and include arrays; other routes keep prior query rejection. State APIs, shape validation and capability declarations do not complete pending compaction/summary/encryption/file/tool executors."))
    rules.append(("native-application-retention", [
        "include/q4t/server/object_retention.h", "src/server/object_retention.cpp",
        "src/server/object_worker.cpp", "src/server/object_store.cpp",
        "src/server/state_key_admin.cpp", "src/server/state_retention_cli.cpp"],
        "Expiry collection preserves queued/in_progress tasks until recovery has durably recorded a terminal state, and follows typed same-owner references from retained roots. Expired unrooted cycles can be collected; unknown lifecycle/shape preserves that owner's records and is reported. No references are extracted from user text or tool arguments. Permanent conversations/prompts retain explicit-delete semantics; permanent orphan items require an explicit creation-time cutoff, not an inferred orphan age. Native same-UID state-retention inspect/collect uses the existing bounded isolated store/admin channel. Inspect does not apply proposed cleanup; collect rechecks the exact SHA256 plan and returns409 on state/eligibility change. At most128 selected objects from one owner per atomic journal transaction; inspect again for further batches. Planner bounds100000 nodes,64MiB metadata estimate and2M references; resource failure retains data and does not deny otherwise usable CRUD. Lost mutation receipt is commit_unknown with no replay; reinspection/recovery uses the existing journal. Offline access requires exclusive store ownership. No business payload/key bytes in receipts; maintenance errors cannot restart a model or close healthy core readiness."))
    rules.append(("native-application-startup", [
        "include/q4t/server/application_owner.h", "src/server/application_owner.cpp",
        "include/q4t/server/chat_server.h", "src/server/chat_server.cpp",
        "src/server/chat_http.cpp", "src/server/chat_preflight.cpp",
        "src/server/responses_jobs.cpp", "src/server/batch_jobs.cpp"],
        "Initial Responses and Batch owner construction and the initial Responses recovery scanner retry independently: at least250ms after a failure and at most3failed attempts per rolling60s window. Only initial failures retry; a published owner is never replaced, including failed/stuck owners holding tasks. Acquire/release publication keeps borrowed owners valid until requests and tasks drain. Partial thread construction is stopped/joined before retry. Stop intent prevents future attempts and stops an in-flight newly created owner at publication; signal handling remains lock-free atomic only. Native config reports startup state, attempts/failures/recoveries, retry delay and bounded failure classification. Startup failure never changes healthy model readiness or restarts inference. Existing original queued/started task recovery semantics remain unchanged; actual business/release evidence is separate from this declaration."))
    rules.append(("native-batches", [
        "include/q4t/server/batch_api.h", "src/server/batch_api.cpp",
        "src/server/batch_input.cpp", "src/server/batch_state.cpp",
        "src/server/batch_results.cpp", "src/server/batch_jobs.cpp",
        "src/server/batch_finalization.cpp", "include/q4t/server/batch_finalization.h",
        "src/server/batch_usage.cpp", "include/q4t/server/batch_usage.h",
        "include/q4t/server/actual_usage.h", "src/server/chat_generation.cpp",
        "src/server/chat_model_step.cpp", "src/server/responses_output.cpp",
        "src/server/responses_execution.cpp", "src/server/http_response.cpp",
        "src/server/batch_response_link.cpp", "include/q4t/server/batch_response_link.h",
        "src/server/responses_execution_inputs.cpp", "src/server/responses_state.cpp",
        "src/server/object_retention.cpp",
        "src/server/batch_budget.cpp", "src/server/batch_preparation.cpp",
        "src/server/batch_validation.cpp", "src/server/batch_execution.cpp",
        "src/server/responses_jobs.cpp", "src/server/client_policy.cpp",
        "src/server/client_rate_state.cpp", "src/server/chat_http.cpp",
        "src/server/chat_server.cpp", "src/server/object_store_options.cpp",
        "src/server/server_options.cpp", "include/q4t/server/server_options.h",
        "include/q4t/server/application_routes.h", "src/service/ingress_main.cpp"],
        "Native create/retrieve/list/cancel with authenticated scope and original 24h window. Frozen JSONL accepts at most50000 rows/200000000 bytes. Queue input tokens are atomic per canonical model and client/model; legacy frozen input is recounted without replay. Separate Batch minute pools precharge all native steps before a durable row start; temporary shortage yields without data/result leases, impossible whole-window budgets are finite failures. Queued background Responses transfer the same precharge; recovery preserves original identity/deadline and reacquires current-policy data/rate admission. Actual finite result usage commits atomically with its row and count; cached/reasoning details remain actual. Missing, malformed or overflowed usage is unknown and never a fabricated zero. Original legacy results are recounted before any new row/finalization, with no model replay. Batch Chat observes unbounded reasoning without forcing tokens. Background rows atomically reserve the original Response binding with their start ticket and wait fairly for its terminal plus executor cleanup; cancellation reaches that owner, and process recovery never resubmits the row. Active parent references protect the Response from TTL collection and explicit deletion until the result is copied. Native drained failures/cancellation capture committed input before sequence reset and accepted output including reasoning/cache details, merge internal preparation and preserve choice/step counting; reservations are never usage. Responses failure/cancel resources and SSE terminal carry known observations; private Batch row capture commits with original result/count and supports restart recount without changing standard HTTP error bodies. Live checkpoints never claim complete usage; unsaved work after actual process death remains unknown. Actual model business/release acceptance remains required. Started work or unknown starts never replay. Deterministic output byte/chunk exhaustion records a private bounded aggregation failure and rebuilds only complete-row result prefixes without model replay; partial Files and failed terminal commit atomically. Queue admission releases at terminal, while original result pages remain referenced only through output expiry. Temporary storage quota or unknown receipts retain their existing reconciliation semantics. CLI worker/job/result/input budgets and auxiliary health are native; failure never restarts a healthy model. Available model endpoints and still-required backends are separately reported, and actual business/release evidence is independent of these structural declarations."))
    rules.append(("chat-input-output-moderation", [
        "include/q4t/server/chat_moderation.h", "src/server/chat_moderation.cpp",
        "include/q4t/server/moderation_options.h", "src/server/moderation.cpp",
        "src/server/chat_contract.cpp", "src/server/chat_plan.cpp",
        "src/server/chat_generation.cpp", "src/server/batch_budget.cpp",
        "src/server/chat_model_step.h", "src/server/chat_storage.cpp",
        "tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs"],
        "Chat moderation selects the served model or a configured alias with independent input/output score or block policy; null disables it. Actual expanded messages and aggregate content from all generated choices are classified in two bounded native steps with 512 output tokens each. Reports use standard moderation_results wrappers or explicit errors and separate actual classifier usage. Block holds original SSE pieces within 32MiB and publishes/stores only reviewed output; a flagged result removes every choice body, call and probability and ends content_filter. Score retains explicit classifier errors, never zero-filled safety. One external RPM/cancel/admission owner covers both steps and primary work; actual cumulative input/output is charged, Batch precharges the dynamic input ceiling and 1024 auxiliary output. A serial classifier borrows the original grammar admission only after the primary decoder/slot is released. The Q4T Python and Node clients require the requested review and separate classifier usage. One empty-choices review chunk follows all candidates and can carry or precede final usage. Block decisions must agree with every choice before a caller receives an answer or tool plan. Saved tool requests retain the same checks. Local 13-category scores at threshold0.5 are not cloud calibration; other actual backends remain required work."))
    rules.append(("native-standalone-moderations", [
        "include/q4t/server/moderations_plan.h", "src/server/moderations_plan.cpp",
        "include/q4t/server/moderations_execution.h", "src/server/moderations_execution.cpp",
        "src/server/moderation.cpp", "src/server/chat_moderations.cpp",
        "src/server/chat_model_step.cpp", "src/server/model_preparation.cpp",
        "src/server/batch_preparation.cpp", "src/server/batch_budget.cpp",
        "src/server/chat_http.cpp", "src/server/chat_responses.cpp"],
        "Native moderation runs actual structured classification with the served model or configured alias; omitted model selects the served checkpoint, returned model is canonical. One string or a flat text/image content group yields one result; string arrays yield ordered individual results. Bounds32text inputs/256content parts/1MiB aggregate text; each classifier has512output tokens and real13category scores, local threshold0.5 without cloud calibration. One external admission/cancel owner and RPM span all steps, cumulative input/output use the same client quota; Batch precharges its independent pool with exact native templates and all classifier output before starting its original row. Missing, invalid, incomplete or cancelled scores return a finite error and no partial success/zero-filled safe result. Device/grammar resources drain before the terminal, actual work survives errors and private Batch capture; standard public response contains only id/model/results. Other model families remain required work; schema validity or capabilities do not claim business acceptance."))
    rules.append(("native-final-hidden-embeddings", [
        "include/q4t/server/embeddings_plan.h", "src/server/embeddings_plan.cpp",
        "include/q4t/server/embeddings_execution.h", "src/server/embeddings_execution.cpp",
        "include/q4t/server/embedding_metadata.h", "src/server/embedding_metadata.cpp",
        "include/q4t/model/model_head.h", "src/model/model_head.cu",
        "include/q4t/io/json.h", "src/io/json.cpp", "src/server/chat_embeddings.cpp",
        "src/server/finite_response.cpp", "src/server/batch_budget.cpp",
        "src/server/batch_preparation.cpp", "src/server/batch_validation.cpp",
        "src/server/batch_input.cpp", "src/server/batch_results.cpp",
        "src/server/batch_usage.cpp", "src/server/batch_execution.cpp",
        "src/server/chat_responses.cpp", "src/server/chat_http.cpp"],
        "Native LAST final-mixer hidden states, default2560 dimensions and L2 normalization. Requested dimensions select a prefix then normalize, without a retrieval-training or Matryoshka quality claim. Required served model and raw input support string/string-array/token-array/token-matrix, no ChatML or truncation; limits2048 inputs,8192/model-context tokens per input,300000 cumulative plus client input policy. Float JSON round-trips FP32; base64 is little-endian IEEE754 FP32, supporting the SDK default decoder. One RPM and committed input work, no generated output; cancellation/error drain the real slot/device owners and preserve partial actual usage. Dedicated400000-node input budget and validated metadata projections handle finite large vectors without a giant output DOM or changing ordinary Chat limits. Native Batch original-request binding, input count, precharge, result/usage/recovery use the same endpoint contract. No partial success, zero placeholders, synthesized model floats or silent invalid norm. Actual CPU/model/SDK acceptance and delivery remain separate evidence."))
    rules.append(("chat-style-and-stream-padding", [
        "include/q4t/server/generation_style.h", "src/server/chat_contract.cpp",
        "src/server/chat_template.cpp", "src/server/chat_generation.cpp",
        "src/server/http_response.cpp", "src/server/responses_plan.cpp"],
        "Chat reasoning_effort accepts none/minimal/low/medium/high/xhigh/max and null; "
        "omitted/null default medium. Nested template presence takes precedence, including null. "
        "none selects the native closed-thinking prefix; explicit enable_thinking=false also disables thinking. "
        "Effort and verbosity low/medium/high/null use native instructions, not numerical compute guarantees. "
        "Style guidance does not insert source messages or change their source coordinates. "
        "Chat stream_options object requires stream=true; include_obfuscation is boolean and defaults true. "
        "Role/content/reasoning/tool/choice-finish deltas receive random transport padding; usage-only terminal, "
        "DONE, errors and heartbeats keep their own shape. Opt-out does not change content or usage."))
    rules.append(("attribution-tier-and-reasoning-defaults", [
        "src/server/input_contract.cpp", "src/server/chat_contract.cpp",
        "src/server/chat_choices.cpp", "src/server/http_response.cpp",
        "src/server/chat_generation.cpp", "src/server/chat_storage.cpp",
        "include/q4t/server/request_diagnostics.h",
        "include/q4t/server/responses_plan.h", "src/server/responses_plan.cpp",
        "src/server/responses_execution.cpp"],
        "Chat and Responses safety_identifier is nullable text with at most 128 Unicode characters. "
        "It does not grant authority or select a quota/cache scope, and never enters model prompts. "
        "Existing diagnostics and stored Chat private attribution retain a client-scoped SHA256 digest, "
        "not raw caller text. Chat service_tier accepts the frozen enum/null; omitted/null requests auto. "
        "The native pool actually uses default and reports default in JSON, all SSE chunks and storage, "
        "without advertising requested fast/priority treatment. Responses omitted/null effort defaults "
        "to medium for new work. Queued recovery binds the originally accepted effective effort from "
        "the snapshot and events, rejects missing/invalid/conflicting identities, and preserves the "
        "original request and journal; no automatic replay of started work. Legacy queued attribution "
        "up to the prior 4096-character limit is retained only when the original request, snapshot "
        "and both queued events agree; new work keeps the 128-character bound."))
    paths = sorted({p for _, sources, _ in rules for p in sources})
    return dict(profile="q4t-input-semantics-v1", required=True,
        structural_schema="serve-chat-request-v1.schema.json",
        offline_probe="tools/serve_protocol/contract_probe.cpp",
        probe_excludes=["HTTP framing", "tokenization", "token/slot admission",
            "grammar compilation", "runtime availability", "model execution"],
        runtime_preflight="POST /v1/chat/preflight",
        rules=[dict(id=name, sources=sources, contract=description)
               for name, sources, description in rules],
        sources_sha256={p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths})


def ingress_authentication(paths, unauthorized):
    """Describe credential admission at the managed listener."""
    def bearer(description):
        return dict(type="http", scheme="bearer", description=description)

    schemes = dict(
        ProjectKey=bearer("API key for the configured project client."),
        ChatKitSession=bearer("Client secret issued by the ChatKit session."),
        AttachmentUpload=bearer("Bearer ticket supplied in this attachment's upload descriptor."),
        PreviewTicket=dict(type="apiKey", **{"in": "query"}, name="ticket",
                           **{"x-q4t-value-schema": dict(type="string", pattern="^ckpv_[A-Za-z0-9._-]+$")},
                           description="Use the signed preview URL supplied with the attachment."),
        RealtimeSession=bearer("Ephemeral client secret issued for this Realtime session and transport. "
                               "Sideband access by call ID requires a project key."),
        WebSocketProtocol=dict(type="apiKey", **{"in": "header"}, name="Sec-WebSocket-Protocol",
            description="Offer openai-insecure-api-key.<credential> alongside the selected WebSocket "
                        "protocol. Supply a project key or a Realtime secret on an eligible session upgrade."))
    upload = "/v1/chatkit/attachments/{session_id}/{file_id}"
    browser = {("post", "/v1/chatkit"): "ChatKitSession",
               ("post", "/v1/chatkit/attachments"): "ChatKitSession",
               ("put", upload): "AttachmentUpload",
               ("get", upload + "/preview"): "PreviewTicket"}
    realtime = {("get", "/v1/realtime"), ("get", "/v1/realtime/translations"),
                ("post", "/v1/realtime/calls"), ("post", "/v1/realtime/translations/calls")}
    websocket = {"/v1/realtime", "/v1/realtime/translations", "/v1/live/sessions",
                 "/v1/live/sessions/{session_id}/fork", "/v1/live/sessions/{session_id}/attach"}
    for path, methods in paths.items():
        for method, operation in methods.items():
            if path in ("/v1/config", "/metrics"):
                operation["security"] = []
                operation["servers"] = [dict(url="http://127.0.0.1:8080",
                    description="Trusted local runner. Select the configured local operations listener.")]
                continue
            target = method, path
            upgrade = method == "get" and path in websocket
            if target in browser:
                operation["security"] = [{browser[target]: []}]
            elif target in realtime or upgrade:
                alternatives = [{"ProjectKey": []}]
                if target in realtime:
                    alternatives.append({"RealtimeSession": []})
                if upgrade:
                    alternatives.append({"WebSocketProtocol": []})
                operation["security"] = alternatives
            operation["responses"]["401"] = {"$ref": "#/components/responses/Unauthorized"}
    return dict(securitySchemes=schemes, responses=dict(Unauthorized=unauthorized))


def chat_receipt_schema():
    """Only the creation endpoint can read a receipt. Preflight stays closed."""
    from tools.serve_chat_storage.build_contract import replay_only
    # The media profile extends the text request with the same top-level rules.
    # Refer to its closed fields and conditions without copying nested schemas.
    original = vision_schema()
    def source(path):
        return {"$ref": "serve-vision-request-v1.schema.json#/" + path}
    properties = {name: source("properties/" + name) for name in original["properties"]}
    properties.update(store=dict(const=True), q4t_replay_only=replay_only())
    # Root companion rules are siblings of properties and allOf. Preserve
    # them when adding the lookup-only controls to the original request.
    checks = {k: v for k, v in original.items() if k.startswith("x-q4t-")}
    return dict(obj(properties, ("store", "q4t_replay_only")),
                oneOf=original["oneOf"], dependentRequired=original["dependentRequired"],
                allOf=[source("allOf/" + str(i)) for i in range(len(original["allOf"]))],
                **checks)


def openapi():
    from tools.serve_protocol.event_schema import event_stream
    external = lambda file, fragment="": {"$ref": file + fragment}
    response = lambda schema, description="JSON response": dict(description=description,
        headers={"X-Request-Id": dict(schema=dict(type="string",
            pattern="^[A-Za-z0-9_.:-]{1,128}$"), description="Trace only; not cancellation credentials or an idempotency key")},
        content={"application/json": dict(schema=schema)})
    error = external("serve-transport-v1.schema.json", "#/$defs/error")
    chat = dict(anyOf=[external("serve-chat-request-v1.schema.json"),
                       external("serve-vision-request-v1.schema.json")],
        **{"x-q4t-media-profile": "Enable media with --allow-media --max-seq 1 and check runtime.media_enabled. The text MTP draft can be loaded. Requests with visual tokens use target-only decoding. video_frames and video_timestamps are Q4T extensions."})
    cancel = obj(request_credentials(), ("request_id", "cancel_token"))
    preflight = obj(dict(request=chat, include_prompt=dict(type="boolean", default=False),
                         include_token_ids=dict(type="boolean", default=False)), ("request",))
    paths = {}
    identifier = dict(type="string", minLength=1, maxLength=256,
        pattern=r"^[^\u0000-\u0020\u007f]+$", **{"x-q4t-max-utf8-bytes": 256})
    capabilities = dict(type="object", description="The Chat model and its configured aliases. "
        "Earlier replies without model_aliases confirm only the primary name.",
        required=["object", "schema_version", "model", "protocol_source_sha256"],
        properties=dict(object=dict(const="q4t.capabilities"), schema_version=dict(const=1),
            model=identifier, model_aliases=dict(type="array", maxItems=32, uniqueItems=True,
                items=identifier, description="Distinct from the canonical Chat model."),
            protocol_source_sha256=dict(type="string", pattern="^[0-9a-f]{64}$")))
    model = obj(dict(id=identifier, object=dict(const="model"), created=dict(type="integer"),
                    owned_by=dict(const="q4t")), ("id", "object", "created", "owned_by"))
    # One Chat model and its aliases, embedding, ASR and three speech models.
    models = obj(dict(object=dict(const="list"), data=dict(type="array", minItems=1,
        maxItems=38, items=model)), ("object", "data"))
    health = obj(dict(status=dict(enum=["ok", "unhealthy"]), gpu_healthy=dict(type="boolean"),
        requests_running=dict(type="integer", minimum=0), seq_slots_free=dict(type="integer", minimum=0),
        seq_slots_total=dict(type="integer", minimum=1)),
        ("status", "gpu_healthy", "requests_running", "seq_slots_free", "seq_slots_total"))
    endpoints = [
        ("/v1/completions", "post", external("serve-completion-request-v1.schema.json"),
         external("serve-completion-transport-v1.schema.json", "#/$defs/completion")),
        ("/v1/chat/completions", "post",
         dict(chat, anyOf=[*chat["anyOf"], chat_receipt_schema()]),
         external("serve-transport-v1.schema.json", "#/$defs/completion")),
        ("/v1/chat/preflight", "post", preflight, external("serve-preflight-v1.schema.json")),
        ("/v1/requests/cancel", "post", cancel,
         obj(dict(cancel_requested=dict(const=True)), ("cancel_requested",))),
        ("/v1/models", "get", None, models),
        ("/v1/models/{model}", "get", None, model),
        ("/v1/models/{model}", "delete", None, None),
        ("/v1/capabilities", "get", None, capabilities),
        ("/v1/config", "get", None, external("serve-config-v1.schema.json")),
        ("/healthz", "get", None, health),
        ("/livez", "get", None, external("serve-transport-v1.schema.json", "#/$defs/readiness")),
        ("/readyz", "get", None, external("serve-transport-v1.schema.json", "#/$defs/readiness")),
        ("/metrics", "get", None, None)]
    for path, method, body, schema in endpoints:
        status = "202" if path.endswith("/cancel") else "200"
        success = response(schema) if schema else dict(description="Prometheus metrics",
            content={"text/plain; version=0.0.4": dict(schema=dict(type="string"))})
        operation = dict(operationId=path.strip("/").replace("/", "_"),
            parameters=[dict(name="X-Request-Id", **{"in": "header"}, required=False,
                             schema=dict(type="string", pattern="^[A-Za-z0-9_.:-]{1,128}$"))],
            responses={status: success, "default": response(error, "Error before stream starts; exact code/param come from production validation")})
        if body:
            operation["requestBody"] = dict(required=True, content={"application/json": dict(schema=body)})
        if path == "/v1/chat/completions":
            from tools.serve_chat_storage.build_contract import definitions
            history = definitions()["stored_chat_item_query"]["properties"]["q4t_history_id"]
            success["headers"]["X-Q4T-Chat-History"] = dict(
                description="Present on store=true Chat creation and keyed replay of versioned records. "
                            "Bind the first detail or messages GET using q4t_history_id. "
                            "An SSE header alone does not prove that the result was saved.",
                schema={k: v for k, v in history.items() if k != "description"})
            operation["parameters"].append(dict(name="Idempotency-Key", **{"in": "header"},
                required=False, schema=dict(type="string", minLength=1, maxLength=255,
                    **{"not": {"pattern": r"[^!-+\--~]"}}),
                description="Optional 24-hour stored Chat creation receipt. Requires store=true. "
                            "Send q4t_replay_only=true with the original key, owner and request "
                            "to retrieve the result without running a new generation. "
                            "Streaming results are reconstructed from the stored completion."))
        if path.endswith("/completions"):
            if path == "/v1/completions":
                schema = external("serve-completion-transport-v1.schema.json", "#/$defs/chunk")
                contract = "Indexed text/probability deltas; per-choice finish; optional aggregate usage; DONE then EOF. Error terminal never publishes successful aggregate usage."
            else:
                schema = external("serve-transport-v1.schema.json", "#/$defs/chunk")
                contract = "role/content/tool deltas; exactly one finish; optional usage; DONE then EOF. After HTTP200, error envelope plus DONE when writable, otherwise truncated. No tool dispatch before complete validated terminal."
            success["content"]["text/event-stream"] = event_stream(
                schema, error=error, **{"x-q4t-stream-contract": contract})
        if path == "/v1/models/{model}":
            operation["operationId"] = "v1_models_" + method
            operation["parameters"].append(dict(name="model", **{"in": "path"}, required=True,
                schema=dict(type="string"), description="Exact registered identifier or alias; percent-encoded once"))
            operation["responses"]["404"] = response(error, "Model not registered")
            if method == "delete":
                operation["responses"].pop("200")
                operation["responses"]["403"] = response(error, "Loaded base models are read-only; this registry contains no user-owned fine-tuned models")
        if path in ("/healthz", "/livez", "/readyz"):
            operation["responses"]["503"] = response(schema, "Unhealthy, not ready, or draining")
        if path == "/healthz":
            operation["description"] = (
                "Local backend health. Permanent PLE dependency faults also return 503; "
                "gpu_healthy reports CUDA health independently. "
                "Liveness and memory admission use /livez and /readyz.")
        paths.setdefault(path, {})[method] = operation
    from tools.serve_responses.build_contract import add_openapi
    add_openapi(paths, response, error)
    # Mark only writes whose handlers use the SDK attempt count. Session
    # events and deletes have their own cancellation and receipt contracts.
    for endpoint in ("chat/completions", "chat/completions/{completion_id}", "responses",
                     "conversations", "conversations/{conversation_id}",
                     "conversations/{conversation_id}/items", "batches", "files", "uploads",
                     "uploads/{upload_id}/parts", "evals", "evals/{eval_id}", "evals/{eval_id}/runs"):
        operation = paths["/v1/" + endpoint]["post"]
        rule = ("A positive count can recover a matching committed receipt. "
                "A missing receipt returns 409 stored_write_outcome_unknown.")
        if endpoint == "chat/completions":
            rule += (" Without a key, a valid store=true retry returns 409 "
                     "stored_chat_outcome_unknown. Non-stored Chat can run again.")
        elif endpoint == "responses":
            rule += (" Without a key, retries involving storage, background work, a conversation, "
                     "a prior response, a prompt, tools, multi-agent settings or native audio "
                     "return 409 response_creation_outcome_unknown. A stateless retry can run again.")
        operation["parameters"].append(dict(name="X-Stainless-Retry-Count", **{"in": "header"},
            required=False, schema=dict(type="integer", minimum=0, maximum=4294967295),
            description="Omission or zero is an initial attempt. " + rule))
        operation["responses"].setdefault("409", response(error,
            "Write conflict or unknown outcome. Reconcile the original request before resubmitting."))
    from tools.serve_protocol.voice_contract import add_voice_routes
    add_voice_routes(paths, response, error)
    # Explicit operations only. Live also has WebSocket endpoints on the same
    # paths. The POST aliases for Evals cancellation must stay retryable.
    controls = ("accept", "reject", "refer", "hangup")
    guarded_posts = (
        "chatkit/sessions", "videos/characters", "audio/voices", "audio/voice_consents",
        "audio/voice_consents/{consent_id}", "live/sessions", "live/sessions/{session_id}/fork",
        "realtime/calls", "realtime/translations/calls", "realtime/sessions",
        "realtime/transcription_sessions", "realtime/client_secrets",
        "realtime/translations/client_secrets",
        *("live/sessions/{session_id}/" + action for action in controls),
        *("realtime/calls/{call_id}/" + action for action in controls))
    guarded_deletes = (
        "audio/voices/{voice_id}", "audio/voice_consents/{consent_id}",
        "chatkit/threads/{thread_id}", "realtime/traces/{trace_id}",
        "evals/{eval_id}", "evals/{eval_id}/runs/{run_id}", "responses/{response_id}")
    for method, endpoints in (("post", guarded_posts), ("delete", guarded_deletes)):
        for endpoint in endpoints:
            op = paths["/v1/" + endpoint][method]
            op["parameters"].append(dict(name="X-Stainless-Retry-Count", **{"in": "header"},
                required=False, schema=dict(type="integer", minimum=0, maximum=4294967295),
                description="Omission or zero starts a write. A positive count prevents a new "
                            "write or outbound action. No receipt is issued."))
            op["responses"]["409"] = response(error,
                "Marked retries return stored_write_outcome_unknown with X-Should-Retry false. "
                "Check the original outcome before resubmitting. Other conflicts may also return 409.")
    paths["/v1/responses"]["get"] = dict(
        operationId="v1_responses_websocket",
        description=("Persistent Responses WebSocket. Each response.create uses the native "
                     "Responses executor. response.steer queues user input for a successor. "
                     "A client tool or approval produces response.steer.pending with the "
                     "required results. The successor's response.created commits the input."),
        security=[{"ProjectKey": []}],
        responses={"101": copy.deepcopy(paths["/v1/realtime"]["get"]["responses"]["101"]),
                   "default": response(error, "Native API error")})
    public_error = external("serve-transport-v1.schema.json", "#/$defs/http_error")
    for path, operations in paths.items():
        if path.startswith("/v1/"):
            for method, operation in operations.items():
                for status, reply in operation["responses"].items():
                    if status != "default" and not status.startswith(("4", "5")):
                        continue
                    media = reply.get("content", {}).get("application/json", {})
                    if media.get("schema") == error:
                        media["schema"] = public_error
                        if method not in ("get", "head", "options"):
                            reply["headers"] = dict(reply.get("headers", {}), **{
                                "X-Should-Retry": dict(schema=dict(type="string", enum=["false"]),
                                    description="Automatic retries are suppressed when the upstream may have executed this request.")})
    unauthorized = response(public_error, "Native service authentication failed")
    unauthorized["headers"]["X-Should-Retry"] = (
        paths["/v1/responses"]["post"]["responses"]["default"]["headers"]["X-Should-Retry"])
    unauthorized["headers"].update({
            "WWW-Authenticate": dict(required=True, schema=dict(type="string"),
            description="Bearer authentication challenge for this service.",
            example='Bearer realm="q4t"')})
    inference_routes = (
        "audio/speech", "audio/transcriptions", "audio/translations",
        "chat/completions", "completions", "embeddings", "moderations",
        "responses", "responses/compact",
    )
    for name in inference_routes:
        responses = paths["/v1/" + name]["post"]["responses"]
        for status, description in (("429", "Inference request rate limited"),
                                    ("503", "Inference service temporarily unavailable")):
            entry = dict(responses["default"], description=description)
            entry["headers"] = dict(entry["headers"], **{
                "Retry-After": dict(description="Retry delay in seconds when available.",
                                    schema=dict(type="integer", minimum=1))})
            responses[status] = entry
    return dict(openapi="3.1.0", info=dict(title="Q4T serving contract",
        version="q4t-serve-v1", description="Static supported surface, not full OpenAI API compatibility. See required native semantics and version-bound acceptance matrix."),
        servers=[dict(url="http://127.0.0.1:8080", description="Example only. Set the managed ingress origin "
                      "to the deployed address and scheme. TLS deployments can additionally require a client certificate.")],
        paths=paths, security=[{"ProjectKey": []}], components=ingress_authentication(paths, unauthorized),
        **{"x-q4t": dict(semantic_contract="serve-input-semantics-v1.json",
            query_parameters="route-specific closed fields; unlisted fields return400",
            get_request_body="unsupported;400",
            wrong_method="405 with Allow", post_content_type="application/json; optional charset=utf-8",
            unsupported_media_type=415, builtin_authentication=False,
            native_ingress=dict(optional_external_gateway=True,
                bearer_api_keys=True, tls=True, mtls=True, cors=True,
                backend_identity='native ingress authenticates and replaces internal identity headers'),
            gateway_client_policy=dict(profile="q4t-gateway-clients-v1",
                enabled_by="--client-policy-file", transport="loopback text or explicit media profile",
                external_authentication="TLS gateway independent API keys",
                internal_headers=["X-Q4T-Client-Id", "X-Q4T-Gateway-Token"],
                identity="gateway overwrites internal headers; runner validates configured client and independent shared credential before body admission",
                scoped_resources=["request_id", "cancellation", "session_id", "prefix_cache_scope",
                                  "responses", "conversations", "application_items", "stored_chat", "files", "uploads", "batches"],
                limits=["data/control inflight", "body bytes", "explicit file body bytes", "expanded prompt tokens including vision", "total output tokens",
                        "optional v2 fixed-window requests/tokens per minute"],
                refusals=dict(authentication=401, local_admin_with_identity=403,
                    body_limit=413, concurrency_limit=429, token_limit=400,
                    minute_quota=429),
                governance=dict(profile="q4t-client-governance-v1", policy_versions=[1,2,3,4],
                    enabled_by="v2 rates; v3 revisioned administration; v4 explicit file capacity; zero disables rates",
                    window_seconds=60, window="fixed_monotonic", restart="reset",
                    managed_handoff="v3_plus_sealed_same_boot_restore",
                    rate_limit_headers=dict(dimensions=["requests", "tokens"],
                        fields=["limit", "remaining", "reset"],
                        unsettled_token_reset="omitted"),
                    reservation="full prompt plus available output, retained across windows",
                    settlement="slot-admitted full prompt plus logical output, including failure/cancellation",
                    fair_queue="prepared-slot client round robin, per-client bounded queue share",
                    preflight_charged=False, automatic_retry=False),
                defaults="omitted/null output budget is min(server default, client output limit)",
                local_admin="The native ingress authenticates GET /healthz, /livez and /readyz. "
                    "GET /metrics and /v1/config use the trusted local operations listener. "
                    "Direct loopback inference without a client policy uses the local anonymous identity.",
                no_guarantee=["per-client physical RAM", "GPU-time or preparation fairness", "distributed quotas", "automatic in-flight key revocation"]),
            deployment="controlled local/internal service; public deployment not accepted",
            streaming_response_schema_scope="envelopes; sequencing and tool semantics require client validation")})


def runtime_routes(spec):
    declared = {method.upper()+" "+path for path, operations in spec["paths"].items()
                for method in operations}
    # OpenAPI paths exclude queries. The runtime inventory also tracks the
    # distinct transcription protocol selected by this exact upgrade target.
    if 'transcription' in next(p['schema']['enum'] for p in
            spec['paths']['/v1/realtime']['get']['parameters'] if p['name']=='intent'):
        declared.add('GET /v1/realtime?intent=transcription')
    return declared


def sync_stored_chat(path, check):
    """Keep the application projection between request and OpenAPI publication."""
    from tools.serve_chat_storage.build_contract import definitions
    from tools.serve_responses.build_contract import application_document

    document = json.loads(path.read_bytes())
    stored = definitions()
    changed = sorted(key for key, value in stored.items() if document["$defs"].get(key) != value)
    if not changed:
        return
    if check:
        raise ValueError("stale stored Chat definitions: " + ", ".join(changed))

    # Never replace unrelated application edits or silently change SDK graphs.
    # The canonical publisher must produce exactly the intended projection.
    graph = ROOT / "docs/evidence/serve-input-tokens-cpu-20261110/application-types.json"
    generated = application_document(graph)
    document["$defs"].update(stored)
    if document != generated:
        raise ValueError("review application schema and pinned type graph before updating Chat")
    publish(path, generated, False)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--check-semantics", action="store_true",
                      help="Check only the source-bound input rules")
    args = ap.parse_args()
    if args.check_semantics:
        publish(ROOT / "docs/serve-input-semantics-v1.json", semantics(), True)
        return
    schema = chat_schema()
    inventory = json.loads((ROOT / "tools/serve_audit/inventory.json").read_text())
    assert set(schema["properties"]) == set(inventory["fields"]), "uncatalogued field"
    publish(ROOT / "docs/serve-chat-request-v1.schema.json", schema, args.check)
    publish(ROOT / "docs/serve-completion-request-v1.schema.json", completion_schema(), args.check)
    publish(ROOT / "docs/serve-completion-transport-v1.schema.json", completion_transport(), args.check)
    publish(ROOT / "docs/serve-vision-request-v1.schema.json", vision_schema(), args.check)
    publish(ROOT / "docs/serve-message-profile-v3.schema.json", message_schema(), args.check)
    publish(ROOT / "docs/serve-input-semantics-v1.json", semantics(), args.check)
    sync_stored_chat(ROOT / "docs/serve-application-v1.schema.json", args.check)
    spec = openapi()
    declared = runtime_routes(spec)
    assert declared == set(inventory["routes"]), declared ^ set(inventory["routes"])
    publish(ROOT / "docs/serve-openapi-v1.json", spec, args.check)
    from tools.serve_responses.build_contract import standalone_openapi
    publish(ROOT / "docs/serve-openapi-bundle-v1.json", standalone_openapi(spec), args.check)


if __name__ == "__main__":
    main()
