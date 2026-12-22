"""Differential structural/lexical and production native input verification."""
import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from jsonschema import Draft202012Validator, ValidationError, validators
from referencing import Registry, Resource
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.examples.chat_client import (ProtocolError, _stored_image, canonical_media_size,
                                        chat_file_size, video_frame_seconds)
from tools.serve_protocol import build_contract, cases
from tools.serve_protocol.audio_validation import audio_items
from tools.serve_protocol.generation_schema import generation_schema, tool_result_schema
from tools.serve_protocol.response_tools import conversation_tools, history_item_ids, response_tools
from tools.serve_protocol.prompt_validation import prompt_search_history, prompt_variables

ROOT = build_contract.ROOT


def strict_json(raw, *, argument_text=False, native_numbers=False, embedded=False):
    """Decode exactly. SDK pages can keep ordinary numbers when lossless."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def number(text):
        if len(text) > 16384:
            raise ValueError("over-budget exact JSON number")
        if argument_text:
            # Native history retains the spelling even beyond Decimal's range.
            return text
        value = Decimal(text)
        if not value.is_finite():
            raise ValueError("invalid or over-budget exact JSON number")
        if native_numbers:
            # Retain Decimal for values that would round across a schema
            # boundary, including a fractional citation index or underflow.
            if not any(c in text for c in '.eE'):
                return int(text)
            rounded = float(value)
            if math.isfinite(rounded) and Decimal(str(rounded)) == value:
                return rounded
        return value
    def invalid(_):
        raise ValueError("nonfinite JSON constant")
    value = json.loads(raw, object_pairs_hook=pairs, parse_float=number, parse_int=number, parse_constant=invalid)
    count = string_bytes = 0
    def utf8(item, depth=0):
        nonlocal count, string_bytes
        if argument_text or embedded:
            count += 1  # As in io::ParseJson, keys count towards the limit.
            if count > 65536 or (depth >= 64 and isinstance(item, (dict, list))):
                raise ValueError("over-budget argument structure")
        if isinstance(item, str):
            encoded = item.encode("utf-8")
            if embedded:
                string_bytes += len(encoded)
                if string_bytes > 16 << 20:
                    raise ValueError("over-budget embedded JSON strings")
        elif isinstance(item, list):
            for child in item:
                utf8(child, depth + 1)
        elif isinstance(item, dict):
            for key, child in item.items():
                utf8(key, depth + 1)
                utf8(child, depth + 1)
    utf8(value)
    return value


def integer(checker, value):
    if isinstance(value, bool): return False
    if isinstance(value, Decimal): return value.is_finite() and value == value.to_integral_value()
    return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value) and value.is_integer())


def utf8_bytes(validator, limit, instance, schema):
    if not isinstance(instance, str):
        return
    try:
        size = len(instance.encode("utf-8"))
    except UnicodeEncodeError:
        yield ValidationError("Invalid UTF-8 string")
        return
    if size > limit:
        yield ValidationError("UTF-8 byte limit exceeded")


def distinct_token_ids(validator, maximum, biases, schema):
    """Mirror from_chars<int32_t> without converting unbounded digit strings."""
    if not isinstance(biases, dict):
        return
    bound = str(maximum)
    seen = set()
    for key in biases:
        # propertyNames also checks the wire spelling.
        if not isinstance(key, str) or not key.isascii() or not key.isdecimal():
            continue
        token = key.lstrip("0") or "0"
        if (len(token), token) > (len(bound), bound):
            yield ValidationError("token ID outside integer range", path=[key])
            return
        if token in seen:
            yield ValidationError("duplicate token ID", path=[key])
            return
        seen.add(token)


def completion_candidates(validator, limit, request, schema):
    """Count a flat token prompt once, including the empty array."""
    if not isinstance(request, dict):
        return
    n = request.get("n")
    best = request.get("best_of")
    if n is None:
        n = 1
    if best is None:
        best = n
    if not all(validator.is_type(x, "integer") and 1 <= x <= limit for x in (n, best)):
        return  # Invalid scalar, handled by the property's own schema.
    prompt = request.get("prompt")
    batch = isinstance(prompt, list) and prompt and isinstance(prompt[0], (str, list))
    count = len(prompt) if batch else 1
    if best < n:
        yield ValidationError("best_of must be at least n", path=["best_of"])
    elif request.get("stream") is True and best > n:
        yield ValidationError("best_of selection cannot be streamed", path=["best_of"])
    elif best > limit // count:
        yield ValidationError("completion candidate limit exceeded", path=["best_of"])


def _tool_name(item, legacy):
    if not isinstance(item, dict):
        return None
    kind = "function" if legacy else item.get("type")
    if kind not in ("function", "custom"):
        return None
    spec = item if legacy else item.get(kind)
    if not isinstance(spec, dict) or not isinstance(spec.get("name"), str):
        return None
    return spec["name"], kind


def tool_selection(validator, enabled, request, schema):
    """Match declarations and references in the current turn only."""
    if not enabled or not isinstance(request, dict):
        return
    legacy = any(request.get(key) is not None for key in ("functions", "function_call"))
    field, control = ("functions", "function_call") if legacy else ("tools", "tool_choice")
    tools = request.get(field)
    if tools is None:
        tools = []
    if not isinstance(tools, list) or len(tools) > 128:
        return
    declared = {}
    for i, tool in enumerate(tools):
        pair = _tool_name(tool, legacy)
        if pair is None:
            return  # Malformed definitions are rejected by the wire schema.
        name, kind = pair
        if name in declared:
            path = [field, i, "name"] if legacy else [field, i, kind, "name"]
            yield ValidationError("duplicate tool name", path=path)
            return
        declared[name] = kind
    choice = request.get(control)
    if not isinstance(choice, dict):
        return
    if not legacy and choice.get("type") == "allowed_tools":
        allowed = choice.get("allowed_tools")
        refs = allowed.get("tools") if isinstance(allowed, dict) else None
        if not isinstance(refs, list) or len(refs) > 128:
            return
        entries = (([control, "allowed_tools", "tools", i], ref) for i, ref in enumerate(refs))
    else:
        entries = [([control], choice)]
    seen = set()
    for prefix, ref in entries:
        pair = _tool_name(ref, legacy)
        if pair is None:
            return
        name, kind = pair
        path = prefix + (["name"] if legacy else [kind, "name"])
        if name in seen:
            yield ValidationError("duplicate tool reference", path=path)
            return
        if declared.get(name) != kind:
            yield ValidationError("tool is not declared with this type", path=path)
            return
        seen.add(name)


def object_text(validator, enabled, instance, schema):
    """Native unlabelled calls need a mapping, unlike recorded API errors."""
    if not enabled or not isinstance(instance, str):
        return
    try:
        if (len(instance.encode("utf-8")) <= 16777216 and
                isinstance(strict_json(instance, argument_text=True), dict)):
            return
    except (ValueError, RecursionError):
        pass
    yield ValidationError("expected JSON object text within native argument limits")


def _stored_error_fits(value, depth=3):
    # The conversation envelope contributes items, the index and error.
    if depth > 64:
        return False
    if isinstance(value, list):
        return all(_stored_error_fits(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(len(k.encode()) <= 4096 and _stored_error_fits(v, depth + 1)
                   for k, v in value.items())
    return True


def sealed_mcp_errors(validator, rule, items, schema):
    """ResolveItems accepts serialized failures only before a later seal."""
    if not isinstance(items, list) or len(items) > schema["maxItems"]:
        return
    later_seal = False
    for i in range(len(items) - 1, -1, -1):
        item = items[i]
        if not isinstance(item, dict):
            continue
        if item.get("type") == "compaction":
            opaque = item.get("encrypted_content")
            if isinstance(opaque, str) and opaque:
                later_seal = True
            continue
        if item.get("type") != "mcp_call":
            continue
        error = item.get("error")
        path = [i, "error"]
        if isinstance(error, str):
            if not later_seal or item.get("status") != "failed":
                yield ValidationError("serialized MCP failure requires a later compaction", path=path)
                continue
            try:
                error = strict_json(error, embedded=True)
            except (ValueError, InvalidOperation, RecursionError):
                error = None
            # contentSchema is an annotation. Explicitly apply the same
            # discriminated union used for the object form, excluding null.
            if not isinstance(error, dict) or any(validator.descend(error, rule["error"])):
                yield ValidationError("invalid serialized MCP error", path=path)
                continue
        if rule["stored"] and not _stored_error_fits(error):
            yield ValidationError("MCP error exceeds conversation storage limits", path=path)


def video_timeline(validator, enabled, part, schema):
    """VideoFrameTimes compares adjacent seconds as native doubles."""
    if not enabled or not isinstance(part, dict) or "video_timestamps" not in part:
        return
    frames, times = part.get("video_frames"), part["video_timestamps"]
    if not isinstance(frames, list) or not isinstance(times, list):
        return  # The shape validator reports missing or malformed arrays.
    if len(times) != len(frames):
        yield ValidationError("expected one timestamp per frame", path=["video_timestamps"])
        return
    if not 2 <= len(frames) <= 32:
        return
    previous = -1
    for index, value in enumerate(times):
        if type(value) not in (int, float, Decimal):
            return  # Invalid item, outside the numeric schema.
        try:
            current = video_frame_seconds(value)
        except ProtocolError as error:
            yield ValidationError(str(error), path=["video_timestamps", index])
            return
        if current <= previous:
            yield ValidationError("video timestamps must strictly increase",
                                  path=["video_timestamps", index])
            return
        previous = current


def history_citations(validator, field, request, schema):
    """Match ValidateResponsesHistoryMetadata on submitted parts only."""
    items = request.get(field) if isinstance(request, dict) else None
    if not isinstance(items, list) or len(items) > (20 if field == "items" else 4096):
        return  # The request shape checks list bounds.
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        if item.get("type") == "multi_agent_call_output":
            key = "output"
        elif item.get("role") == "assistant":
            key = "content"
        else:
            continue
        parts = item.get(key)
        if not isinstance(parts, list):
            continue
        for j, part in enumerate(parts):
            if not isinstance(part, dict) or part.get("type") != "output_text":
                continue
            text, refs = part.get("text"), part.get("annotations")
            if not isinstance(text, str) or not isinstance(refs, list):
                continue
            for k, ref in enumerate(refs):
                if not isinstance(ref, dict):
                    continue
                kind = ref.get("type")
                if kind in ("file_path", "file_citation"):
                    offsets = ("index",)
                elif kind in ("url_citation", "container_file_citation"):
                    offsets = ("start_index", "end_index")
                else:
                    continue
                for name in offsets:
                    value = ref.get(name)
                    path = [field, i, key, j, "annotations", k, name]
                    if not validator.is_type(value, "integer") or not 0 <= value <= len(text):
                        yield ValidationError("citation offset outside text part", path=path)
                        return
                    if name == "end_index" and value <= ref["start_index"]:
                        yield ValidationError("citation requires a nonempty range", path=path)
                        return


def response_media(validator, kind, part, schema):
    """Check submitted sources locally, without resolving IDs or opening URLs."""
    if not isinstance(part, dict) or part.get("type") != kind:
        return
    field = "image_url" if kind == "input_image" else "file_url"
    url = part.get(field)
    if isinstance(url, str):
        try:
            if field == "file_url" and not url.startswith(("http://", "https://")):
                raise ProtocolError("expected HTTP(S) file URL")
            visual_source_url(url, [field])
        except (ProtocolError, ValidationError):
            yield ValidationError("invalid media source", path=[field])
        return
    data = part.get("file_data")
    if kind != "input_file" or not isinstance(data, str):
        return
    start = 0
    if data.startswith("data:"):
        end = data.find(",", 5, 321)
        header = end != -1 and re.fullmatch(
            r"([a-z0-9+.-]+/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64",
            data[5:end], re.ASCII | re.IGNORECASE)
        if not header or len(header[1]) > 255:
            yield ValidationError("invalid file data URI", path=["file_data"])
            return
        start = end + 1
    # A zero-byte file can be represented by an empty Base64 payload.
    if start < len(data):
        try:
            canonical_media_size(data, start)
        except ProtocolError:
            yield ValidationError("invalid file base64", path=["file_data"])


def inline_image_bytes(url):
    """Known bytes in a typed Chat image. Visual validation checks the encoding."""
    if not isinstance(url, str) or url.startswith(("https://", "http://")):
        return 0
    # The URL may be a bare Base64 string. Do not copy, decode or rescan
    # the payload while counting it, including on a stored page.
    start = url.find(",", 5, 32) + 1 if url.startswith("data:") else 0
    padding = int(url.endswith("=")) + int(url.endswith("=="))
    return max(0, (len(url) - start) // 4 * 3 - padding)


def file_sources(validator, options, messages, schema):
    """Check the source before rendering. Only the server can resolve file IDs."""
    if not isinstance(messages, list):
        return
    count, remaining = 0, options["max_bytes"]
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        field = "content"
        if options["source"] == "stored":
            field = "original_content_parts" if "original_content_parts" in message else "content_parts"
        parts = message.get(field)
        if not isinstance(parts, list):
            continue
        for slot, part in enumerate(parts):
            if not isinstance(part, dict) or part.get("type") not in ("file", "image_url"):
                continue
            path = [index, field, slot]
            count += 1
            if count > options["limit"]:
                yield ValidationError("file source capacity exceeded", path=path)
                return
            # FileExpansion uses one source budget for typed images and PDFs.
            # A video expands into public images only after source admission.
            if part["type"] == "image_url":
                path.append("image_url")
                image = part.get("image_url")
                if isinstance(image, dict):
                    path.append("url")
                    image = image.get("url")
                remaining -= inline_image_bytes(image)
            else:
                if message.get("role") != "user":
                    yield ValidationError("file input requires a user message", path=path)
                    return
                try:
                    remaining -= chat_file_size(part.get("file"))
                except ProtocolError as error:
                    yield ValidationError(str(error), path=path + ["file"])
                    return
                path.extend(["file", "file_data"])
            if remaining < 0:
                yield ValidationError("file input shared budget exceeded", path=path)
                return


def visual_items(validator, options, messages, schema):
    """Count source images and videos before stored videos expand to frames."""
    if not isinstance(messages, list):
        return
    total = 0
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        field = "content"
        if options["source"] == "stored":
            field = "original_content_parts" if "original_content_parts" in message else "content_parts"
        parts = message.get(field)
        if not isinstance(parts, list):
            continue
        for slot, part in enumerate(parts):
            if not isinstance(part, dict) or not ("image_url" in part or "video_frames" in part):
                continue
            if message.get("role") != "user":
                yield ValidationError("visual input requires a user message", path=[index, field, slot])
                return
            total += 1
            if total > options["limit"]:
                yield ValidationError("visual item limit exceeded", path=[index, field, slot])
                return
            # Stored rows already check each URL while projecting their source.
            if options["source"] != "input":
                continue
            path = [index, field, slot]
            try:
                if "image_url" in part:
                    visual_source_url(part["image_url"], path + ["image_url"])
                frames = part.get("video_frames")
                if isinstance(frames, list) and 2 <= len(frames) <= 32:
                    for position, frame in enumerate(frames):
                        visual_source_url(frame, path + ["video_frames", position], frame=True)
            except ValidationError as error:
                yield error
                return


def visual_source_url(image, path, *, frame=False):
    """Use the same lexical checks as full Chat restoration, without fetching."""
    try:
        return _stored_image(image, frame=frame)
    except ProtocolError as error:
        reason = str(error)
        if "content" in path:
            reason = reason.replace("stored ", "")
        raise ValidationError(reason, path=path) from None


def visible_parts(source, field):
    """PublicStoredMessage expands frames in place and lifts refusal text."""
    for slot, part in enumerate(source):
        if not isinstance(part, dict) or part.get("type") == "refusal":
            continue  # Structural errors are reported by the part schemas.
        frames = part.get("video_frames")
        if isinstance(frames, list):
            for index, frame in enumerate(frames):
                path = [field, slot, "video_frames", index]
                url = visual_source_url(frame, path, frame=True)
                item = dict(type="image_url", image_url=url)
                if index + 1 == len(frames) and "prompt_cache_breakpoint" in part:
                    item["prompt_cache_breakpoint"] = part["prompt_cache_breakpoint"]
                yield item
        elif "image_url" in part:
            url = visual_source_url(part["image_url"], [field, slot, "image_url"])
            yield dict(part, type="image_url", image_url=url)
        elif "text" in part:
            yield dict(part, type="text")
        else:
            yield part


def _call_slots(calls):
    """Index one identified batch. Unlabelled native calls have no slots."""
    if not any("id" in call for call in calls):
        return None, None
    slots = {}
    for slot, call in enumerate(calls):
        key = call.get("id")
        if not isinstance(key, str) or key in slots:
            return None, slot
        slots[key] = slot
    return slots, None


def approval_alias(validator, enabled, row, schema):
    """The public request_id is an alias of the original approval target."""
    if (enabled and isinstance(row, dict) and row.get("type") == "mcp_approval_response"
            and row.get("request_id") != row.get("approval_request_id")):
        yield ValidationError("MCP approval request IDs disagree", path=["request_id"])


class StoredPageError(ValidationError):
    """Page-level errors translated to ValueError by the Python reader."""


def stored_cursor_error(page, rows, kind, *, empty=None):
    reason = f"stored {kind} page cursors disagree with its entries"
    for key, index in (("first_id", 0), ("last_id", -1)):
        if page.get(key) != (rows[index]["id"] if rows else empty):
            return StoredPageError(reason, path=[key])
    if not rows and page.get("has_more"):
        return StoredPageError(reason, path=["has_more"])
    return None


def stored_page(validator, item, page, schema):
    """Check native Page() invariants that need neither the query nor another page."""
    if item not in ("stored_chat_message", "stored_chat", "response_item") or not isinstance(page, dict):
        return
    rows = page.get("data")
    if (not isinstance(rows, list) or len(rows) > 100 or
            any(not isinstance(r, dict) or not isinstance(r.get("id"), str) for r in rows)):
        return  # Let the structural schema report malformed or oversized pages.
    messages = item == "stored_chat_message"
    if item == "response_item":
        cursor = stored_cursor_error(page, rows, "item", empty="")
    else:
        cursor = stored_cursor_error(page, rows, "message" if messages else "completion")
    if cursor is not None:
        yield cursor
        return
    seen = set()
    for index, row in enumerate(rows):
        if row["id"] in seen:
            reason = {"stored_chat_message": "wrong stored Chat completion or message position",
                      "stored_chat": "duplicate stored Chat completion ID",
                      "response_item": "duplicate stored item ID"}[item]
            yield StoredPageError(reason, path=["data", index, "id"])
            return
        seen.add(row["id"])


class StoredToolFieldError(ValidationError):
    """The SDK page reader has historically reported these as ValueError."""


def stored_tool_field_error(row):
    """Check what a single public row can prove, regardless of page order."""
    role = row.get("role")
    if role != "assistant":
        for key in ("tool_calls", "function_call"):
            if key in row:
                return StoredToolFieldError("stored calls require an assistant message", path=[key])
    if role != "tool" and "tool_call_id" in row:
        return StoredToolFieldError("stored result ID requires a tool message", path=["tool_call_id"])
    if role == "tool" and row.get("content") is None and row.get("content_parts") is None:
        return StoredToolFieldError("missing stored tool result", path=["content"])
    if role == "function":
        # NormalizeLegacyTools accepts only a named scalar result, including null.
        name = row.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            return StoredToolFieldError("invalid stored function result", path=["name"])
        if row.get("content_parts") is not None:
            return StoredToolFieldError("invalid stored function result", path=["content_parts"])
        for key in row:
            if key not in ("id", "role", "name", "content", "content_parts"):
                return StoredToolFieldError("invalid stored function result", path=[key])
    calls = row.get("tool_calls")
    if (isinstance(calls, list) and 0 < len(calls) <= 128 and
            all(isinstance(call, dict) for call in calls)):
        _, bad = _call_slots(calls)
        if bad is not None:
            return StoredToolFieldError("invalid stored Chat history: expected a unique ID within the batch",
                                        path=["tool_calls", bad, "id"])
    return None


def stored_projection(validator, enabled, row, schema):
    """Check both public views before exposing any part of a stored turn."""
    if not enabled or not isinstance(row, dict):
        return
    error = stored_tool_field_error(row)
    if error is not None:
        yield error
        return
    role = row.get("role")
    name = row.get("name")
    if isinstance(name, str) and (len(name) > 4096 or len(name.encode("utf-8")) > 4096):
        yield ValidationError("stored message name exceeds 4096 bytes", path=["name"])
    if role != "assistant":
        if "refusal" in row:
            yield ValidationError("refusal requires an assistant message", path=["refusal"])
        if row.get("audio") is not None:
            yield ValidationError("audio reference requires an assistant message", path=["audio"])
    parts = row.get("content_parts")
    field = "original_content_parts" if "original_content_parts" in row else "content_parts"
    source = row.get(field)
    if not isinstance(source, list):
        # A media-only turn has parts even when its text is null. Assistant
        # payloads and legacy function results allow null. Tool results have
        # already been checked above.
        if role in ("user", "system", "developer") and row.get("content") is None:
            yield ValidationError("missing stored message content", path=["content"])
        return  # Scalar content has no array projection.
    if not source:
        yield ValidationError("empty stored content parts", path=[field])
        return
    text = row.get("content")
    offset = 0
    has_text = False
    for part in source:
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            has_text = True
            if not isinstance(text, str) or not text.startswith(part["text"], offset):
                yield ValidationError("stored text differs from its parts", path=["content"])
                return
            offset += len(part["text"])
    if (has_text and offset != len(text)) or (not has_text and text is not None):
        yield ValidationError("stored text differs from its parts", path=["content"])
        return
    # Without a separate original, a public part must already be in wire
    # form. For example, raw PNG bytes must have gained a data URI prefix.
    count = 0
    try:
        for item in visible_parts(source, field):
            if not isinstance(parts, list) or count >= len(parts) or parts[count] != item:
                yield ValidationError("stored part differs from its source",
                                      path=["content_parts", count])
                return
            count += 1
    except ValidationError as error:
        yield error
        return
    if (count and count != len(parts)) or (not count and parts is not None):
        yield ValidationError("stored part count differs from source", path=["content_parts"])


def assistant_history(validator, source, message, schema):
    """Match ResolveMessageReasoning and ValidateAnnotations on a single turn."""
    if source not in ("input", "stored") or not isinstance(message, dict):
        return
    annotations = message.get("annotations")
    if message.get("role") != "assistant":
        for key in ("reasoning", "reasoning_content", "annotations"):
            if key in message and (key != "annotations" or annotations is not None):
                yield ValidationError("field requires assistant role", path=[key])
        return
    if isinstance(annotations, list) and annotations:
        content = message.get("content")
        if source == "stored":
            # The visible text in a stored row excludes refusal parts.
            if "original_content_parts" in message:
                content = message["original_content_parts"]
            elif message.get("content_parts") is not None:
                content = message["content_parts"]
        if isinstance(content, str):
            length = len(content)
        elif isinstance(content, list):
            length = 0
            for part in content:
                if not isinstance(part, dict):
                    continue  # The part schema reports malformed content.
                key = "refusal" if part.get("type") == "refusal" else "text"
                if isinstance(part.get(key), str):
                    length += len(part[key])
        else:
            yield ValidationError("citation offsets require original content", path=["annotations"])
            return
        for index, item in enumerate(annotations):
            span = item.get("url_citation") if isinstance(item, dict) else None
            if not isinstance(span, dict):
                continue
            path = ["annotations", index, "url_citation"]
            start, end = span.get("start_index"), span.get("end_index")
            for field, offset in (("start_index", start), ("end_index", end)):
                if not validator.is_type(offset, "integer") or not 0 <= offset <= length:
                    yield ValidationError("citation offset outside original text", path=[*path, field])
                    return
            if start > end:
                yield ValidationError("citation end precedes start", path=[*path, "end_index"])
                return
    primary, alias = message.get("reasoning"), message.get("reasoning_content")
    if isinstance(primary, str) and isinstance(alias, str) and primary != alias:
        yield ValidationError("conflicting reasoning history aliases", path=["reasoning"])


def tool_results(validator, enabled, messages, schema):
    """Check synchronous Chat history. Per-message schemas check field types."""
    if not enabled or not isinstance(messages, list):
        return
    yield from tool_history_errors(messages)


def tool_history_errors(messages, *, earlier=False, later=0):
    """Check a chronological slice. Only its outer batches can cross a cut."""
    # None allows native unlabelled results. An empty map closes an identified
    # batch to any more results until the next non-tool message.
    pending = None
    legacy_name = None
    leading_ids = set()
    leading_tools = earlier
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            return
        role = message.get("role")
        if leading_tools and role == "tool":
            # The declaring batch is on an earlier page. Its visible results
            # must still be either all unlabelled or uniquely identified.
            key = message.get("tool_call_id")
            if leading_ids and ((None in leading_ids) != (key is None) or
                                key is not None and key in leading_ids):
                yield ValidationError("mixed or repeated result IDs at page start",
                                      path=[index, "tool_call_id"])
                return
            leading_ids.add(key)
            continue
        leading_tools = False
        if earlier and index == 0 and role == "function":
            pending = {}
            continue
        if legacy_name is not None:
            if role != "function":
                yield ValidationError("function result must follow its call", path=[index, "role"])
                return
            if message.get("name") != legacy_name:
                yield ValidationError("function result does not match call", path=[index, "name"])
                return
            legacy_name = None
            pending = {}
            continue
        if role == "tool":
            key = message.get("tool_call_id")
            if pending is None and "tool_call_id" not in message:
                continue
            if pending is None or not isinstance(key, str) or key not in pending:
                yield ValidationError("expected an outstanding call from the preceding batch",
                                      path=[index, "tool_call_id"])
                return
            del pending[key]
            continue
        if pending:
            # A visible interruption cannot be repaired by a later page.
            later = 0
            break
        pending = None
        if role == "function":
            yield ValidationError("orphan function result", path=[index, "role"])
            return
        if role != "assistant":
            continue
        legacy = message.get("function_call")
        if isinstance(legacy, dict):
            legacy_name = legacy.get("name")
            continue
        calls = message.get("tool_calls")
        if not isinstance(calls, list) or not calls:
            continue
        if len(calls) > 128 or not all(isinstance(call, dict) for call in calls):
            return  # Invalid shape, never allocate an oversized batch.
        batch = index
        pending, bad = _call_slots(calls)
        if bad is not None:
            yield ValidationError("expected a unique ID within the batch",
                                  path=[batch, "tool_calls", bad, "id"])
            return
    if pending and len(pending) > later:
        yield ValidationError("missing tool result",
                              path=[batch, "tool_calls", next(iter(pending.values())), "id"])
    if legacy_name is not None and not later:
        yield ValidationError("function result missing", path=[len(messages) - 1, "function_call"])


Validator = validators.extend(Draft202012Validator,
    validators={"x-q4t-max-utf8-bytes": utf8_bytes,
                "x-q4t-distinct-token-ids": distinct_token_ids,
                "x-q4t-completion-candidates": completion_candidates,
                "x-q4t-tool-selection": tool_selection,
                "x-q4t-generation-schema": generation_schema,
                "x-q4t-tool-result-schema": tool_result_schema,
                "x-q4t-response-tools": response_tools,
                "x-q4t-conversation-tools": conversation_tools,
                "x-q4t-sealed-mcp-errors": sealed_mcp_errors,
                "x-q4t-json-object-text": object_text,
                "x-q4t-video-timeline": video_timeline,
                "x-q4t-visual-items": visual_items,
                "x-q4t-response-media": response_media,
                "x-q4t-history-citations": history_citations,
                "x-q4t-history-item-ids": history_item_ids,
                "x-q4t-file-sources": file_sources,
                "x-q4t-audio-items": audio_items,
                "x-q4t-stored-page": stored_page,
                "x-q4t-approval-alias": approval_alias,
                "x-q4t-stored-projection": stored_projection,
                "x-q4t-assistant-history": assistant_history,
                "x-q4t-prompt-variables": prompt_variables,
                "x-q4t-prompt-search-history": prompt_search_history,
                "x-q4t-tool-results": tool_results},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", integer))
# Referenced resources contain their own $schema. Register the companion
# profile for this process so evolve() does not silently fall back to the
# unextended class and lose Decimal exactness or byte annotations at $ref.
# Published documents remain ordinary 2020-12 schemas; their x-q4t rules are
# mandatory companion semantics, not standard JSON Schema assertions.
validators.validates("q4t-request-contract")(Validator)


def load_validators():
    registry = Registry()
    for path in (ROOT / "docs").glob("*.schema.json"):
        value = json.loads(path.read_text())
        Draft202012Validator.check_schema(value)
        registry = registry.with_resource(path.name, Resource.from_contents(value))
        if "$id" in value:
            registry = registry.with_resource(value["$id"], Resource.from_contents(value))
    spec = build_contract.openapi()
    request = lambda route: spec["paths"][route]["post"]["requestBody"]["content"]["application/json"]["schema"]
    return {key: Validator(request(route), registry=registry) for key, route in
        (("chat", "/v1/chat/completions"), ("completion", "/v1/completions"),
         ("responses", "/v1/responses"), ("input_tokens", "/v1/responses/input_tokens"),
         ("response_compact", "/v1/responses/compact"),
         ("conversation_create", "/v1/conversations"),
         ("conversation_items_create", "/v1/conversations/{conversation_id}/items"),
         ("cancel", "/v1/requests/cancel"),
         ("preflight", "/v1/chat/preflight"))}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--probe", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--only-failed", type=Path)
    ap.add_argument("--case-list", type=Path,
                    help="Exact frozen case IDs for affected-behavior checks")
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    rows = cases.cases()
    prior = None
    if args.case_list:
        assert not args.only_failed, "choose one case selection mode"
        wanted = args.case_list.read_text().splitlines()
        assert wanted and len(wanted) == len(set(wanted)), "empty/duplicate case IDs"
        by_id = {row["id"]: row for row in rows}
        assert len(by_id) == len(rows) and set(wanted) <= set(by_id), "unknown case IDs"
        rows = [by_id[name] for name in wanted]
    if args.only_failed:
        prior = json.loads(args.only_failed.read_text())
        wanted = {r["id"] for r in prior["failures"]}
        assert wanted and prior["probe_sha256"] == hashlib.sha256(args.probe.read_bytes()).hexdigest()
        rows = [r for r in rows if r["id"] in wanted]
        assert len(rows) == len(wanted)
    schemas = load_validators()
    data = "".join(json.dumps(r["fixture"], ensure_ascii=False)+"\n" for r in rows)
    (args.output / "cases.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n")
    (args.output / "probe-input.jsonl").write_text(data)
    run = subprocess.run([str(args.probe.resolve())], input=data, capture_output=True,
                         text=True, timeout=60)
    (args.output / "native.jsonl").write_text(run.stdout)
    (args.output / "native-stderr.log").write_text(run.stderr)
    assert run.returncode == 0 and not run.stderr, "native probe failed"
    native = [json.loads(line) for line in run.stdout.splitlines()]
    assert len(native) == len(rows), "missing native results"
    records, failures = [], []
    for row, actual in zip(rows, native):
        shape, error = True, None
        try:
            value = strict_json(row["fixture"]["raw"])
            schemas[row["fixture"].get("kind", "chat")].validate(value)
        except (ValueError, ValidationError) as problem:
            shape, error = False, str(problem).splitlines()[0]
        expected = row["expected"]
        okay = actual["accepted"] == expected and (not expected or shape) and (
            row["shape_expected"] is None or shape == row["shape_expected"])
        record = dict(id=row["id"], field=row["field"], expected=expected,
            shape_accepted=shape, shape_error=error, native=actual, passed=okay)
        records.append(record)
        if not okay: failures.append(record)
    fields = {row["field"] for row in rows if row["field"] and
              row["fixture"].get("kind", "chat") != "completion"}
    if not prior and not args.case_list:
        assert fields == set(build_contract.chat_schema()["properties"])
    result = dict(passed=not failures, cases=len(rows), fields=len(fields),
        accepted=sum(row["expected"] for row in rows), rejected=sum(not row["expected"] for row in rows),
        failures=failures, probe_sha256=hashlib.sha256(args.probe.read_bytes()).hexdigest(),
        scope="CPU request shapes/lexemes/native semantic initialization; no tokens/GPU/model/grammar compilation")
    if prior:
        result["prior_result"] = dict(path=str(args.only_failed.resolve()),
            sha256=hashlib.sha256(args.only_failed.read_bytes()).hexdigest(),
            unchanged_native_passes_reused=prior["cases"]-len(prior["failures"]))
    if args.case_list:
        result["selection"] = dict(path=str(args.case_list.resolve()),
            sha256=hashlib.sha256(args.case_list.read_bytes()).hexdigest(),
            complete_request_contract=False)
    (args.output / "comparisons.json").write_text(json.dumps(records, ensure_ascii=False, indent=2)+"\n")
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k != "failures"}))
    for failure in failures: print(json.dumps(failure, ensure_ascii=False))
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
