"""Strict Responses JSON and SSE types for tool calls and discovery.

Pass ProgramResponse or Stream[ProgramStreamEvent] to the OpenAI client's
raw response parse(to=...) method. For history, parameterize the SDK's input
or conversation cursor page with ProgramResponseItem or ProgramConversationItem.
These aliases use native SDK types where the supported version supplies them.
"""

from typing import Annotated, Literal, Union, get_args

from openai import BaseModel
from openai.types.conversations import ConversationItem
from openai.types.responses import Response, ResponseItem, ResponseOutputItem, ResponseStreamEvent, Tool
from openai.types.responses import response_output_item, ResponseFunctionShellToolCall, ResponseFunctionShellToolCallOutput
from pydantic import Field, create_model


if hasattr(response_output_item, "ProgramOutput"):
    ProgramResponse = Response
    ProgramStreamEvent = ResponseStreamEvent
    ProgramResponseItem = ResponseItem
    ProgramConversationItem = ConversationItem
else:
    class Program(BaseModel):
        type: Literal["program"]
        id: str
        call_id: str
        code: str
        fingerprint: str

    class ProgramOutput(BaseModel):
        type: Literal["program_output"]
        id: str
        call_id: str
        result: str
        status: Literal["completed", "incomplete"]

    class ProgrammaticTool(BaseModel):
        type: Literal["programmatic_tool_calling"]

    class DirectCaller(BaseModel):
        type: Literal["direct"]

    class ProgramCaller(BaseModel):
        type: Literal["program"]
        caller_id: str

    def extend_union(original, replacements, additions=()):
        # Generated SDK unions are Annotated[Union[...], discriminator].
        # Select the concrete model by its wire tag so an invalid caller
        # cannot fall through to a legacy model with an unchecked extra field.
        members = get_args(get_args(original)[0])
        variants = tuple(replacements.get(model, model) for model in members)
        return Annotated[Union[variants + additions], Field(discriminator="type")]

    from openai.types import responses
    from openai.types.responses import (
        ApplyPatchTool, CustomTool, FunctionShellTool, FunctionTool,
        ResponseApplyPatchToolCall, ResponseApplyPatchToolCallOutput,
        ResponseCustomToolCall, ResponseFunctionToolCall,
    )
    from openai.types.responses.response import ToolChoice
    from openai.types.responses.tool import CodeInterpreter, Mcp

    if hasattr(responses, "NamespaceTool"):
        from openai.types.responses.namespace_tool import NamespaceTool, ToolFunction
    else:
        class NamespaceTool(BaseModel):
            type: Literal["namespace"]
            name: str
            description: str

        class ToolFunction(FunctionTool):
            # The namespace function variant accepts the SDK's opaque schema.
            parameters: object | None = None

    caller = Annotated[DirectCaller | ProgramCaller, Field(discriminator="type")]
    async_flag = (bool | None, Field(default=None, alias="async"))
    deferred = (bool | None, None)
    calls = {
        model: create_model(model.__name__, __base__=model, caller=(caller | None, None),
                            namespace=(str | None, None), async_=async_flag)
        for model in (ResponseFunctionToolCall, ResponseCustomToolCall)
    }
    for model in (ResponseFunctionShellToolCall, ResponseFunctionShellToolCallOutput,
                  ResponseApplyPatchToolCall, ResponseApplyPatchToolCallOutput):
        calls[model] = create_model(model.__name__, __base__=model, caller=(caller | None, None))

    def with_callers(model, **fields):
        return create_model(model.__name__, __base__=model,
                            allowed_callers=(list[Literal["direct", "programmatic"]] | None, None),
                            **fields)

    definitions = {model: with_callers(model)
                   for model in (FunctionShellTool, ApplyPatchTool, CodeInterpreter)}
    definitions[Mcp] = with_callers(Mcp, defer_loading=deferred)
    execution_flags = dict(async_=async_flag, defer_loading=deferred)
    definitions[CustomTool] = with_callers(CustomTool, **execution_flags)
    output_schema = (dict[str, object] | None, None)
    definitions[FunctionTool] = with_callers(FunctionTool, output_schema=output_schema, **execution_flags)
    namespace_function = with_callers(ToolFunction, output_schema=output_schema, **execution_flags)
    namespace_child = Annotated[namespace_function | definitions[CustomTool], Field(discriminator="type")]
    namespace = create_model("NamespaceTool", __base__=NamespaceTool, tools=(list[namespace_child], ...))
    additions = (ProgrammaticTool,)
    if hasattr(responses, "NamespaceTool"):
        definitions[NamespaceTool] = namespace
    else:
        additions += (namespace,)
    if not hasattr(responses, "ToolSearchTool"):
        class ToolSearchTool(BaseModel):
            type: Literal["tool_search"]
            description: str | None = None
            execution: Literal["server", "client"] | None = None
            parameters: object | None = None

        additions += (ToolSearchTool,)
    ProgramTool = extend_union(Tool, definitions, additions)

    items = (Program, ProgramOutput)
    if hasattr(responses, "ResponseToolSearchOutputItem"):
        model = responses.ResponseToolSearchOutputItem
        calls[model] = create_model(model.__name__, __base__=model, tools=(list[ProgramTool], ...))
    else:
        class SearchItem(BaseModel):
            id: str
            execution: Literal["server", "client"]
            status: Literal["in_progress", "completed", "incomplete"]
            call_id: str | None = None
            created_by: str | None = None

        class ResponseToolSearchCall(SearchItem):
            type: Literal["tool_search_call"]
            arguments: object

        class ResponseToolSearchOutputItem(SearchItem):
            type: Literal["tool_search_output"]
            tools: list[ProgramTool]

        items += (ResponseToolSearchCall, ResponseToolSearchOutputItem)
    OutputItem = extend_union(ResponseOutputItem, calls, items)

    # Stored Response inputs require identified custom calls/results. Conversation
    # history uses the SDK's unfinalized custom call/result shapes as well.
    history = calls.copy()
    history[responses.ResponseFunctionToolCallItem] = create_model(
        "ResponseFunctionToolCallItem", __base__=responses.ResponseFunctionToolCallItem,
        caller=(caller | None, None), namespace=(str | None, None), async_=async_flag)
    history[responses.ResponseFunctionToolCallOutputItem] = create_model(
        "ResponseFunctionToolCallOutputItem", __base__=responses.ResponseFunctionToolCallOutputItem,
        caller=(caller | None, None), namespace=(str | None, None))
    custom_output = responses.ResponseCustomToolCallOutput
    history[custom_output] = create_model(custom_output.__name__, __base__=custom_output, caller=(caller | None, None))
    stored = ()
    if hasattr(responses, "ResponseCustomToolCallItem"):
        model = responses.ResponseCustomToolCallItem
        history[model] = create_model(model.__name__, __base__=model, async_=async_flag,
                                      caller=(caller | None, None), namespace=(str | None, None))
        model = responses.ResponseCustomToolCallOutputItem
        history[model] = create_model(model.__name__, __base__=model, caller=(caller | None, None))
    else:
        fields = dict(id=(str, ...), status=(Literal["in_progress", "completed", "incomplete"], ...),
                      created_by=(str | None, None))
        stored = (create_model("ResponseCustomToolCallItem", __base__=calls[ResponseCustomToolCall], **fields),
                  create_model("ResponseCustomToolCallOutputItem", __base__=history[custom_output], **fields))

    def history_items(original, additions):
        # ResponseItem has two distinct message shapes with the same wire tag.
        # Preserve its SDK union metadata and both message validators.
        union, metadata = get_args(original)
        variants = tuple(history.get(model, model) for model in get_args(union))
        return Annotated[Union[variants + additions], metadata]

    ProgramResponseItem = history_items(ResponseItem, items + stored)
    ProgramConversationItem = history_items(ConversationItem, items)

    _cache = Response.model_fields["prompt_cache_retention"]

    class ProgramResponse(Response):
        prompt_cache_retention: _cache.annotation | Literal["in_memory", "in-memory"] = _cache.default
        output: list[OutputItem]
        tools: list[ProgramTool]
        tool_choice: ToolChoice | ProgrammaticTool

    # Resource lifecycle events embed the whole Response. The two output
    # item events embed just one item. Delta and other events keep SDK types.
    events = {}
    for event in get_args(get_args(ResponseStreamEvent)[0]):
        fields = {}
        if "response" in event.model_fields:
            fields["response"] = (ProgramResponse, ...)
        if "item" in event.model_fields:
            fields["item"] = (OutputItem, ...)
        if fields:
            events[event] = create_model(event.__name__, __base__=event, **fields)
    ProgramStreamEvent = extend_union(ResponseStreamEvent, events)
