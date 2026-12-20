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


class RetainedImage(responses.ResponseInputImage):
    # Older SDKs lack the original-detail option already used by the server.
    detail: Literal["low", "high", "auto", "original"]


_InputPart = Annotated[
    responses.ResponseInputText | RetainedImage | responses.ResponseInputFile,
    Field(discriminator="type"),
]


class RetainedMessage(ResponseInputMessageItem):
    """An input message retained as an identified resource in a compact window."""

    type: Literal["message"]
    role: Literal["user", "system", "developer", "assistant"]
    content: list[_InputPart]
    status: Literal["in_progress", "completed", "incomplete"] = ...


if hasattr(responses, "ResponseCompactionItem"):
    CompactionItem = responses.ResponseCompactionItem
else:
    class CompactionItem(BaseModel):
        id: str
        type: Literal["compaction"]
        encrypted_content: str
        created_by: str | None = None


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
    if hasattr(response_output_item, "ProgramOutput") or not sibling.is_file():
        return responses.Response, responses.ResponseItem
    if __package__:
        from .program_client import ProgramResponse, ProgramResponseItem
        return ProgramResponse, ProgramResponseItem
    spec = spec_from_file_location("_q4t_program_client", sibling)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ProgramResponse, module.ProgramResponseItem


_program, _history = _program_reader()
_retained_items = {get_args(model.model_fields["type"].annotation)[0]: model for model in _items}
if _program is not responses.Response:
    _program_union = get_args(_program.model_fields["output"].annotation)[0]
    for _model in get_args(get_args(_program_union)[0]):
        _retained_items[get_args(_model.model_fields["type"].annotation)[0]] = _model
_retained_items["mcp_call"] = StoredMcpCall
_RetainedOutput = Annotated[Union[tuple(_retained_items.values())], Field(discriminator="type")]


# Standalone compaction returns an input window. A retained media result
# keeps its entire call span. Do not add these input types to SSE events.
_window = _retained_items.copy()
_functions = {"function_call", "custom_tool_call"}
_results = {"function_call_output", "custom_tool_call_output"}
_custom = {"custom_tool_call", "custom_tool_call_output"}
_search = {"tool_search_call", "tool_search_output"}
_client_calls = {"apply_patch_call", "shell_call"}
_invocations = _functions | _client_calls | {"program"}
_bound_types = _invocations | {kind + "_output" for kind in _invocations}
for _model in get_args(get_args(_history)[0]):
    _tag = get_args(_model.model_fields["type"].annotation)[0]
    if _tag in _functions | _results:
        # A replayable custom input has no status. Match ResolveItems' default
        # for validation but keep it unset on the wire (to_dict).
        _extra_fields = {"output": (str | list[_InputPart], ...)} if _tag in _results else {}
        _default = "completed" if _tag in _custom else ...
        _window[_tag] = create_model(
            _model.__name__, __base__=_model, id=(str, ...), call_id=(str, ...),
            status=(Literal["in_progress", "completed", "incomplete"], _default), **_extra_fields)
    elif _tag in ("program", "program_output", "tool_search_call", "tool_search_output"):
        _window[_tag] = _model

if "status" not in _window["shell_call_output"].model_fields:
    _window["shell_call_output"] = create_model(
        "ResponseFunctionShellToolCallOutput", __base__=_window["shell_call_output"],
        status=(Literal["in_progress", "completed", "incomplete"], ...))

if "additional_tools" not in _window:
    class AdditionalTools(BaseModel):
        type: Literal["additional_tools"]
        id: str
        role: Literal["developer"]
        tools: _program.model_fields["tools"].annotation

    _window["additional_tools"] = AdditionalTools
else:
    # A compact window is re-submitted as input. The SDK output model
    # allows more roles than the input contract for tool announcements.
    _window["additional_tools"] = create_model(
        "AdditionalTools", __base__=_window["additional_tools"], role=(Literal["developer"], ...))

if "mcp_approval_response" not in _window:
    class ApprovalDecision(BaseModel):
        id: str
        type: Literal["mcp_approval_response"]
        approval_request_id: str
        approve: bool
        reason: str | None = None

    _window["mcp_approval_response"] = ApprovalDecision

_WindowItem = Annotated[Union[tuple(_window.values())], Field(discriminator="type")]


def _check_discovery(items):
    # Mirror ResolveResponsesToolHistory. Completed server searches consume
    # terminal results in order. Progress consumes neither kind of search.
    seen, pending, completed = set(), set(), set()
    server_count = 0
    for item in items:
        if item.type not in _search:
            continue
        if item.execution == "server":
            if item.call_id is not None:
                raise ValueError("Server search cannot carry a call ID")
            if item.type == "tool_search_call":
                if item.status == "completed":
                    server_count += 1
            elif not server_count:
                raise ValueError("Unexpected server search output")
            elif item.status != "in_progress":
                server_count -= 1
        elif item.type == "tool_search_call":
            if not item.call_id or len(item.call_id.encode()) > 256 or item.call_id in seen:
                raise ValueError("Invalid client search call ID")
            seen.add(item.call_id)
            if item.status == "completed":
                pending.add(item.call_id)
                completed.add(item.call_id)
        elif item.call_id not in pending:
            raise ValueError("Unexpected client search output")
        elif item.status != "in_progress":
            pending.remove(item.call_id)
    if server_count or pending:
        raise ValueError("Missing compact search output")
    return completed


def _program_parent(item, active):
    caller = getattr(item, "caller", None)
    if caller is None:
        return None
    fields = caller.to_dict() if isinstance(caller, BaseModel) else caller
    if not isinstance(fields, dict):
        raise ValueError("Invalid compact tool caller")
    if fields == {"type": "direct"}:
        return None
    parent = fields.get("caller_id")
    if (not isinstance(parent, str) or fields != {"type": "program", "caller_id": parent}
            or parent not in active):
        raise ValueError("Invalid compact program parent")
    if item.type in _invocations and item.status != "completed":
        raise ValueError("Unfinished compact program child")
    return parent


def _check_selector(item, call):
    for field in ("name", "namespace"):
        selected = getattr(item, field, None)
        if selected is not None and selected != (getattr(call, field, None) or ""):
            raise ValueError("Mismatched compact tool result selector")


class CompactWindow(getattr(responses, "CompactedResponse", BaseModel)):
    """Preserve identified input items and generated output in their original order."""

    id: str
    object: Literal["response.compaction"]
    created_at: int
    output: list[RetainedMessage | _WindowItem]
    usage: ResponseUsage

    @field_validator("output")
    @classmethod
    def _call_spans(cls, items):
        # Unresolved calls are valid. Each returned result must follow its
        # matching call exactly once, including in interleaved parallel spans.
        calls = {}
        identities, active = set(), set()
        seen = _check_discovery(items)
        # A saved Item history has explicit lifecycles. The native standalone
        # window projects both custom shapes together. Only the server can
        # authenticate its final marker when the client submits it again.
        custom_status = {"status" in item.model_fields_set
                         for item in items if item.type in _custom}
        if False in custom_status:
            seal = items[-1]
            if (True in custom_status or seal.type != "compaction" or
                    not seal.encrypted_content.startswith(f"q4tc1:{seal.id}:q4t1:")):
                raise ValueError("Invalid compact custom tool projection")
        for item in items:
            kind = item.type
            identifier = getattr(item, "id", None)
            if not identifier or identifier in identities:
                raise ValueError("Missing or repeated compact item ID")
            identities.add(identifier)
            if kind not in _bound_types:
                continue
            parent = None if kind in ("program", "program_output") else _program_parent(item, active)
            if (kind in _client_calls or kind == "shell_call_output") and item.status == "in_progress":
                raise ValueError("Unfinished compact client tool")
            if kind in _invocations:
                if not item.call_id or len(item.call_id.encode()) > 256 or item.call_id in seen:
                    raise ValueError("Missing or repeated compact tool call ID")
                seen.add(item.call_id)
                if kind == "program":
                    active.add(item.call_id)
                calls[item.call_id] = item, parent
            else:
                call, owner = calls.pop(item.call_id, (None, None))
                if call is None or kind != call.type + "_output" or owner != parent:
                    raise ValueError("Mismatched or repeated compact tool result")
                if kind == "program_output":
                    active.remove(item.call_id)
                if kind in _results and parent is None:
                    _check_selector(item, call)
        return items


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
