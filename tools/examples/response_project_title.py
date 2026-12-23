"""Check a project title after read_tool_followup or recover_tool_followup.

The caller owns the approved read and the trusted ProjectRecords.read snapshot.
This example never opens a path supplied by the model or reissues a tool.
"""
from collections.abc import Mapping
import re

from tools.examples.chat_client import ProtocolError, load_json, same_json_value
from tools.serve_responses.stream_client import (
    ResponseStreamProtocolError, _supplied_fields, response_structured_text,
)


class ProjectTitleMismatch(ValueError):
    """The evidence does not support publishing this project title."""


def _require(ok):
    if not ok:
        raise ProjectTitleMismatch("Project title or read evidence does not match")


def _parse(text):
    _require(isinstance(text, str) and len(text) <= 256 * 1024)
    try:
        return load_json(text, exact_numbers=True)
    except ProtocolError as exc:
        raise ProjectTitleMismatch("Invalid project record JSON") from exc


def _field(item, key):
    return item.get(key) if isinstance(item, Mapping) else getattr(item, key, None)


def verified_project_title(reply, *, submitted, review, record, retrieval_include=None, bindings=None):
    """Return the verified title and citation, or None if there is no answer.

    Use retrieval_include=[] for an ID lookup. The original submission must
    contain exactly one explicit project approval. Inputs must already have
    been verified by the tool follow-up reader. With a registered prompt
    retain tool_followup_bindings from that same operation.
    """
    _require(isinstance(review, Mapping) and review.get("approve") is True
             and set(review) in ({"approve", "proposal"}, {"approve", "proposal", "reason"}))
    try:
        proposal = dict(_supplied_fields(review["proposal"], _field(reply, "id"), "MCP proposal"))
    except ResponseStreamProtocolError as exc:
        raise ProjectTitleMismatch("Invalid project proposal") from exc
    _require(set(proposal) == {"id", "type", "server_label", "name", "arguments"}
             and proposal.get("type") == "mcp_approval_request"
             and isinstance(proposal.get("id"), str) and proposal["id"]
             and proposal.get("server_label") == "project"
             and proposal.get("name") == "read_project_record")
    path = "docs/MODEL.md"
    args = dict(path=path, start_line=1, line_count=3)
    _require(same_json_value(_parse(proposal.get("arguments")), args))
    decisions = [row for row in submitted["input"] if row.get("type") == "mcp_approval_response"]
    _require(len(decisions) == 1 and decisions[0].get("approve") is True
             and decisions[0].get("approval_request_id") == proposal["id"]
             and decisions[0].get("request_id", proposal["id"]) == proposal["id"]
             and ("reason" in decisions[0]) == ("reason" in review)
             and same_json_value(decisions[0].get("reason"), review.get("reason")))

    local = {}
    if bindings is not None:
        _require(isinstance(bindings, Mapping)
                 and set(bindings) <= {'tool_history', 'mcp_approval_requests', 'prompt_version'}
                 and isinstance(bindings.get('tool_history'), Mapping)
                 and same_json_value(bindings.get('mcp_approval_requests'), [proposal]))
        local = dict(tool_history=bindings['tool_history'], prompt_version=bindings.get('prompt_version'))
    if submitted.get('prompt') is not None:
        _require(local.get('prompt_version') is not None)
    text = response_structured_text(reply, request=submitted, retrieval_include=retrieval_include,
                                    mcp_approval_requests=[proposal], **local)
    if text is None:
        return None

    calls = [row for row in _field(reply, "output") if _field(row, "type") == "mcp_call"
             and _field(row, "approval_request_id") == proposal["id"]]
    _require(len(calls) == 1 and _field(calls[0], "status") == "completed"
             and _field(calls[0], "error") is None
             and all(_field(calls[0], key) == proposal[key] for key in ("name", "server_label"))
             and same_json_value(_parse(_field(calls[0], "arguments")), args))
    result = _parse(_field(calls[0], "output"))
    _require(isinstance(result, dict) and result.get("isError") is False
             and isinstance(record, dict) and record.get("ok") is True
             and same_json_value(result.get("structuredContent"), record))
    content = result.get("content")
    link = dict(type="resource_link", uri="project://" + path, name=path, mimeType="text/plain")
    _require(isinstance(content, list) and len(content) == 2 and content[1] == link
             and isinstance(content[0], dict) and content[0].get("type") == "text"
             and same_json_value(_parse(content[0].get("text")), record))

    source = record.get("source")
    citation = f"[{path}:L1-L3]"
    _require(isinstance(source, dict) and source.get("path") == path
             and same_json_value(source.get("start_line"), 1) and source.get("end_line") == 3
             and source.get("citation") == citation and source.get("truncated") is False
             and isinstance(source.get("sha256"), str) and re.fullmatch("[0-9a-f]{64}", source["sha256"])
             and isinstance(source.get("text"), str))
    heading = source["text"].split("\n", 1)[0]
    _require(heading.startswith("1: # ") and heading[5:].strip())
    expected = dict(title=heading[5:], citation=citation)
    _require(same_json_value(_parse(text), expected))
    return expected
