"""Typed compaction windows and compatible Responses stream events for the OpenAI Python SDK."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Annotated, Literal, Union, get_args

from openai import BaseModel
from openai.types import responses
from openai.types.responses import ResponseInputMessageItem, ResponseOutputItem, ResponseUsage
from openai.types.responses import response_output_item
from openai.types.responses.response_output_item import McpCall
from pydantic import Field, create_model, field_validator


# Saved windows can predate the reader SDK. Preserve both wire forms of the
# error, including the literal string in a window signed for an older client.
if hasattr(responses, "McpToolCallError"):
    StructuredError = responses.McpToolCallError
else:
    class StatusError(BaseModel):
        type: Literal["mcp_protocol_error", "http_error"]
        code: int
        message: str

    class ExecutionError(BaseModel):
        type: Literal["mcp_tool_execution_error"]
        content: object

    StructuredError = StatusError | ExecutionError


class StoredMcpCall(McpCall):
    error: str | StructuredError | None = None


class RetainedMessage(ResponseInputMessageItem):
    """An input message retained as an identified resource in a compact window."""

    status: Literal["in_progress", "completed", "incomplete"] = ...


if hasattr(responses, "ResponseCompactionItem"):
    CompactionItem = responses.ResponseCompactionItem
else:
    class CompactionItem(BaseModel):
        id: str
        type: Literal["compaction"]
        encrypted_content: str
        created_by: str | None = None


if hasattr(responses, "CompactedResponse"):
    class CompactWindow(responses.CompactedResponse):
        """The compact resource can contain both retained inputs and outputs."""

        output: list[RetainedMessage | StoredMcpCall | ResponseOutputItem]
else:
    class ApprovalDecision(BaseModel):
        id: str
        type: Literal["mcp_approval_response"]
        approval_request_id: str
        approve: bool
        reason: str | None = None

    class CompactWindow(BaseModel):
        id: str
        object: Literal["response.compaction"]
        created_at: int
        output: list[RetainedMessage | StoredMcpCall | CompactionItem |
                     ApprovalDecision | ResponseOutputItem]
        usage: ResponseUsage


if hasattr(responses, "ResponseCompactionCompactingEvent"):
    CompactStreamEvent = responses.ResponseStreamEvent
else:
    class CompactionProgress(BaseModel):
        type: Literal["response.compaction.compacting"]
        item_id: str
        output_index: int
        sequence_number: int

    # Older generated unions omit progress. The earliest SDK also omits the
    # compaction item in both item events and the terminal Response.output.
    variants = list(get_args(get_args(responses.ResponseStreamEvent)[0]))
    if not hasattr(responses, "ResponseCompactionItem"):
        items = get_args(get_args(ResponseOutputItem)[0])
        CompactOutputItem = Annotated[Union[items + (CompactionItem,)], Field(discriminator="type")]

        class ResponseWithCompaction(responses.Response):
            output: list[CompactOutputItem]

        for index, event in enumerate(variants):
            fields = {}
            if "response" in event.model_fields:
                fields["response"] = (ResponseWithCompaction, ...)
            if "item" in event.model_fields:
                fields["item"] = (CompactOutputItem, ...)
            if fields:
                variants[index] = create_model(event.__name__, __base__=event, **fields)

    CompactStreamEvent = Annotated[Union[tuple(variants) + (CompactionProgress,)],
                                   Field(discriminator="type")]


# Older SDKs also omit all five public shell stream events. These are data
# models for observing commands, results and their indices.
_members = get_args(get_args(CompactStreamEvent)[0])
_known = {tag for model in _members for tag in get_args(model.model_fields["type"].annotation)}
_shell_tags = {"response.shell_call_command.added", "response.shell_call_command.delta",
              "response.shell_call_command.done", "response.shell_call_output_content.delta",
              "response.shell_call_output_content.done"}
if _shell_tags <= _known:
    _extra = ()
else:
    class _ShellEvent(BaseModel):
        command_index: int
        output_index: int
        sequence_number: int

    class ShellCommandAdded(_ShellEvent):
        type: Literal["response.shell_call_command.added"]
        command: str

    class ShellCommandDelta(_ShellEvent):
        type: Literal["response.shell_call_command.delta"]
        delta: str
        obfuscation: str | None = None

    class ShellCommandDone(_ShellEvent):
        type: Literal["response.shell_call_command.done"]
        command: str

    class _OutputDelta(BaseModel):
        stdout: str | None = None
        stderr: str | None = None

    class ShellOutputDelta(_ShellEvent):
        type: Literal["response.shell_call_output_content.delta"]
        item_id: str
        delta: _OutputDelta

    class _Timeout(BaseModel):
        type: Literal["timeout"]

    class _Exit(BaseModel):
        type: Literal["exit"]
        exit_code: int

    class _CommandOutput(BaseModel):
        stdout: str
        stderr: str
        outcome: Annotated[_Timeout | _Exit, Field(discriminator="type")]
        created_by: str | None = None

    class ShellOutputDone(_ShellEvent):
        type: Literal["response.shell_call_output_content.done"]
        item_id: str
        output: list[_CommandOutput]

    _extra = tuple(model for model in (ShellCommandAdded, ShellCommandDelta, ShellCommandDone,
                                       ShellOutputDelta, ShellOutputDone)
                   if get_args(model.model_fields["type"].annotation)[0] not in _known)

# Stored Responses retain their original cache spelling and MCP error shape.
# Extend the SDK's existing item variants at both streaming locations.
_item_event = next(model for model in _members
                   if "response.output_item.added" in get_args(model.model_fields["type"].annotation))
_items = get_args(_item_event.model_fields["item"].annotation)
def _program_reader():
    # A compaction-only installation can distribute this module by itself.
    # In a combined installation reuse the co-located, typed program reader.
    sibling = Path(__file__).with_name("program_client.py")
    if not sibling.is_file():
        return responses.Response
    if __package__:
        from .program_client import ProgramResponse
        return ProgramResponse
    spec = spec_from_file_location("_q4t_program_client", sibling)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ProgramResponse


_program = responses.Response if hasattr(response_output_item, "ProgramOutput") else _program_reader()
_retained_items = {get_args(model.model_fields["type"].annotation)[0]: model for model in _items}
if _program is not responses.Response:
    _program_union = get_args(_program.model_fields["output"].annotation)[0]
    for _model in get_args(get_args(_program_union)[0]):
        _retained_items[get_args(_model.model_fields["type"].annotation)[0]] = _model
_retained_items["mcp_call"] = StoredMcpCall
_RetainedOutput = Annotated[Union[tuple(_retained_items.values())], Field(discriminator="type")]


_arguments_done = responses.ResponseFunctionCallArgumentsDoneEvent
if "name" in _arguments_done.model_fields and _arguments_done.model_fields["name"].is_required():
    class ResponseFunctionCallArgumentsDoneEvent(_arguments_done):
        """Newer records carry the name on the function call item."""

        name: str | None = None

        @field_validator("name")
        @classmethod
        def _transmitted_name(cls, value):
            if value is None:
                raise ValueError("A transmitted function name must be a string")
            return value
else:
    ResponseFunctionCallArgumentsDoneEvent = _arguments_done


# Only a standalone legacy reader needs its own namespace model. A co-located
# program reader already supplies typed namespace children and caller modes.
_standalone_namespace = _program is responses.Response and not hasattr(responses, "NamespaceTool")
if _standalone_namespace:
    class _NamespaceFunction(responses.FunctionTool):
        parameters: object | None = None

    class RetainedNamespaceTool(BaseModel):
        type: Literal["namespace"]
        name: str
        description: str
        tools: list[Annotated[_NamespaceFunction | responses.CustomTool, Field(discriminator="type")]]


_retained_responses = {}
_compatible_members = []
for _event in _members:
    if _event is _arguments_done:
        _compatible_members.append(ResponseFunctionCallArgumentsDoneEvent)
        continue
    _fields = {}
    if "item" in _event.model_fields:
        _fields["item"] = (_RetainedOutput, ...)
    if "response" in _event.model_fields:
        _response = _event.model_fields["response"].annotation
        if _response not in _retained_responses:
            _field = _response.model_fields["prompt_cache_retention"]
            _overrides = dict(output=(list[_RetainedOutput], ...),
                              prompt_cache_retention=(_field.annotation | Literal["in_memory", "in-memory"],
                                                      ... if _field.is_required() else _field.default))
            if _program is not responses.Response:
                _overrides["tools"] = (_program.model_fields["tools"].annotation, ...)
                _overrides["tool_choice"] = (_program.model_fields["tool_choice"].annotation, ...)
            if _standalone_namespace:
                _tool = get_args(_program.model_fields["tools"].annotation)[0]
                _retained_tool = Annotated[RetainedNamespaceTool | _tool, Field(discriminator="type")]
                _overrides["tools"] = (list[_retained_tool], ...)
            _retained_responses[_response] = create_model(_response.__name__, __base__=_response, **_overrides)
        _fields["response"] = (_retained_responses[_response], ...)
    _compatible_members.append(create_model(_event.__name__, __base__=_event, **_fields)
                               if _fields else _event)
CompatibleStreamEvent = Annotated[Union[tuple(_compatible_members) + _extra], Field(discriminator="type")]
