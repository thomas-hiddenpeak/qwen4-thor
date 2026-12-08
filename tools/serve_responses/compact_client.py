"""Typed compaction windows and Responses SSE for the OpenAI Python SDK."""
from typing import Annotated, Literal, Union, get_args

from openai import BaseModel
from openai.types import responses
from openai.types.responses import ResponseInputMessageItem, ResponseOutputItem, ResponseUsage
from openai.types.responses.response_output_item import McpCall
from pydantic import Field, create_model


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
