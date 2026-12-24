"""Small standard-library client for Q4T's parsed Chat API.

Development candidate; see docs/AGENT_TOOL_CLIENT_2026-11-02.md. No requests,
tool execution, retries, or model imports happen when this module is imported.
"""
from copy import copy, deepcopy
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import base64
import codecs
import hashlib
import io
import json
import math
import secrets
import ipaddress
import re
import socket
import unicodedata
from datetime import date, timedelta
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

try:  # Both package import and the standalone examples entrypoints.
    from . import deadline_http
except ImportError:
    import deadline_http


MAX_RESPONSE_BYTES = 32 * 1024 * 1024
MAX_EVENT_BYTES = 8 * 1024 * 1024
MAX_TOOL_CALLS = 128
_MAX_REQUEST_VALUES = 65536
_MAX_GENERATED_CITATIONS = 4096
# One minimal Chat envelope costs 10 JSON values, including object keys.
# Each complete url_citation adds 13. dump_json checks the whole request.
_MAX_HISTORY_CITATIONS = (_MAX_REQUEST_VALUES - 10) // 13
MAX_REQUEST_TIMEOUT_MS = 10_800_000
DEFAULT_REQUEST_TIMEOUT_MS = 120_000
NETWORK_GRACE_SECONDS = 10
# The public catalog adds at most 32 escaped 256-byte identifiers to discovery.
MAX_CAPABILITY_BYTES = 65536 + 32 * (2 * 256 + 3) + 32


class ProtocolError(ValueError):
    """The response cannot be committed as a complete assistant turn."""


class RemoteError(RuntimeError):
    def __init__(self, status, body, *, headers=None):
        self.status, self.body = status, body
        self.headers = headers
        value = body
        if isinstance(value, (str, bytes)):
            try:
                value = load_json(value)
            except ProtocolError:
                value = {}
        if isinstance(value, dict) and "error" in value:
            value = value["error"]
        value = value if isinstance(value, dict) else {}
        self.code = value.get("code")
        self.type = value.get("type")
        self.param = value.get("param")
        self.message = value.get("message")
        # HTTP 200 can carry an SSE error. Neither it nor 5xx proves that
        # generation or an application tool is safe to execute again.
        self.automatic_retry_safe = False
        super().__init__(f"Remote response failed ({status}): {body}")


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def _text(value, label, nonempty=False):
    require(isinstance(value, str) and (not nonempty or value), label)
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise ProtocolError(label + ": invalid Unicode") from error
    return value


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def _float(value):
    result = float(value)
    require(math.isfinite(result), "non-finite JSON number")
    return result


def _constant(value):
    raise ProtocolError("non-JSON number: " + value)


def _exact_number(token):
    require(len(token) <= 16384, "JSON number spelling limit")
    exact = Decimal(token)
    require(exact.is_finite(), "non-JSON number")
    if not any(c in token for c in ".eE") and len(token) <= 4096:
        return int(token)
    rounded = float(exact)
    if math.isfinite(rounded) and Decimal(str(rounded)) == exact:
        return rounded
    return exact


def dump_json(value, *, max_bytes=16 * 1024 * 1024):
    """Bounded JSON encoder retaining Decimal and arbitrary integer data."""
    require(type(max_bytes) is int and max_bytes > 0, "invalid JSON byte limit")
    nodes = 0
    def encode(item, depth=0):
        nonlocal nodes
        nodes += 1
        require(depth <= 64 and nodes <= _MAX_REQUEST_VALUES, "JSON complexity limit")
        if item is None: return "null"
        if type(item) is bool: return "true" if item else "false"
        if isinstance(item, str):
            return json.dumps(_text(item, "invalid JSON text"), ensure_ascii=False)
        if isinstance(item, Decimal) or type(item) is int:
            if type(item) is int:
                require(item.bit_length() <= 54430, "JSON number spelling limit")
                encoded = str(Decimal(item))
            else:
                require(item.is_finite(), "non-JSON number")
                encoded = str(item)
            require(len(encoded) <= 16384, "JSON number spelling limit")
            return encoded
        if type(item) is float:
            require(math.isfinite(item), "non-JSON number")
            return json.dumps(item, allow_nan=False)
        if isinstance(item, list):
            return "[" + ",".join(encode(v, depth + 1) for v in item) + "]"
        require(isinstance(item, dict), "value must be JSON")
        require(all(isinstance(k, str) for k in item), "JSON keys must be text")
        return "{" + ",".join(encode(k, depth + 1) + ":" + encode(v, depth + 1)
                              for k, v in item.items()) + "}"
    try:
        encoded = encode(value)
        limit = "16 MiB" if max_bytes == 16 * 1024 * 1024 else f"{max_bytes} bytes"
        require(len(encoded.encode("utf-8")) <= max_bytes, f"JSON exceeds {limit}")
        return encoded
    except (ValueError, RecursionError, OverflowError) as error:
        raise ProtocolError("invalid JSON: " + str(error)) from error


def load_json(value, *, exact_numbers=False):
    try:
        if isinstance(value, (bytes, bytearray)):
            value = value.decode("utf-8")
        return json.loads(value, object_pairs_hook=_object,
                          parse_float=_exact_number if exact_numbers else _float,
                          parse_int=_exact_number if exact_numbers else int,
                          parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError, InvalidOperation,
            OverflowError) as error:
        raise ProtocolError("invalid JSON: " + str(error)) from error


def same_json_value(left, right):
    if isinstance(left, dict):
        return (isinstance(right, dict) and left.keys() == right.keys() and
                all(same_json_value(value, right[key]) for key, value in left.items()))
    if isinstance(left, list):
        return (isinstance(right, list) and len(left) == len(right) and
                all(same_json_value(a, b) for a, b in zip(left, right)))
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    # Compare decimals to the JSON spelling of a float, not its binary expansion.
    if isinstance(left, float):
        left = Decimal(str(left))
    if isinstance(right, float):
        right = Decimal(str(right))
    return left == right


def _tool_id(value):
    _text(value, "missing tool call id", True)
    require(len(value.encode("utf-8")) <= 256, "tool call id exceeds 256 bytes")
    return value


def _tool_name(value, kind):
    """Match ValidInputName for modern functions and the narrower legacy and custom names."""
    _text(value, "missing tool name", True)
    if kind == "function":
        require(len(value.encode("utf-8")) <= 256 and
                not re.search(r"[\x00-\x1f\x7f<>]", value), "invalid function name")
    else:
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value), "invalid " + kind + " name")
    return value


def _argument_text(value):
    _text(value, "tool arguments must be a JSON string")
    # Identified history keeps rejected arguments as opaque text.
    if len(value) > 4 * 1024 * 1024:
        require(len(value.encode("utf-8")) <= 16 * 1024 * 1024, "tool argument byte limit")
    return value


def _arguments(value):
    args = load_json(_argument_text(value), exact_numbers=True)
    require(isinstance(args, dict), "tool arguments must contain an object")
    return _check_embedded_object(args, "tool argument")


def _check_embedded_object(value, kind):
    # kSchemaJsonLimits counts object keys as well as values. Check decoded
    # escapes too, since json.loads accepts isolated UTF-16 surrogates.
    remaining = 65536
    def visit(item, depth):
        nonlocal remaining
        remaining -= 1 + (len(item) if isinstance(item, dict) else 0)
        require(remaining >= 0, f"{kind} value limit")
        if isinstance(item, str):
            _text(item, f"invalid {kind} string")
        if isinstance(item, (list, dict)):
            require(depth < 64, f"{kind} depth limit")
            if isinstance(item, dict):
                for key in item:
                    _text(key, f"invalid {kind} key")
                item = item.values()
            for child in item:
                visit(child, depth + 1)
    visit(value, 0)
    return value


_PROMPT_COUNTS = ("cached_tokens", "audio_tokens", "text_tokens", "image_tokens", "cache_write_tokens")
_OUTPUT_COUNTS = ("reasoning_tokens", "audio_tokens", "text_tokens")
_PREDICTION_COUNTS = ("accepted_prediction_tokens", "rejected_prediction_tokens")
_USAGE_COUNTS = ("prompt_tokens", "completion_tokens", "total_tokens")


def _usage(value, choice_count=1):
    require(isinstance(value, dict), "missing usage")
    for key in _USAGE_COUNTS:
        require(type(value.get(key)) is int and 0 <= value[key] < (1 << 53),
                "invalid usage field: " + key)
    require(value["total_tokens"] ==
            value["prompt_tokens"] + value["completion_tokens"],
            "inconsistent usage total")
    details = value.get("completion_tokens_details")
    if "completion_tokens_details" in value:
        require(isinstance(details, dict), "invalid completion token details")
        for key in _OUTPUT_COUNTS:
            if key in details:
                require(type(details[key]) is int and
                        0 <= details[key] <= value["completion_tokens"],
                        "invalid completion token detail: " + key)
        if any(key in details for key in _PREDICTION_COUNTS):
            require(all(type(details.get(key)) is int and details[key] >= 0
                        for key in _PREDICTION_COUNTS) and
                    sum(details[key] for key in _PREDICTION_COUNTS) <= value["completion_tokens"],
                    "invalid prediction token count")
    if "q4t_thinking_budget" in value:
        budget = value["q4t_thinking_budget"]
        require(isinstance(budget, dict) and details is not None and
                "reasoning_tokens" in details,
                "invalid thinking budget accounting")
        for key in ("limit", "consumed", "forced_closure_tokens"):
            require(type(budget.get(key)) is int and budget[key] >= 0,
                    "invalid thinking budget field: " + key)
        require(budget["consumed"] <= budget["limit"] * choice_count and
                budget["limit"] <= 2147483647 and
                budget["forced_closure_tokens"] <= 14 * choice_count and
                budget["consumed"] + budget["forced_closure_tokens"] ==
                details["reasoning_tokens"], "inconsistent thinking budget usage")
    if "prompt_tokens_details" in value:
        details = value["prompt_tokens_details"]
        require(isinstance(details, dict), "invalid prompt token details")
        for key in _PROMPT_COUNTS:
            if key in details:
                require(type(details[key]) is int and
                        0 <= details[key] <= value["prompt_tokens"],
                        "invalid prompt token detail: " + key)
    preparation = value.get("q4t_audio_preparation", {})
    if "q4t_audio_preparation" in value:
        require(isinstance(preparation, dict) and
                all(type(preparation.get(key)) is int
                    for key in ("input_tokens", "output_tokens", "audio_tokens")),
                "invalid audio preparation usage")
        require(0 < preparation["audio_tokens"] <= preparation["input_tokens"]
                <= value["prompt_tokens"] and
                0 <= preparation["output_tokens"] <= value["completion_tokens"] and
                preparation["input_tokens"] + preparation["output_tokens"] < (1 << 53),
                "invalid audio preparation token count")
        require(value.get("prompt_tokens_details", {}).get("audio_tokens")
                == preparation["audio_tokens"], "inconsistent prompt audio tokens")
    if "q4t_audio_synthesis" in value:
        audio = value["q4t_audio_synthesis"]
        require(isinstance(audio, dict) and set(audio) == {"input_tokens", "output_tokens"},
                "invalid audio synthesis usage")
        for key, total in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
            require(type(audio[key]) is int and
                    0 <= audio[key] <= value[total] - preparation.get(key, 0),
                    "invalid audio synthesis token count")
        require((value.get("completion_tokens_details") or {}).get("audio_tokens", 0) <= audio["output_tokens"],
                "audio tokens exceed synthesis output")
    return deepcopy(value)


def _citation_length(content):
    # Offsets refer to original characters, before template formatting.
    if isinstance(content, str):
        return len(_text(content, "invalid citation content"))
    require(isinstance(content, list) and content, "citation needs message content")
    length = 0
    for part in content:
        require(isinstance(part, dict), "invalid citation content part")
        key = "refusal" if part.get("type") == "refusal" else "text"
        length += len(_text(part.get(key), "invalid citation text"))
    return length


def _citation_offset(value, length):
    # Bound the value before converting a Decimal with a large exponent.
    error = "citation offsets outside original text"
    require(type(value) in (int, float, Decimal) and
            (not isinstance(value, Decimal) or value.is_finite()) and
            0 <= value <= length, error)
    # An explicitly supplied Decimal zero can retain a large exponent in
    # dump_json. The native integer reader parses it as a signed int32.
    if isinstance(value, Decimal) and value.is_zero():
        require(-(1 << 31) <= value.as_tuple().exponent < (1 << 31), error)
        return 0
    index = int(value)
    require(index == value, error)
    return index


def _annotations(value, content, *, limit=_MAX_GENERATED_CITATIONS):
    require(isinstance(value, list) and len(value) <= limit,
            "invalid annotation list")
    length = _citation_length(content) if value else 0
    for annotation in value:
        require(isinstance(annotation, dict) and
                set(annotation) == {"type", "url_citation"} and
                annotation["type"] == "url_citation", "invalid annotation")
        citation = annotation["url_citation"]
        require(isinstance(citation, dict) and set(citation) ==
                {"url", "title", "start_index", "end_index"}, "invalid URL citation")
        # Match McpResourceUri for historical data. Never resolve the URI.
        url = _text(citation["url"], "missing citation URL", True)
        require(len(url.encode("utf-8")) <= 8192 and
                re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", url) and
                not re.search(r"[\x00-\x20\x7f]", url), "invalid citation URI")
        _text(citation["title"], "invalid citation title")
        start = _citation_offset(citation["start_index"], length)
        end = _citation_offset(citation["end_index"], length)
        require(start <= end, "citation offsets outside original text")


def _audio_identity(key, value):
    if key == "id":
        require(isinstance(value, str) and
                re.fullmatch(r"audio_[A-Za-z0-9_-]{1,250}", value),
                "invalid audio id")
    else:
        require(type(value) in (int, float, Decimal) and
                (not isinstance(value, Decimal) or value.is_finite()) and
                0 < value < (1 << 53) and int(value) == value,
                "invalid audio expiry")


def _audio_transcript(value):
    # Match chat_audio_history.cpp ValidTranscript after joining all deltas.
    text = _text(value, "invalid audio transcript", True)
    require("\0" not in text and len(text.encode("utf-8")) <= 1 << 20,
            "invalid audio transcript")


def _audio_message(value):
    require(isinstance(value, dict) and
            set(value) == {"id", "expires_at", "transcript", "data"},
            "incomplete or unknown Chat audio fields")
    for key in ("id", "expires_at"):
        _audio_identity(key, value[key])
    _audio_transcript(value["transcript"])
    data = _text(value["data"], "missing audio data", True)
    try:
        decoded = base64.b64decode(data, validate=True)
    except ValueError as error:
        raise ProtocolError("invalid audio base64") from error
    require(base64.b64encode(decoded).decode("ascii") == data,
            "invalid audio base64")


class _AudioStream:
    def __init__(self):
        self.fields = {}
        self.data = []
        self.transcript = []

    def feed(self, delta):
        require(isinstance(delta, dict) and delta and
                set(delta) <= {"id", "expires_at", "transcript", "data"},
                "invalid audio delta")
        for key in ("id", "expires_at"):
            if key in delta:
                value = delta[key]
                _audio_identity(key, value)
                require(self.fields.get(key, value) == value,
                        "audio identity changed mid-stream")
                self.fields[key] = value
        if "data" in delta:
            self.data.append(_text(delta["data"], "invalid audio data", True))
        if "transcript" in delta:
            self.transcript.append(_text(delta["transcript"], "invalid audio transcript"))

    def result(self):
        require(self.transcript, "missing audio transcript")
        return {**self.fields, "transcript": "".join(self.transcript),
                "data": "".join(self.data)}


def _message(value, *, check_arguments=_arguments):
    require(isinstance(value, dict) and value.get("role") == "assistant",
            "expected assistant message")
    require(not (set(value) - {"role", "content", "reasoning_content", "reasoning",
                               "refusal", "tool_calls", "function_call", "annotations",
                               "audio"}), "unsupported message field")
    require("content" in value, "missing message content")
    if value["content"] is not None:
        _text(value["content"], "invalid content")
    if value.get("audio") is not None:
        _audio_message(value["audio"])
    if value.get("annotations") is not None:
        _annotations(value["annotations"], value["content"])
    if value.get("refusal") is not None:
        _text(value["refusal"], "invalid refusal")
    reasoning_fields = [key for key in ("reasoning_content", "reasoning")
                        if value.get(key) is not None]
    require(len(reasoning_fields) <= 1, "mixed reasoning response fields")
    for key in reasoning_fields:
        _text(value[key], "invalid " + key)
    calls = value.get("tool_calls")
    if calls is None:
        calls = []
    require(isinstance(calls, list) and len(calls) <= MAX_TOOL_CALLS,
            "invalid tool call list")
    ids = set()
    function = value.get("function_call")
    if function is not None:
        require(not calls and isinstance(function, dict) and
                set(function) == {"name", "arguments"}, "invalid legacy function call")
        _tool_name(function.get("name"), "legacy")
        check_arguments(function.get("arguments"))
    for call in calls:
        require(isinstance(call, dict) and call.get("type") in ("function", "custom"),
                "expected function or custom tool call")
        kind = call["type"]
        require(set(call) == {"id", "type", kind}, "invalid tool call fields")
        identifier = _tool_id(call.get("id"))
        require(identifier not in ids, "duplicate tool call id")
        ids.add(identifier)
        value_field = "input" if kind == "custom" else "arguments"
        definition = call.get(kind)
        require(isinstance(definition, dict) and set(definition) == {"name", value_field},
                "invalid tool payload")
        _tool_name(definition.get("name"), kind)
        if kind == "custom":
            _text(definition.get("input"), "custom input must be text")
        else:
            check_arguments(definition.get("arguments"))
    return deepcopy(value)


class _TokenScoreError(ProtocolError):
    pass


def _token_score(value):
    # Scores use finite doubles. Preserve their sign and zero/nonzero
    # distinction, including when a Decimal rounds to a whole number.
    error = "invalid token probability"
    if type(value) not in (int, float, Decimal):
        raise _TokenScoreError(error)
    try:
        number = float(value)
    except (OverflowError, ValueError) as exc:
        raise _TokenScoreError(error) from exc
    if not math.isfinite(number) or number > 0 or (number == 0 and value != 0):
        raise _TokenScoreError(error)
    return number


def _logprobs(value):
    if value is None:
        return None
    require(isinstance(value, dict) and set(value) == {"content", "refusal"},
            "invalid logprobs container")

    def token(item, top=False):
        required = {"token", "logprob", "bytes"} | (set() if top else {"top_logprobs"})
        require(isinstance(item, dict) and set(item) == required,
                "invalid token logprobs")
        _text(item["token"], "invalid token string")
        _token_score(item["logprob"])
        require(item["bytes"] is None or (isinstance(item["bytes"], list) and
            all(type(byte) is int and 0 <= byte <= 255 for byte in item["bytes"])),
            "invalid token bytes")
        if not top:
            require(isinstance(item["top_logprobs"], list) and
                    len(item["top_logprobs"]) <= 20, "invalid alternatives")
            for alternative in item["top_logprobs"]:
                token(alternative, True)
    for entries in value.values():
        require(entries is None or isinstance(entries, list), "invalid logprobs list")
        for item in entries or []:
            token(item)
    return deepcopy(value)


_TEXT_CATEGORIES = frozenset((
    "harassment", "harassment/threatening", "hate", "hate/threatening",
    "illicit", "illicit/violent", "sexual/minors"))
_MODERATION_CATEGORIES = _TEXT_CATEGORIES.union((
    "self-harm", "self-harm/instructions", "self-harm/intent", "sexual",
    "violence", "violence/graphic"))


def _moderation(value):
    if value is None:
        return None
    require(isinstance(value, dict) and set(value) == {"input", "output"},
            "invalid moderation directions")
    for report in value.values():
        require(isinstance(report, dict), "invalid moderation report")
        if report.get("type") == "error":
            code = _text(report.get("code"), "missing moderation error code", True)
            message = _text(report.get("message"), "missing moderation error message", True)
            require(len(report) == 3 and len(code.encode()) <= 128 and
                    len(message.encode()) <= 1024, "invalid moderation error")
            continue
        require(len(report) == 3 and report.get("type") == "moderation_results" and
                isinstance(report.get("results"), list) and len(report["results"]) == 1,
                "expected one moderation result per direction")
        _text(report.get("model"), "missing moderation model", True)
        for result in report["results"]:
            require(isinstance(result, dict) and len(result) == 6 and
                    result.get("type") == "moderation_result" and
                    result.get("model") == report["model"] and
                    type(result.get("flagged")) is bool,
                    "invalid moderation result")
            categories, scores = result.get("categories"), result.get("category_scores")
            require(isinstance(categories, dict) and set(categories) == _MODERATION_CATEGORIES and
                    isinstance(scores, dict) and set(categories) == set(scores),
                    "incomplete moderation categories")
            require(all(type(v) is bool for v in categories.values()) and
                    any(categories.values()) == result["flagged"] and
                    all(type(v) in (int, float) and 0 <= v <= 1 for v in scores.values()),
                    "invalid moderation scores")
            applied = result.get("category_applied_input_types")
            require(isinstance(applied, dict) and set(applied) == set(scores),
                    "invalid moderation modalities")
            for name, types in applied.items():
                require(isinstance(types, list) and len(types) <= 2 and
                        all(t in ("text", "image") for t in types) and
                        len(types) == len(set(types)) and
                        not (name in _TEXT_CATEGORIES and "image" in types) and
                        (types or (not categories[name] and scores[name] == 0)),
                        "invalid moderation modalities")
    return deepcopy(value)


def _moderation_usage(value, reports):
    require((reports is None) == (value is None), "incomplete moderation receipt")
    if value is None:
        return None
    require(isinstance(value, dict) and
            set(value) == {"input_tokens", "output_tokens", "model_steps"} and
            all(type(v) is int and v >= 0 for v in value.values()) and
            value["model_steps"] <= 2 and value["output_tokens"] <= 1024,
            "invalid moderation usage")
    # Both directions use the canonical served model, even for an alias.
    models = [r["model"] for r in reports.values() if r["type"] == "moderation_results"]
    require(len(set(models)) <= 1 and len(models) <= value["model_steps"] and
            value["input_tokens"] >= len(models) and value["output_tokens"] >= len(models),
            "inconsistent moderation reports and usage")
    return deepcopy(value)


@dataclass(frozen=True)
class Completion:
    id: str
    model: str
    message: dict
    finish_reason: str
    usage: dict | None
    logprobs: dict | None = None
    moderation: dict | None = None
    q4t_moderation_usage: dict | None = None
    created: int | None = None
    service_tier: str | None = None
    metadata: dict | None = None


def _completion(identifier, model, message, finish, usage, logprobs=None,
                choice_count=1, moderation=None, moderation_usage=None, *,
                created=None, service_tier=None, metadata=None, preserve_tool_arguments=False):
    _text(identifier, "missing response id", True)
    _text(model, "missing response model", True)
    require(created is None or type(created) is int, "invalid response creation time")
    _service_tier(service_tier)
    require(finish in ("stop", "tool_calls", "function_call", "length", "content_filter"),
            "unsupported or missing finish_reason")
    require(type(preserve_tool_arguments) is bool, "preserve_tool_arguments must be boolean")
    raw_arguments = finish == "length" or (
        preserve_tool_arguments and finish in ("tool_calls", "function_call"))
    message = _message(message, check_arguments=_argument_text if raw_arguments else _arguments)
    has_tools = bool(message.get("tool_calls"))
    require(finish != "tool_calls" or has_tools, "tool finish without calls")
    legacy = message.get("function_call") is not None
    require(message.get("refusal") is None or not (has_tools or legacy),
            "refusal cannot authorize tool execution")
    require(finish != "function_call" or legacy, "function finish without call")
    require(not legacy or finish in ("function_call", "length"), "legacy call finish mismatch")
    require(not has_tools or finish in ("tool_calls", "length"), "tool call finish mismatch")
    counts = None if usage is None else _usage(usage, choice_count)
    reports = _moderation(moderation)
    return Completion(identifier, model, message, finish, counts,
                      _logprobs(logprobs), reports,
                      _moderation_usage(moderation_usage, reports), created, service_tier, _chat_metadata(metadata))


@dataclass(frozen=True)
class MultiCompletion:
    id: str
    model: str
    choices: list
    usage: dict | None
    moderation: dict | None = None
    q4t_moderation_usage: dict | None = None
    created: int | None = None
    service_tier: str | None = None
    metadata: dict | None = None

    def select(self, index, *, preserve_tool_arguments=False):
        require(type(index) is int and 0 <= index < len(self.choices),
                "invalid choice selection")
        choice = self.choices[index]
        result = _completion(self.id, self.model, choice["message"],
                           choice["finish_reason"], self.usage,
                           choice["logprobs"], len(self.choices), self.moderation,
                           self.q4t_moderation_usage, created=self.created,
                           service_tier=self.service_tier, metadata=self.metadata,
                           preserve_tool_arguments=preserve_tool_arguments)
        return _bind_stream_names(result, {0: getattr(self, "_extended_names", {}).get(index)})


def validate_choice_count(request, result):
    """An omitted or null n requests one choice. JSON booleans are not counts."""
    expected = request.get("n")
    actual = len(result.choices) if isinstance(result, MultiCompletion) else 1
    require(same_json_value(1 if expected is None else expected, actual),
            "response choice count mismatch")


def _schema_ref(root, ref):
    require(isinstance(ref, str) and ref.startswith("#") and
            not re.search(r"%(?![a-fA-F0-9]{2})", ref), "invalid local schema reference")
    try:
        pointer = urllib.parse.unquote(ref[1:], errors="strict")
    except UnicodeError as exc:
        raise ProtocolError("invalid local schema reference") from exc
    if not pointer:
        return root
    require(pointer.startswith("/"), "invalid local schema reference")
    node = root
    for token in pointer[1:].split("/"):
        require(not re.search(r"~(?![01])", token), "invalid schema pointer escape")
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            require(key.isascii() and key.isdigit() and len(key) <= 20 and int(key) < len(node),
                    "invalid schema pointer index")
            node = node[int(key)]
        else:
            require(isinstance(node, dict) and key in node, "unknown schema reference")
            node = node[key]
    return node


def _decimal(value):
    require(type(value) in (int, float, Decimal), "invalid schema number")
    if isinstance(value, float):
        return Decimal(str(value))
    return value if isinstance(value, Decimal) else Decimal(value)


def _multiple(value, step):
    # Normalize coefficients without Decimal context rounding. Never build a
    # string of zeroes to align a potentially million-digit exponent.
    def parts(number):
        _, digits, power = number.as_tuple()
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
        return int(Decimal((0, digits[:end], 0))), power + len(digits) - end

    if step <= 0 or not value:
        return step > 0
    a, p = parts(value)
    b, q = parts(step)
    # Native exponents are bounded to 10**6 plus at most 16384 coefficient digits.
    require(max(abs(p), abs(q)) <= 1016384, "schema exponent limit")
    return p >= q and a * pow(10, p - q, b) % b == 0


# BEGIN shared receipt strings (also shipped as standalone Responses reader)
# Match src/server/schema_string.cpp locally. No DNS, locale or network I/O.
_LEAP_DATES = frozenset("""
1972-06-30 1972-12-31 1973-12-31 1974-12-31 1975-12-31 1976-12-31 1977-12-31
1978-12-31 1979-12-31 1981-06-30 1982-06-30 1983-06-30 1985-06-30 1987-12-31
1989-12-31 1990-12-31 1992-06-30 1993-06-30 1994-06-30 1995-12-31 1997-06-30
1998-12-31 2005-12-31 2008-12-31 2012-06-30 2015-06-30 2016-12-31
""".split())


def _schema_clock(value, day=None):
    match = re.fullmatch(r"([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?"
                         r"(?:[Zz]|([+-])([0-9]{2}):([0-9]{2}))", value)
    if not match:
        return False
    h, m, s, sign, oh, om = match.groups("0")
    if int(h) > 23 or int(m) > 59 or int(oh) > 23 or int(om) > 59:
        return False
    if s != "60":
        return int(s) < 60
    offset = (int(oh) * 60 + int(om)) * (-1 if sign == "-" else 1)
    shift, minute = divmod(int(h) * 60 + int(m) - offset, 1440)
    return minute == 1439 and (day is None or (1972 <= day.year <= 2017 and
                               (day + timedelta(days=shift)).isoformat() in _LEAP_DATES))


_DURATION_UNIT = re.compile(r"[0-9]+([A-Z])")


def _duration_part(text, order):
    pos, last = 0, None
    while pos < len(text):
        match = _DURATION_UNIT.match(text, pos)
        if not match:
            return False
        unit = order.find(match[1])
        if unit < 0 or (last is not None and unit != last + 1):
            return False
        pos, last = match.end(), unit
    return True


def _schema_ip(value, version):
    if not 0 < len(value) <= 45 or "%" in value or "\0" in value or not value.isascii():
        return False
    try:
        socket.inet_pton(socket.AF_INET if version == 4 else socket.AF_INET6, value)
        return True
    except OSError:
        return False


# Unicode 15.1.0, Scripts, DerivedJoiningType, DerivedCoreProperties and
# HangulSyllableType. Only needed for ASCII punycode labels (RFC 5892).
# UNICODE LICENSE V3
#
# COPYRIGHT AND PERMISSION NOTICE
#
# Copyright © 1991-2023 Unicode, Inc.
#
# NOTICE TO USER: Carefully read the following legal agreement. BY
# DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
# SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
# TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
# DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.
#
# Permission is hereby granted, free of charge, to any person obtaining a
# copy of data files and any associated documentation (the "Data Files") or
# software and any associated documentation (the "Software") to deal in the
# Data Files or Software without restriction, including without limitation
# the rights to use, copy, modify, merge, publish, distribute, and/or sell
# copies of the Data Files or Software, and to permit persons to whom the
# Data Files or Software are furnished to do so, provided that either (a)
# this copyright and permission notice appear with all copies of the Data
# Files or Software, or (b) this copyright and permission notice appear in
# associated Documentation.
#
# THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
# KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
# THIRD PARTY RIGHTS.
#
# IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
# BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
# OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
# WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
# ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
# FILES OR SOFTWARE.
#
# Except as contained in this notice, the name of a copyright holder shall
# not be used in advertising or otherwise to promote the sale, use or other
# dealings in these Data Files or Software without prior written
# authorization of the copyright holder.
_JOIN_LEFT = re.compile(
    r"[\u0620\u0626\u0628\u062a-\u062e\u0633-\u063f\u0641-\u0647\u0649-\u064a\u066e-\u066f"
    r"\u0678-\u0687\u069a-\u06bf\u06c1-\u06c2\u06cc\u06ce\u06d0-\u06d1\u06fa-\u06fc\u06ff"
    r"\u0712-\u0714\u071a-\u071d\u071f-\u0727\u0729\u072b\u072d-\u072e\u074e-\u0758"
    r"\u075c-\u076a\u076d-\u0770\u0772\u0775-\u0777\u077a-\u077f\u07ca-\u07ea\u0841-\u0845"
    r"\u0848\u084a-\u0853\u0855\u0860\u0862-\u0865\u0868\u0886\u0889-\u088d\u08a0-\u08a9"
    r"\u08af-\u08b0\u08b3-\u08b8\u08ba-\u08c8\u1807\u1820-\u1878\u1887-\u18a8\u18aa"
    r"\ua840-\ua872\U00010ac0-\U00010ac4\U00010acd\U00010ad3-\U00010adc"
    r"\U00010ade-\U00010ae0\U00010aeb-\U00010aee\U00010b80\U00010b82\U00010b86-\U00010b88"
    r"\U00010b8a-\U00010b8b\U00010b8d\U00010b90\U00010bad-\U00010bae\U00010d00-\U00010d21"
    r"\U00010d23\U00010f30-\U00010f32\U00010f34-\U00010f44\U00010f51-\U00010f53"
    r"\U00010f70-\U00010f73\U00010f76-\U00010f81\U00010fb0\U00010fb2-\U00010fb3\U00010fb8"
    r"\U00010fbb-\U00010fbc\U00010fbe-\U00010fbf\U00010fc1\U00010fc4\U00010fca-\U00010fcb"
    r"\U0001e900-\U0001e943]")
_JOIN_RIGHT = re.compile(
    r"[\u0620\u0622-\u063f\u0641-\u064a\u066e-\u066f\u0671-\u0673\u0675-\u06d3\u06d5"
    r"\u06ee-\u06ef\u06fa-\u06fc\u06ff\u0710\u0712-\u072f\u074d-\u077f\u07ca-\u07ea"
    r"\u0840-\u0858\u0860\u0862-\u0865\u0867-\u086a\u0870-\u0882\u0886\u0889-\u088e"
    r"\u08a0-\u08ac\u08ae-\u08c8\u1807\u1820-\u1878\u1887-\u18a8\u18aa\ua840-\ua871"
    r"\U00010ac0-\U00010ac5\U00010ac7\U00010ac9-\U00010aca\U00010ace-\U00010ad6"
    r"\U00010ad8-\U00010ae1\U00010ae4\U00010aeb-\U00010aef\U00010b80-\U00010b91"
    r"\U00010ba9-\U00010bae\U00010d01-\U00010d23\U00010f30-\U00010f44\U00010f51-\U00010f54"
    r"\U00010f70-\U00010f81\U00010fb0\U00010fb2-\U00010fb6\U00010fb8-\U00010fbf"
    r"\U00010fc1-\U00010fc4\U00010fc9-\U00010fca\U0001e900-\U0001e943]")
_GREEK = re.compile(
    r"[\u0370-\u0373\u0375-\u0377\u037a-\u037d\u037f\u0384\u0386\u0388-\u038a\u038c\u038e-\u03a1"
    r"\u03a3-\u03e1\u03f0-\u03ff\u1d26-\u1d2a\u1d5d-\u1d61\u1d66-\u1d6a\u1dbf\u1f00-\u1f15"
    r"\u1f18-\u1f1d\u1f20-\u1f45\u1f48-\u1f4d\u1f50-\u1f57\u1f59\u1f5b\u1f5d\u1f5f-\u1f7d"
    r"\u1f80-\u1fb4\u1fb6-\u1fc4\u1fc6-\u1fd3\u1fd6-\u1fdb\u1fdd-\u1fef\u1ff2-\u1ff4"
    r"\u1ff6-\u1ffe\u2126\uab65\U00010140-\U0001018e\U000101a0\U0001d200-\U0001d245]")
_HEBREW = re.compile(
    r"[\u0591-\u05c7\u05d0-\u05ea\u05ef-\u05f4\ufb1d-\ufb36\ufb38-\ufb3c\ufb3e\ufb40-\ufb41"
    r"\ufb43-\ufb44\ufb46-\ufb4f]")
_KANA_HAN = re.compile(
    r"[\u2e80-\u2e99\u2e9b-\u2ef3\u2f00-\u2fd5\u3005\u3007\u3021-\u3029\u3038-\u303b"
    r"\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fd-\u30ff\u31f0-\u31ff\u32d0-\u32fe"
    r"\u3300-\u3357\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufa6d\ufa70-\ufad9\uff66-\uff6f"
    r"\uff71-\uff9d\U00016fe2-\U00016fe3\U00016ff0-\U00016ff1\U0001aff0-\U0001aff3"
    r"\U0001aff5-\U0001affb\U0001affd-\U0001affe\U0001b000-\U0001b122\U0001b132"
    r"\U0001b150-\U0001b152\U0001b155\U0001b164-\U0001b167\U0001f200\U00020000-\U0002a6df"
    r"\U0002a700-\U0002b739\U0002b740-\U0002b81d\U0002b820-\U0002cea1\U0002ceb0-\U0002ebe0"
    r"\U0002ebf0-\U0002ee5d\U0002f800-\U0002fa1d\U00030000-\U0003134a\U00031350-\U000323af]")
_DISALLOWED = re.compile(
    r"[\u00ad\u034f\u061c\u0640\u07fa\u1100-\u11ff\u17b4-\u17b5\u180b-\u180f\u200b-\u200f"
    r"\u202a-\u202e\u2060-\u206f\u20d0-\u20ff\u302e-\u302f\u3031-\u3035\u303b\u3164"
    r"\ua960-\ua97c\ud7b0-\ud7c6\ud7cb-\ud7fb\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
    r"\U0001bca0-\U0001bca3\U0001d100-\U0001d24f\U000e0000-\U000e0fff]")


def _join_context(word, i):
    # RFC 5892 Appendix A. Transparent joining marks can surround ZWNJ.
    if i and unicodedata.combining(word[i - 1]) == 9:
        return True
    if word[i] != "\u200c":
        return False

    def neighbour(step):
        j = i + step
        while 0 <= j < len(word):
            c = word[j]
            if unicodedata.category(c) not in ("Mn", "Me", "Cf") or c in "\u200c\u200d":
                return c
            j += step
        return ""

    return bool(_JOIN_LEFT.fullmatch(neighbour(-1)) and _JOIN_RIGHT.fullmatch(neighbour(1)))


def _schema_alabel(label):
    # Punycode, not the stdlib IDNA 2003 codec (which maps e.g. sharp S to ss).
    try:
        word = label[4:].encode("ascii").decode("punycode")
    except (UnicodeError, OverflowError, IndexError):
        return False
    if (not word or word.isascii() or word.encode("punycode").decode("ascii") != label[4:]
            or word[2:4] == "--" or word.startswith("-") or word.endswith("-")
            or unicodedata.category(word[0]).startswith("M")
            or not unicodedata.is_normalized("NFC", word)):
        return False
    if re.search("[٠-٩]", word) and re.search("[۰-۹]", word):
        return False
    # Unicode 15.1 CJK Extension I is absent from Python 3.12's UCD.
    # All 622 scalars are NFC-stable Lo with Bidi_Class=L.
    def extension_i(char):
        return 0x2EBF0 <= ord(char) <= 0x2EE5D

    for i, c in enumerate(word):
        if c in "-ßς۽۾་〇" or extension_i(c):
            continue
        if c in "\u200c\u200d":
            ok = _join_context(word, i)
        elif c == "·":
            ok = word[max(0, i-1):i+2] == "l·l"
        elif c == "͵":
            ok = _GREEK.fullmatch(word[i+1:i+2])
        elif c in "׳״":
            ok = i and _HEBREW.fullmatch(word[i-1])
        elif c == "・":
            ok = _KANA_HAN.search(word)
        else:
            normal = unicodedata.normalize("NFKC", c)
            ok = (unicodedata.category(c) in ("Ll", "Lu", "Lo", "Nd", "Lm", "Mn", "Mc")
                  and unicodedata.normalize("NFKC", normal.casefold()) == c
                  and not _DISALLOWED.search(c))
        if not ok:
            return False
    # RFC 5893, section 2, for labels containing right-to-left characters.
    bidi = ["L" if extension_i(c) else unicodedata.bidirectional(c) for c in word]
    if not {"R", "AL", "AN"}.intersection(bidi):
        return True
    return (bidi[0] in ("R", "AL") and not {"EN", "AN"}.issubset(bidi)
            and set(bidi) <= {"R", "AL", "AN", "EN", "ES", "CS", "ET", "ON", "BN", "NSM"}
            and next(b for b in reversed(bidi) if b != "NSM") in ("R", "AL", "EN", "AN"))


def _schema_host(value):
    if not 0 < len(value) <= 253 or not value.isascii():
        return False
    for label in value.lower().split("."):
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label):
            return False
        if label.startswith("xn--") and not _schema_alabel(label):
            return False
    return True


def _schema_email(value):
    if not 0 < len(value) <= 254 or not value.isascii():
        return False
    if value.startswith('"'):
        prefix = re.match(r'"(?:[ !#-\[\]-~]|\\[ -~])*"@', value)
        if not prefix:
            return False
        at = prefix.end() - 1
    else:
        at = value.find("@")
        if not all(re.fullmatch(r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+", part)
                   for part in value[:at].split(".")):
            return False
    if not 0 < at <= 64:
        return False
    domain = value[at+1:]
    if not (domain.startswith("[") and domain.endswith("]")):
        return _schema_host(domain)
    literal = domain[1:-1]
    if literal[:5].lower() == "ipv6:":
        return _schema_ip(literal[5:], 6)
    return _schema_ip(literal, 4) or bool(re.fullmatch(r"[0-9A-Za-z-]*[0-9A-Za-z]:[!-Z^-~]+", literal))


def _schema_format_valid(fmt, value):
    if fmt in ("date", "date-time"):
        prefix = value[:10]
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", prefix):
            return False
        try:
            year, month, day = map(int, prefix.split("-"))
            parsed = date(year or 400, month, day)  # Gregorian year 0000 is a leap year.
        except ValueError:
            return False
        if fmt == "date":
            return len(value) == 10
        return len(value) >= 20 and value[10] in "Tt" and _schema_clock(value[11:], parsed)
    if fmt == "time":
        return _schema_clock(value)
    if fmt == "duration":
        if len(value) < 3 or value[0] != "P":
            return False
        if value.endswith("W"):
            return bool(re.fullmatch(r"P[0-9]+W", value))
        days, sep, clock = value[1:].partition("T")
        return _duration_part(days, "YMD") and (not sep or bool(clock) and _duration_part(clock, "HMS"))
    if fmt == "uuid":
        return bool(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value))
    if fmt in ("ipv4", "ipv6"):
        return _schema_ip(value, 4 if fmt == "ipv4" else 6)
    if fmt == "hostname":
        return _schema_host(value)
    return fmt == "email" and _schema_email(value)


def _literal_matches(value, pattern):
    # Only compare anchored literals. Never compile an untrusted schema regex.
    if not (pattern.startswith("^") and pattern.endswith("$") and
            re.fullmatch(r"(?:[^\\.*+?()[\]{}|^$]|\\[\\.*+?()[\]{}|^$/-])*", pattern[1:-1])):
        return True
    return value == re.sub(r"\\(.)", r"\1", pattern[1:-1])
# END shared receipt strings


def _schema_check(root, reason):
    """Bind one submitted schema to completed values. General regex stays native."""
    remaining = 8 << 20
    targets = {}

    def charge(cost=1):
        nonlocal remaining
        remaining -= cost
        require(remaining >= 0, "Chat schema work limit")

    def resolve(ref):
        if ref not in targets:
            charge(len(ref))
            targets[ref] = _schema_ref(root, ref)
        return targets[ref]

    def equal(value, expected):
        charge()
        if isinstance(value, dict):
            charge(len(value))
            return (isinstance(expected, dict) and value.keys() == expected.keys() and
                    all(equal(v, expected[k]) for k, v in value.items()))
        if isinstance(value, list):
            return (isinstance(expected, list) and len(value) == len(expected) and
                    all(equal(v, w) for v, w in zip(value, expected)))
        if isinstance(value, (str, Decimal)):
            charge(len(str(value)))
        return same_json_value(value, expected)

    def matches(value, node, hops=0):
        charge()
        if isinstance(node, bool):
            return node
        require(isinstance(node, dict) and hops < 64, "invalid Chat schema traversal")
        if isinstance(value, Decimal):
            charge(len(str(value)))
        if "$ref" in node and not matches(value, resolve(node["$ref"]), hops + 1):
            return False
        if "anyOf" in node and not any(matches(value, alt, hops + 1) for alt in node["anyOf"]):
            return False
        if "const" in node and not equal(value, node["const"]):
            return False
        if "enum" in node and not any(equal(value, item) for item in node["enum"]):
            return False
        n = _decimal(value) if type(value) in (int, float, Decimal) else None
        if "type" in node:
            types = node["type"]
            types = [types] if isinstance(types, str) else types
            kind = "number" if n is not None else {
                str: "string", bool: "boolean", dict: "object", list: "array", type(None): "null"
            }[type(value)]
            if kind not in types and not (n is not None and "integer" in types and
                                          n == n.to_integral_value()):
                return False
        if n is not None:
            return (("minimum" not in node or n >= _decimal(node["minimum"])) and
                    ("maximum" not in node or n <= _decimal(node["maximum"])) and
                    ("exclusiveMinimum" not in node or n > _decimal(node["exclusiveMinimum"])) and
                    ("exclusiveMaximum" not in node or n < _decimal(node["exclusiveMaximum"])) and
                    ("multipleOf" not in node or _multiple(n, _decimal(node["multipleOf"]))))
        if isinstance(value, dict):
            required = node.get("required", [])
            charge(len(required))
            if any(k not in value for k in required):
                return False
            props = node.get("properties", {})
            default = node.get("additionalProperties", True)
            return all(matches(v, props.get(k, default)) for k, v in value.items())
        if isinstance(value, list):
            return (node.get("minItems", 0) <= len(value) <= node.get("maxItems", len(value)) and
                    all(matches(v, node.get("items", True)) for v in value))
        if isinstance(value, str):
            pattern = node.get("pattern", "")
            charge(len(value) + len(pattern))
            return (node.get("minLength", 0) <= len(value) <= node.get("maxLength", len(value)) and
                    ("format" not in node or _schema_format_valid(node["format"], value)) and
                    _literal_matches(value, pattern))
        return True

    # A malformed root is still invalid on a tool or refusal turn.
    node = root
    seen = set()
    while True:
        require(isinstance(node, dict) and id(node) not in seen and len(seen) < 64,
                "invalid response schema root")
        keys = node.get("required", [])
        require(isinstance(keys, list) and all(isinstance(k, str) for k in keys) and
                isinstance(node.get("properties", {}), dict), "invalid response schema properties")
        if "$ref" not in node:
            break
        seen.add(id(node))
        require(isinstance(node["$ref"], str), "invalid local schema reference")
        node = resolve(node["$ref"])

    def check(value):
        try:
            require(matches(value, root), reason)
        except (TypeError, KeyError, AttributeError, RecursionError, InvalidOperation) as exc:
            raise ProtocolError(reason) from exc

    return check


def _structured_object(content):
    _text(content, "missing structured Chat content", True)
    require(len(content.encode("utf-8")) <= 1024 * 1024, "structured Chat content too large")
    value = load_json(content, exact_numbers=True)
    require(isinstance(value, dict), "structured Chat content must be an object")
    return _check_embedded_object(value, "structured Chat")


def validate_structured_receipt(request, result):
    fmt = request.get("response_format")
    if fmt is None:
        return
    require(isinstance(fmt, dict) and "type" in fmt, "invalid response format")
    if fmt["type"] == "text":
        return
    check = None
    if fmt["type"] != "json_object":
        spec = fmt.get("json_schema")
        require(fmt["type"] == "json_schema" and isinstance(spec, dict), "invalid response format")
        check = _schema_check(spec.get("schema"), "structured Chat fields do not match the request")
    choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
    for choice in choices:
        if choice["finish_reason"] != "stop":
            continue
        message = choice["message"]
        content = message["content"]
        if message.get("refusal") is not None:
            require(not content, "structured answer mixed with refusal")
            continue
        if content is None and message.get("audio"):
            content = message["audio"]["transcript"]
        value = _structured_object(content)
        if check:
            check(value)


def validate_logprobs_receipt(request, result):
    """Check the original probability controls on every completed choice."""
    enabled, top = request.get("logprobs"), request.get("top_logprobs")
    require(enabled is None or type(enabled) is bool, "invalid logprobs option")
    if top is None:
        top = 0
    else:
        require(enabled and type(top) in (int, float, Decimal) and
                0 <= top <= 20 and int(top) == top, "invalid top_logprobs option")
    choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
    for choice in choices:
        scores = choice.get("logprobs")
        if not enabled or choice["finish_reason"] == "content_filter":
            require(scores is None, "unexpected Chat logprobs")
            continue
        message = choice["message"]
        # Audio-only output can hide the text used for synthesis. Tool-only
        # and silent turns may have no scored tokens. A token spanning a
        # parser boundary is reported once, with its original bytes.
        spoken = message.get("audio") and not message.get("refusal")
        visible = message.get("content") or spoken
        content = (scores or {}).get("content") or []
        refusal = (scores or {}).get("refusal") or []
        require(not content or visible, "unexpected Chat content logprobs")
        require(not refusal or message.get("refusal"), "unexpected Chat refusal logprobs")
        require(not (visible or message.get("refusal")) or content or refusal,
                "missing requested Chat logprobs")
        for entries in (content, refusal):
            require(all(len(row["top_logprobs"]) <= top for row in entries),
                    "Chat top_logprobs exceeds request")


def validate_audio_receipt(request, result):
    """Match spoken choices to the requested modalities before using the turn."""
    modes = request.get("modalities")
    if modes is None:
        modes = ["text"]
    require(isinstance(modes, list) and 1 <= len(modes) <= 2 and
            all(mode in ("audio", "text") for mode in modes) and
            len(set(modes)) == len(modes), "invalid audio modalities")
    enabled = "audio" in modes
    require(isinstance(request.get("audio"), dict) if enabled else request.get("audio") is None,
            "audio options do not match modalities")
    identities = set()
    choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
    for choice in choices:
        message = choice["message"]
        audio = message.get("audio")
        content = message.get("content")
        # Match SynthesizeChatAudio's utterance selection. Tool-only, filtered
        # and silent turns can complete without invoking the speech backend.
        utterance = content or message.get("refusal")
        if not enabled or choice["finish_reason"] == "content_filter":
            require(audio is None, "unexpected Chat audio")
            continue
        if audio is None:
            require(not utterance, "missing requested Chat audio")
            continue
        require(audio["id"] not in identities, "duplicate Chat audio id")
        identities.add(audio["id"])
        require("text" in modes or content is None, "unexpected Chat audio-only text")
        _audio_transcript(audio.get("transcript"))
        if "text" in modes or utterance:
            require(audio["transcript"] == utterance, "Chat audio transcript mismatch")
    counts = result.usage or {}
    details = counts.get("completion_tokens_details") or {}
    if "q4t_audio_synthesis" in counts or details.get("audio_tokens"):
        require(identities, "audio usage without spoken output")


def _bind_stream_names(result, by_choice):
    # Private parse evidence, not reply fields. Journal recovery reconstructs
    # it from the wire before validating the saved completion.
    names = dict(getattr(result, "_extended_names", {}))
    for index, values in by_choice.items():
        if values:
            names[index] = names.get(index, frozenset()).union(values)
    if names:
        object.__setattr__(result, "_extended_names", names)
    return result


def _tool_identity(tool):
    require(isinstance(tool, dict), "invalid tool")
    kind = tool.get("type")
    require(kind in ("function", "custom") and isinstance(tool.get(kind), dict),
            "invalid tool type")
    return kind, _tool_name(tool[kind].get("name"), kind)


def _check_declaration(kind, spec):
    if "description" in spec:
        _text(spec["description"], "invalid tool description")
    if kind == "function":
        require(set(spec) <= {"name", "description", "parameters", "strict"} and
                (spec.get("strict") is None or type(spec["strict"]) is bool),
                "invalid function declaration")
        if "parameters" in spec:
            params = spec["parameters"]
            require(isinstance(params, dict) and
                    ("properties" not in params or isinstance(params["properties"], dict)),
                    "invalid tool parameters")
        return
    require(set(spec) <= {"name", "description", "format"}, "invalid custom declaration")
    if "format" not in spec or spec["format"] == {"type": "text"}:
        return
    fmt = spec["format"]
    require(isinstance(fmt, dict) and set(fmt) == {"type", "grammar"} and
            fmt["type"] == "grammar", "invalid custom format")
    grammar = fmt["grammar"]
    require(isinstance(grammar, dict) and set(grammar) == {"syntax", "definition"} and
            grammar["syntax"] in ("regex", "lark"), "invalid custom grammar")
    definition = _text(grammar["definition"], "missing grammar definition", True)
    require(len(definition.encode()) <= 16384, "custom grammar exceeds limit")


def _tool_declarations(request):
    legacy = request.get("functions") is not None or request.get("function_call") is not None
    require(not legacy or (request.get("tools") is None and request.get("tool_choice") is None),
            "mixed tool controls")
    parallel = request.get("parallel_tool_calls", not legacy)
    require(type(parallel) is bool, "invalid tool parallelism")
    definitions = request.get("functions" if legacy else "tools")
    if definitions is None:
        definitions = []
    else:
        require(isinstance(definitions, list) and len(definitions) <= 128 and
                (not legacy or definitions), "invalid tool declarations")
    by_name = {}
    names = set()
    for item in definitions:
        tool = dict(type="function", function=item) if legacy else item
        kind, name = _tool_identity(tool)
        require(set(tool) == {"type", kind}, "invalid tool declaration")
        if legacy:
            _tool_name(name, "legacy")
        _check_declaration(kind, tool[kind])
        require(name not in names, "ambiguous tool names")
        names.add(name)
        by_name[kind, name] = tool[kind]
    return legacy, parallel, by_name


def _check_stream_names(extensions, declared):
    # A split name can overlap argument fragments. Once it matches a
    # declared tool and its input has started, it cannot change targets.
    require(extensions.isdisjoint(declared), "declared tool name changed after input began")


def _parsed_chat(request):
    prompt = "prompt" in request
    parsed = request.get("parse_response", not prompt)
    require(type(parsed) is bool and not (prompt and parsed), "invalid parse_response")
    return parsed


def _check_raw_choice(request, message, finish):
    if not _parsed_chat(request):
        require(not message.get("tool_calls") and finish not in ("tool_calls", "function_call")
                and all(message.get(k) is None for k in ("function_call", "reasoning", "reasoning_content", "refusal")),
                "parsed fields in raw Chat output")


def _tool_policy(request):
    """Check controls before I/O and again on independent offline receipts."""
    legacy, parallel, by_name = _tool_declarations(request)
    if not _parsed_chat(request):
        _check_raw_controls(request, by_name)
    legacy_output = legacy and not parallel
    declared = set(by_name)

    def reference(tool):
        kind, name = _tool_identity(tool)
        require(set(tool) == {"type", kind} and set(tool[kind]) == {"name"},
                "invalid tool reference")
        return kind, name

    selected = request.get("function_call" if legacy else "tool_choice")
    require(legacy or "tool_choice" not in request or selected is not None,
            "null tool_choice requires legacy controls")
    if legacy and isinstance(selected, dict):
        selected = dict(type="function", function=selected)
    if isinstance(selected, dict) and selected.get("type") == "allowed_tools":
        policy = selected.get("allowed_tools")
        require(set(selected) == {"type", "allowed_tools"} and isinstance(policy, dict)
                and set(policy) == {"mode", "tools"} and policy["mode"] in ("auto", "required")
                and isinstance(policy["tools"], list) and len(policy["tools"]) <= 128,
                "invalid allowed tools")
        allowed = {reference(t) for t in policy["tools"]}
        require(allowed <= declared and len(allowed) == len(policy["tools"]), "unknown allowed tool")
        required = policy["mode"] == "required"
    elif isinstance(selected, dict):
        allowed = {reference(selected)}
        require(allowed <= declared, "unknown named tool")
        required, parallel = True, False
    else:
        require(selected in (None, "auto", "none") or (not legacy and selected == "required"),
                "invalid tool choice")
        allowed = set() if selected == "none" else declared
        required = selected == "required"
    require(not required or allowed, "missing required tool declaration")

    # PlanOutputConstraints compiles all names before applying a nonempty
    # subset. Unconstrained auto, none and an empty allowlist skip this step.
    fmt = request.get("response_format")
    if allowed and (required or isinstance(selected, dict) or not parallel or
                    isinstance(fmt, dict) and fmt.get("type") in ("json_object", "json_schema") or
                    any(k == "custom" or spec.get("strict") is True
                        for (k, _), spec in by_name.items())):
        for _, name in by_name:
            _tool_name(name, "constrained")
    return legacy_output, parallel, by_name, allowed, required


def validate_tool_selection(request, result, *, preserve_tool_arguments=False):
    """Bind each completed tool turn to its parsed Chat request.

    Check the whole batch. Applications still authorize execution and check
    domain-specific constraints through prepare_tool_calls.
    """
    legacy_output, parallel, by_name, allowed, required = _tool_policy(request)
    for names in getattr(result, "_extended_names", {}).values():
        _check_stream_names(names, by_name)
    checks = {}
    choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
    for choice in choices:
        message, finish = choice["message"], choice["finish_reason"]
        # Offline callers can use this check independently of the HTTP client.
        _check_raw_choice(request, message, finish)
        if finish in ("length", "content_filter") or message.get("refusal") is not None:
            continue
        if finish == "stop":
            require(not required, "missing required tool call")
            continue
        require(finish == ("function_call" if legacy_output else "tool_calls"), "wrong tool response dialect")
        calls = _invocation_calls(message)
        require(parallel or len(calls) == 1, "unexpected parallel tool calls")
        for call in calls:
            identity = _tool_identity(call)
            require(identity in allowed, "tool outside request selection")
            spec = by_name[identity]
            if identity[0] != "function" or spec.get("strict") is False:
                continue
            schema = spec.get("parameters")
            if schema is None:
                if spec.get("strict") is not True:
                    continue
                schema = {"type": "object", "additionalProperties": False}
            if identity not in checks:
                checks[identity] = _schema_check(schema, "tool arguments do not match the request")
            raw = call["function"]["arguments"]
            if preserve_tool_arguments:
                # Only syntactically unusable arguments can bypass validation
                # for error feedback. prepare_tool_calls rejects these too.
                try:
                    _arguments(raw)
                except ProtocolError:
                    continue
            checks[identity](_structured_object(raw))


def validate_moderation_receipt(request, result):
    """Check the saved policy and return the blocking direction, if any."""
    options = request.get("moderation")
    if options is None:
        return
    require(isinstance(options, dict) and result.moderation is not None and
            result.q4t_moderation_usage is not None,
            "missing requested moderation receipt")
    policy = options.get("policy")
    if policy is None:
        return
    require(isinstance(policy, dict), "invalid moderation policy")
    for direction in ("input", "output"):
        rule = policy.get(direction)
        if rule is None:
            continue
        require(isinstance(rule, dict) and rule.get("mode") in ("score", "block"),
                "invalid moderation rule")
        if rule["mode"] != "block":
            continue
        report = result.moderation[direction]
        require(report["type"] == "moderation_results", "missing blocking decision")
        if report["results"][0]["flagged"]:
            choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
            require(all(c["finish_reason"] == "content_filter" and
                        c.get("logprobs") is None and
                        all(v in (None, "") for k, v in c["message"].items() if k != "role")
                        for c in choices), "output survived moderation block")
            # An input block prevents the output classifier from running.
            return direction


def _check_chat_mode(request, *, require_input):
    """Match the native input selector and the controls that need parsed replies."""
    prompt = "prompt" in request
    messages = "messages" in request
    require(not (prompt and messages) and (prompt or messages or not require_input),
            "provide exactly one of prompt or messages")
    if messages:
        require(isinstance(request["messages"], list) and request["messages"], "messages are required")
    _tool_policy(request)


def _check_raw_controls(request, tools):
    if "prompt" in request:
        _text(request["prompt"], "invalid Chat prompt", True)
        require(not {"tools", "verbosity", "enable_thinking", "preserve_thinking",
                     "reasoning_effort", "add_vision_id", "chat_template_kwargs"}.intersection(request),
                "Chat template options require messages")
    require(not {"tool_choice", "parallel_tool_calls", "reasoning_field",
                 "include_reasoning"}.intersection(request) and
            all(request.get(k) is None for k in ("functions", "function_call", "thinking_token_budget")),
            "Chat controls require parsed messages")
    fmt = request.get("response_format")
    require(fmt is None or fmt == {"type": "text"}, "output constraints require parsed messages")
    # A non-strict function can still be rendered into the input template.
    require(all(kind == "function" and spec.get("strict") is not True
                for (kind, _), spec in tools.items()), "constrained tools require parsed messages")


def validate_output_receipts(request, result):
    """Check request-dependent output before delivery, dispatch or recovery."""
    input_blocked = validate_moderation_receipt(request, result) == "input"
    validate_audio_receipt(request, result)
    validate_logprobs_receipt(request, result)
    validate_structured_receipt(request, result)
    include = request.get("include_reasoning", True)
    field = request.get("reasoning_field")
    require(type(include) is bool and ("reasoning_field" not in request or
            field in ("reasoning", "reasoning_content")), "invalid reasoning controls")
    choices = result.choices if isinstance(result, MultiCompletion) else [vars(result)]
    for choice in choices:
        _check_raw_choice(request, choice["message"], choice["finish_reason"])
        for name in ("reasoning", "reasoning_content"):
            if choice["message"].get(name) is not None:
                require(include and field in (None, name), "unexpected Chat reasoning field")

    # read_sse permits missing usage only when the caller didn't require it.
    usage = result.usage
    if usage is None:
        return
    # ChatModeration::EmptyCompletion precedes generation. Output filtering
    # instead retains the actual generation counts.
    if input_blocked:
        require(usage["total_tokens"] == 0, "generation usage after input block")
    limit = None if input_blocked else request.get("thinking_token_budget")
    budget = usage.get("q4t_thinking_budget")
    require(same_json_value(limit, budget["limit"] if budget else None),
            "Chat thinking budget differs from request")
    prediction = not input_blocked and request.get("prediction") is not None
    details = usage.get("completion_tokens_details") or {}
    # _usage already validates the pair and token arithmetic, including zero.
    require(("accepted_prediction_tokens" in details) == prediction,
            "Chat prediction usage differs from request")


def _choices_completion(identifier, model, choices, usage, moderation=None,
                        moderation_usage=None, *, require_usage=True,
                        created=None, service_tier=None, metadata=None, preserve_tool_arguments=False):
    require(usage is not None or not require_usage, "missing usage")
    require(isinstance(choices, list) and 1 <= len(choices) <= 128,
            "invalid choice count")
    require(all(isinstance(choice, dict) and type(choice.get("index")) is int
                for choice in choices), "invalid choice index")
    choices = sorted(choices, key=lambda choice: choice["index"])
    require([choice["index"] for choice in choices] == list(range(len(choices))),
            "missing or duplicate choice index")
    result = []
    for choice in choices:
        item = _completion(identifier, model, choice.get("message"),
                           choice.get("finish_reason"), usage,
                           choice.get("logprobs"), len(choices), moderation, moderation_usage,
                           created=created, service_tier=service_tier, metadata=metadata,
                           preserve_tool_arguments=preserve_tool_arguments)
        result.append(dict(index=choice["index"], message=item.message,
                           finish_reason=item.finish_reason, logprobs=item.logprobs))
    if len(choices) == 1:
        return item
    return MultiCompletion(identifier, model, result, item.usage, item.moderation,
                           item.q4t_moderation_usage, created, service_tier, item.metadata)


COMPLETION_RECEIPT_VERSION = 3


def supported_receipt_version(version):
    return type(version) is int and 1 <= version <= COMPLETION_RECEIPT_VERSION


def completion_matches_receipt(completion, receipt, version):
    """Check saved fields against the wire using the writer's receipt format."""
    if not isinstance(receipt, dict) or not supported_receipt_version(version):
        return False
    expected = asdict(completion)
    if version < 3 and "metadata" not in receipt:
        del expected["metadata"]
    if version == 1:
        for key in ("logprobs", "moderation", "q4t_moderation_usage"):
            if key not in receipt and expected.get(key) is None:
                expected.pop(key, None)
        if {"created", "service_tier"}.isdisjoint(receipt):
            del expected["created"], expected["service_tier"]
    if "created" in receipt and type(receipt["created"]) is not type(completion.created):
        return False
    return same_json_value(expected, receipt)


def _service_tier(value):
    require(value is None or value in ("auto", "default", "flex", "scale", "priority", "fast"),
            "invalid response service_tier")


def _chat_metadata(value):
    if value is None:
        return None
    require(isinstance(value, dict) and len(value) <= 16, "invalid Chat metadata")
    for key, item in value.items():
        require(len(_text(key, "invalid metadata key")) <= 64 and
                len(_text(item, "invalid metadata value")) <= 512, "Chat metadata limit")
    return dict(value)


# Project only known Chat fields. Keep metadata and tool argument strings
# intact. A tuple is an array schema.
_LOGPROB = "token probability"
_TOKEN_FIELDS = {"bytes": ("token byte",), "logprob": _LOGPROB}
_LOGPROB_FIELDS = ({**_TOKEN_FIELDS, "top_logprobs": (_TOKEN_FIELDS,)},)
_MESSAGE_FIELDS = {
    "audio": {"expires_at": "audio expiry"},
    "annotations": ({"url_citation": {"start_index": "citation offset: start_index",
                                     "end_index": "citation offset: end_index"}},),
}
_USAGE_FIELDS = {
    **{key: "usage field: " + key for key in _USAGE_COUNTS},
    "prompt_tokens_details": {key: "usage field: " + key for key in _PROMPT_COUNTS},
    "completion_tokens_details": {key: "usage field: " + key for key in _OUTPUT_COUNTS + _PREDICTION_COUNTS},
    "q4t_thinking_budget": {key: "thinking budget field: " + key for key in
                            ("limit", "consumed", "forced_closure_tokens")},
    "q4t_audio_preparation": {key: "audio preparation usage" for key in
                              ("input_tokens", "output_tokens", "audio_tokens")},
    "q4t_audio_synthesis": {key: "audio synthesis usage" for key in ("input_tokens", "output_tokens")},
}
_CHAT_CHOICE_FIELDS = {
    "index": "choice index",
    "logprobs": {key: _LOGPROB_FIELDS for key in ("content", "refusal")},
}
_CHAT_FIELDS = {
    "created": "response creation time",
    "q4t_moderation_usage": {key: "moderation usage" for key in ("input_tokens", "output_tokens", "model_steps")},
    "usage": _USAGE_FIELDS,
    "choices": ({**_CHAT_CHOICE_FIELDS, "message": _MESSAGE_FIELDS},),
}
_CHUNK_FIELDS = {
    **_CHAT_FIELDS,
    "choices": ({**_CHAT_CHOICE_FIELDS,
                 "delta": {**_MESSAGE_FIELDS, "tool_calls": ({"index": "tool index"},)}},),
}


def _chat_numbers(event, raw=None, *, receipt=False):
    """Return a normalized view. Copy only paths that actually change."""
    if not isinstance(event, dict) or "error" in event:
        return event
    exact = None

    def project(value, spec, path):
        nonlocal exact
        if isinstance(spec, str):
            lower = -(2**53 - 1) if not receipt and path == ("created",) else 0
            if spec == _LOGPROB and type(value) not in (float, Decimal):
                return _token_score(value)
            if type(value) is int:
                require(abs(value) < (1 << 53) and (not receipt or value >= 0), "invalid " + spec)
                return value
            if type(value) not in (float, Decimal):
                # Check a raw receipt before any SDK coercion. On the direct
                # route preserve the field validator's existing diagnosis.
                require(not receipt, "invalid " + spec)
                return value
            number = value
            if raw is not None:
                if exact is None:
                    # The JSON was already checked. Preserve float spellings
                    # here because Decimal folds the fractional width into
                    # the exponent, even for -0.0e-2147483648.
                    exact = json.loads(raw, parse_float=str)
                number = exact
                for key in path:
                    number = number[key]
                require(isinstance(number, str) and len(number) <= 16384, "invalid " + spec)
                if spec == _LOGPROB:
                    # A genuine zero may carry an exponent outside Decimal's
                    # range. The lexer has already validated this token.
                    if re.fullmatch(r"-?0(?:\.0+)?[eE][+-]?\d+", number):
                        return float(number)
                else:
                    exponent = float(number.lower().partition("e")[2] or 0)
                    require(-(1 << 31) <= exponent < (1 << 31), "invalid " + spec)
                try:
                    number = Decimal(number)
                except InvalidOperation as exc:
                    raise ProtocolError("invalid " + spec) from exc
            if spec == _LOGPROB:
                return _token_score(number)
            if raw is None and isinstance(number, Decimal) and number.is_zero():
                require(-(1 << 31) <= number.as_tuple().exponent < (1 << 31), "invalid " + spec)
            require((not isinstance(number, Decimal) or number.is_finite()) and
                    lower <= number < (1 << 53) and int(number) == number, "invalid " + spec)
            return int(number)
        if isinstance(spec, tuple) and isinstance(value, list):
            fields = ((i, spec[0]) for i in range(len(value)))
        elif isinstance(spec, dict) and isinstance(value, dict):
            fields = ((k, sub) for k, sub in spec.items() if k in value)
        else:
            return value
        out = value
        for k, sub in fields:
            child = project(value[k], sub, path + (k,))
            if child is not value[k]:
                if out is value:
                    out = value.copy()
                out[k] = child
        return out

    shape = _CHUNK_FIELDS if event.get("object") == "chat.completion.chunk" else _CHAT_FIELDS
    return project(event, shape, ())


def _wire_event(raw):
    return _chat_numbers(load_json(raw), raw)


def _envelope(value, kind):
    require(isinstance(value, dict), "response must be an object")
    if "error" in value:
        raise RemoteError(200, value["error"])
    require(value.get("object") == kind, "unexpected response object")
    if "created" in value:
        require(type(value["created"]) is int, "invalid response creation time")
    _service_tier(value.get("service_tier"))
    _text(value.get("id"), "missing response id", True)
    _text(value.get("model"), "missing response model", True)
    require(isinstance(value.get("choices"), list), "missing choices")
    if value.get("moderation") is not None:
        require(value.get("q4t_moderation_usage") is not None, "incomplete moderation receipt")
    else:
        require("q4t_moderation_usage" not in value, "unexpected moderation usage")


def _choice(choices):
    require(len(choices) == 1 and isinstance(choices[0], dict),
            "expected one choice")
    choice = choices[0]
    require(type(choice.get("index")) is int and choice["index"] == 0,
            "expected choice index zero")
    return choice


class _ChoiceStream:
    def __init__(self):
        self.identifier = self.model = self.finish = self.usage = None
        self.role = False
        self.logprobs = None
        self.reasoning_field = None
        self.content, self.reasoning, self.calls = [], [], []
        self.extended_names = set()
        self.refusal = None
        self.function_call = None
        self.annotations = None
        self.audio = None

    def feed(self, event):
        _envelope(event, "chat.completion.chunk")
        identity = (event["id"], event["model"])
        if self.identifier is None:
            self.identifier, self.model = identity
        require(identity == (self.identifier, self.model),
                "response identity changed mid-stream")
        choices = event["choices"]
        if not choices:
            require(self.finish is not None and self.usage is None,
                    "unexpected or duplicate usage terminal")
            self.usage = _usage(event.get("usage"))
            return
        require(self.finish is None and event.get("usage") is None,
                "choice after terminal or usage on a choice")
        choice = _choice(choices)
        probabilities = _logprobs(choice.get("logprobs"))
        if probabilities is not None:
            if self.logprobs is None:
                self.logprobs = dict(content=None, refusal=None)
            for key in ("content", "refusal"):
                if probabilities[key] is not None:
                    if self.logprobs[key] is None:
                        self.logprobs[key] = []
                    self.logprobs[key].extend(probabilities[key])
        delta = choice.get("delta")
        require(isinstance(delta, dict), "missing delta")
        if "finish_reason" not in choice:
            require(set(delta) == {"audio"} and isinstance(delta["audio"], dict) and
                    set(delta["audio"]) == {"expires_at"}, "missing finish_reason outside audio expiry")
        require(not (set(delta) - {"role", "content", "reasoning_content", "reasoning",
                                   "refusal", "tool_calls", "function_call", "annotations",
                                   "audio"}), "unsupported delta field")
        if "role" in delta:
            require(not self.role and delta["role"] == "assistant",
                    "invalid or duplicate assistant role")
            self.role = True
        require(self.role, "delta before assistant role")
        if delta.get("audio") is not None:
            if self.audio is None:
                self.audio = _AudioStream()
            self.audio.feed(delta["audio"])
        if delta.get("content") is not None:
            self.content.append(_text(delta["content"], "invalid content"))
        if delta.get("annotations") is not None:
            require(isinstance(delta["annotations"], list), "invalid annotation delta")
            if self.annotations is None:
                self.annotations = []
            require(len(self.annotations) + len(delta["annotations"]) <= _MAX_GENERATED_CITATIONS,
                    "annotation capacity exceeded")
            self.annotations.extend(deepcopy(delta["annotations"]))
        if delta.get("refusal") is not None:
            if self.refusal is None:
                self.refusal = []
            self.refusal.append(_text(delta["refusal"], "invalid refusal"))
        for name in ("reasoning_content", "reasoning"):
            if delta.get(name) is None:
                continue
            require(self.reasoning_field in (None, name),
                    "reasoning response field changed mid-stream")
            self.reasoning_field = name
            self.reasoning.append(_text(delta[name], "invalid " + name))
        calls = delta.get("tool_calls", [])
        require(isinstance(calls, list), "invalid tool delta list")
        for call in calls:
            self.tool(call)
        function = delta.get("function_call")
        if function is not None:
            require(not self.calls and isinstance(function, dict) and
                    not (set(function) - {"name", "arguments"}), "invalid legacy function delta")
            if self.function_call is None:
                self.function_call = dict(name="", arguments=[])
            # Members of one delta arrive together regardless of JSON order.
            call = self.function_call
            name = _text(function.get("name", ""), "invalid function name")
            if name:
                if call["arguments"] and call["name"]:
                    self.extended_names.add(("function", call["name"]))
                call["name"] = _tool_name(call["name"] + name, "legacy")
            args = _text(function.get("arguments", ""), "invalid function arguments")
            if args:
                call["arguments"].append(args)
        finish = choice.get("finish_reason")
        if finish is not None:
            require(finish in ("stop", "tool_calls", "function_call", "length", "content_filter"),
                    "unsupported finish_reason")
            self.finish = finish

    def tool(self, delta):
        require(self.function_call is None, "mixed function and tool delta dialects")
        require(isinstance(delta, dict), "invalid tool delta")
        index = delta.get("index")
        require(type(index) is int and 0 <= index <= len(self.calls),
                "non-contiguous tool index")
        if index == len(self.calls):
            require(index < MAX_TOOL_CALLS and delta.get("type") in ("function", "custom"),
                    "invalid tool type or too many calls")
            identifier = _tool_id(delta.get("id"))
            require(all(c["id"] != identifier for c in self.calls), "duplicate tool id")
            kind = delta["type"]
            require(isinstance(delta.get(kind), dict), "missing initial tool payload")
            _text(delta[kind].get("name"), "missing tool name", True)
            self.calls.append(dict(id=identifier, type=kind, name="", value=[]))
        call = self.calls[index]
        kind = call["type"]
        value_field = "input" if kind == "custom" else "arguments"
        require(not (set(delta) - {"index", "id", "type", kind}) and
                delta.get("id", call["id"]) == call["id"] and
                delta.get("type", kind) == kind, "tool identity changed mid-stream")
        definition = delta.get(kind, {})
        require(isinstance(definition, dict) and not (set(definition) - {"name", value_field}),
                "invalid tool delta fields")
        if "name" in definition:
            part = _text(definition["name"], "invalid tool name")
            if part and call["value"]:
                self.extended_names.add((kind, call["name"]))
            call["name"] = _tool_name(call["name"] + part, kind)
        if value_field in definition:
            value = _text(definition[value_field], "invalid tool " + value_field)
            if value:
                call["value"].append(value)

    def message(self, *, partial=False):
        require(self.role and (partial or self.finish is not None),
                "incomplete SSE terminal")
        content, reasoning = "".join(self.content), "".join(self.reasoning)
        message = dict(role="assistant", content=content)
        if self.audio is not None:
            if partial:
                message["audio"] = dict(self.audio.fields, data="".join(self.audio.data),
                                        transcript="".join(self.audio.transcript))
            else:
                message["audio"] = self.audio.result()
            if not content:
                message["content"] = None
        if self.annotations is not None:
            message["annotations"] = self.annotations
        if self.refusal is not None:
            message["refusal"] = "".join(self.refusal)
            if not content:
                message["content"] = None
        if self.reasoning_field is not None:
            message[self.reasoning_field] = reasoning
        if self.calls:
            message["tool_calls"] = [dict(id=c["id"], type=c["type"], **{c["type"]:
                dict(name=c["name"], **{
                    "input" if c["type"] == "custom" else "arguments": "".join(c["value"])})})
                for c in self.calls]
            if not content:
                message["content"] = None
        if self.function_call is not None:
            message["function_call"] = dict(name=self.function_call["name"],
                                            arguments="".join(self.function_call["arguments"]))
            if not content:
                message["content"] = None
        return message


class _Stream:
    def __init__(self):
        self.identity = None
        self.diagnostic = False
        self.service_tier = None
        self.choices = {}
        self.usage = None
        self.moderation = self.moderation_usage = None

    @property
    def finish(self):
        return True if self.choices and all(state.finish is not None
                        for state in self.choices.values()) else None

    def feed(self, event):
        _envelope(event, "chat.completion.chunk")
        identity = (event["id"], event["model"], event.get("created"))
        if self.identity is None:
            self.identity = identity
        require(self.identity == identity, "response identity changed mid-stream")
        tier = event.get("service_tier")
        if tier is not None:
            require(self.service_tier is None or self.service_tier == tier,
                    "response service_tier changed mid-stream")
            self.service_tier = tier
        choices = event["choices"]
        if not choices and event.get("moderation") is not None:
            require(self.finish is not None and self.usage is None and
                    self.moderation is None, "unexpected moderation terminal")
            self.moderation = _moderation(event["moderation"])
            self.moderation_usage = _moderation_usage(event.get("q4t_moderation_usage"), self.moderation)
            if event.get("usage") is None:
                return
        if not choices:
            require(self.finish is not None and self.usage is None,
                    "unexpected or duplicate usage terminal")
            self.usage = _usage(event.get("usage"), len(self.choices))
            return
        require(self.moderation is None and event.get("moderation") is None,
                "choice during or after moderation terminal")
        require(self.usage is None and event.get("usage") is None and
                len(choices) <= 128, "choice after usage or mixed usage")
        seen = set()
        for choice in choices:
            require(isinstance(choice, dict), "invalid choice")
            index = choice.get("index")
            require(type(index) is int and 0 <= index < 128 and index not in seen,
                    "invalid or duplicate choice index")
            seen.add(index)
            state = self.choices.setdefault(index, _ChoiceStream())
            state.feed(dict(event, choices=[dict(choice, index=0)]))

    def result(self, require_usage, preserve_tool_arguments):
        require(self.finish is not None, "incomplete SSE terminal")
        values = []
        for index, state in self.choices.items():
            values.append(dict(index=index, message=state.message(),
                               finish_reason=state.finish, logprobs=state.logprobs))
        result = _choices_completion(*self.identity[:2], values, self.usage,
                                   self.moderation, self.moderation_usage,
                                   require_usage=require_usage,
                                   created=self.identity[2], service_tier=self.service_tier,
                                   preserve_tool_arguments=preserve_tool_arguments)
        return _bind_stream_names(result, {i: c.extended_names for i, c in self.choices.items()})


def _sse_lines(response, max_bytes, max_event_bytes):
    """Yield original lines, including their CR, LF or CRLF terminator."""
    read = getattr(response, "read1", None) or response.readline
    endings = re.compile(rb"\r\n?|\n")
    pending = bytearray()
    total = 0
    while True:
        chunk = read(min(65536, max_event_bytes + 1, max_bytes - total + 1))
        if not chunk:
            if pending:
                yield bytes(pending)
            return
        total += len(chunk)
        require(total <= max_bytes, "response byte budget exceeded")
        start = 0
        if pending.endswith(b"\r"):
            # A CR at the end of the last read may be half of CRLF.
            if chunk.startswith(b"\n"):
                pending.extend(b"\n")
                start = 1
            yield bytes(pending)
            pending.clear()
        for ending in endings.finditer(chunk, start):
            if ending.end() == len(chunk) and ending.group() == b"\r":
                break
            pending.extend(chunk[start:ending.end()])
            yield bytes(pending)
            pending.clear()
            start = ending.end()
        pending.extend(chunk[start:])
        require(len(pending) <= max_event_bytes, "SSE event byte budget exceeded")


def request_credentials(request, *, required=False):
    """Match the native request ID and cancellation token as one pair."""
    require(isinstance(request, dict), "invalid cancellation credentials")
    if not required and "request_id" not in request and "cancel_token" not in request:
        return None
    identifier, token = request.get("request_id"), request.get("cancel_token")
    require(isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier)
            and not identifier.startswith(("chatcmpl-auto-", "cmpl-auto-"))
            and isinstance(token, str) and re.fullmatch(r"[0-9a-f]{64}", token),
            "invalid cancellation credentials")
    return identifier, token


def request_timeout_ms(value):
    """Validate the native integer contract without rounding a decimal first."""
    require((type(value) in (int, float) or
             isinstance(value, Decimal) and value.is_finite()) and
            1 <= value <= MAX_REQUEST_TIMEOUT_MS and int(value) == value,
            "invalid request deadline")
    return int(value)


def stream_requires_usage(request):
    """Validate the response mode. Omission and JSON null both select JSON."""
    stream = request.get("stream")
    require(stream is None or type(stream) is bool, "invalid stream flag")
    options = request.get("stream_options")
    require(options is None or stream is True, "stream_options requires stream=true")
    require(options is None or isinstance(options, dict) and
            set(options) <= {"include_usage", "include_obfuscation"} and
            all(type(value) is bool for value in options.values()),
            "invalid stream options")
    return (options or {}).get("include_usage", False)


def read_sse(response, *, sink=None, max_bytes=MAX_RESPONSE_BYTES,
             max_event_bytes=MAX_EVENT_BYTES, require_usage=True, preserve_tool_arguments=False):
    """Return only after successful terminal AND EOF; no partial tool callback."""
    state, _ = _read_stream(response, sink, max_bytes, max_event_bytes, require_usage)
    return state.result(require_usage, preserve_tool_arguments)


def _received_diagnostic(event):
    """Recognize a native ErrorJson envelope only in a captured prefix."""
    if not isinstance(event, dict) or "error" not in event:
        return False
    error = event["error"]
    require(set(event) == {"error"} and isinstance(error, dict) and
            set(error) == {"message", "type", "code", "param"}, "invalid Chat stream diagnostic")
    _text(error["message"], "missing error message")
    _text(error["type"], "missing error type", True)
    _text(error["code"], "missing error code", True)
    if error["param"] is not None:
        _text(error["param"], "invalid error param")
    return True


def _read_stream(response, sink, max_bytes, max_event_bytes, require_usage, *, prefix=False):
    require(type(require_usage) is bool, "require_usage must be boolean")
    require(type(max_bytes) is int and max_bytes > 0 and
            type(max_event_bytes) is int and max_event_bytes > 0,
            "byte limits must be positive integers")
    state, data, done = _Stream(), [], False
    event_size = 0
    first_line = True
    for raw in _sse_lines(response, max_bytes, max_event_bytes):
        event_size += len(raw)
        require(event_size <= max_event_bytes, "SSE event byte budget exceeded")
        if sink:
            sink(raw)
        if prefix and not raw.isascii():
            # Check comments and undispatched data too. Only the final line
            # can end mid-codepoint because all other lines contain CR or LF.
            try:
                codecs.utf_8_decode(raw, "strict", False)
            except UnicodeDecodeError as error:
                raise ProtocolError("invalid received SSE UTF-8") from error
        if prefix and not (done or state.diagnostic) and not raw.endswith((b"\r", b"\n")):
            break  # Only events already dispatched by a blank line are evidence.
        require(raw.endswith((b"\r", b"\n")), "incomplete SSE line")
        line = raw.removesuffix(b"\n").removesuffix(b"\r")
        if first_line:
            line = line.removeprefix(b"\xef\xbb\xbf")
            first_line = False
        if not line:
            if data:
                require(not done, "SSE event after DONE")
                payload = b"\n".join(data)
                if payload == b"[DONE]":
                    if not state.diagnostic:
                        require(state.finish is not None, "DONE before finish")
                        require(not require_usage or state.usage is not None,
                                "DONE before requested usage")
                    done = True
                else:
                    require(not state.diagnostic, "SSE event after Chat error")
                    event = _wire_event(payload)
                    if prefix and _received_diagnostic(event):
                        state.diagnostic = True
                    else:
                        state.feed(event)
            data, event_size = [], 0
        elif line.startswith(b":"):
            continue
        elif line.startswith(b"data:"):
            value = line[5:]
            data.append(value[1:] if value.startswith(b" ") else value)
        else:
            raise ProtocolError("unsupported SSE field")
    if done or state.diagnostic or not prefix:
        require((done or state.diagnostic) and not data, "missing DONE or incomplete SSE event at EOF")
    # DONE following a service error ends the transport, even if a choice
    # was still in progress. Compare only what the caller actually received.
    return state, done and not state.diagnostic


def _received_stream(raw, request, expected_id):
    if raw is None:
        return None
    require(isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= MAX_RESPONSE_BYTES
            and request.get("stream") is True, "expected captured Chat SSE bytes")
    state, done = _read_stream(io.BytesIO(raw), None, MAX_RESPONSE_BYTES, MAX_EVENT_BYTES,
                               stream_requires_usage(request), prefix=True)
    require(state.choices and state.identity[1] == request.get("model") and
            (expected_id is None or state.identity[0] == expected_id),
            "received Chat identity mismatch")
    count = request.get("n")
    count = 1 if count is None else count
    require(type(count) in (int, float, Decimal) and max(state.choices) < count <= 128
            and int(count) == count and
            (not (done or state.usage or state.moderation) or len(state.choices) == count),
            "received Chat choice mismatch")
    extensions = set().union(*(part.extended_names for part in state.choices.values()))
    if extensions:
        _check_stream_names(extensions, _tool_declarations(request)[-1])
    return state


def _check_received_stream(state, result):
    """Compare assembled fields because replay can change the delta boundaries."""
    if state is None:
        return
    mismatch = "stored Chat conflicts with received stream"
    require(state.identity == (result.id, result.model, result.created), mismatch)
    for name in ("service_tier", "usage", "moderation", "moderation_usage"):
        value = getattr(state, name)
        key = "q4t_moderation_usage" if name == "moderation_usage" else name
        require(value is None or same_json_value(value, getattr(result, key)), mismatch)
    choices = (result.choices if isinstance(result, MultiCompletion) else
               [dict(message=result.message, finish_reason=result.finish_reason,
                     logprobs=result.logprobs)])

    def starts(value, prefix):
        require(isinstance(value, str) and value.startswith(prefix), mismatch)

    def check_call(actual, seen):
        key = "input" if "input" in seen else "arguments"
        starts(actual.get(key), seen[key])
        if seen[key]:
            # Once the payload has begun, a different longer name is not safe.
            require(actual.get("name") == seen["name"], mismatch)
        else:
            starts(actual.get("name"), seen["name"])

    for index, part in state.choices.items():
        choice = choices[index]
        message = choice["message"]
        if part.finish is not None:
            finished = part.message()
            # A filtered GET has null content. SSE omits the content delta.
            if (part.finish == "content_filter" and finished["content"] == ""
                    and message["content"] is None):
                finished["content"] = None
            require(part.finish == choice["finish_reason"] and
                    same_json_value(finished, message) and
                    same_json_value(part.logprobs, choice["logprobs"]), mismatch)
            continue
        prior = part.message(partial=True)
        if prior["content"]:
            starts(message.get("content"), prior["content"])
        for name in ("reasoning", "reasoning_content", "refusal"):
            if name in prior:
                starts(message.get(name), prior[name])
        if "annotations" in prior:
            items = message.get("annotations")
            require(isinstance(items, list) and
                    same_json_value(prior["annotations"], items[:len(prior["annotations"])]), mismatch)
        for key, values in (part.logprobs or {}).items():
            if values is not None:
                items = (choice["logprobs"] or {}).get(key)
                require(isinstance(items, list) and same_json_value(values, items[:len(values)]), mismatch)
        if "audio" in prior:
            audio = message.get("audio")
            require(isinstance(audio, dict), mismatch)
            for key, value in prior["audio"].items():
                if key in ("data", "transcript"):
                    starts(audio.get(key), value)
                else:
                    require(same_json_value(value, audio.get(key)), mismatch)
        if "function_call" in prior:
            check_call(message.get("function_call") or {}, prior["function_call"])
        calls = message.get("tool_calls") or []
        for pos, call in enumerate(prior.get("tool_calls", [])):
            kind = call["type"]
            require(pos < len(calls) and calls[pos]["id"] == call["id"] and
                    calls[pos]["type"] == kind, mismatch)
            check_call(calls[pos][kind], call[kind])

    # The execution registry may contain names absent from the request.
    # A GET or a differently fragmented replay cannot erase the original split.
    _bind_stream_names(result, {i: part.extended_names for i, part in state.choices.items()})


class _ChunkInput(io.RawIOBase):
    """Expose a byte iterator as a bounded-read binary stream."""

    def __init__(self, chunks):
        super().__init__()
        self.chunks = iter(chunks)
        self.pending = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, buffer):
        if not buffer:
            return 0
        if not self.pending:
            for chunk in self.chunks:
                require(isinstance(chunk, bytes), "SSE transport must yield bytes")
                if chunk:
                    self.pending = memoryview(chunk)
                    break
            else:
                return 0
        count = min(len(buffer), len(self.pending))
        buffer[:count] = self.pending[:count]
        self.pending = self.pending[count:]
        return count


def read_sse_chunks(chunks, *, sink=None, max_bytes=MAX_RESPONSE_BYTES,
                    max_event_bytes=MAX_EVENT_BYTES, require_usage=True, preserve_tool_arguments=False):
    """Read an SDK byte iterator through the same Chat SSE and terminal checks."""
    with io.BufferedReader(_ChunkInput(chunks)) as response:
        return read_sse(response, sink=sink, max_bytes=max_bytes,
                        max_event_bytes=max_event_bytes, require_usage=require_usage,
                        preserve_tool_arguments=preserve_tool_arguments)


def read_json(response, *, sink=None, max_bytes=MAX_RESPONSE_BYTES, preserve_tool_arguments=False):
    require(type(max_bytes) is int and max_bytes > 0,
            "byte limit must be a positive integer")
    raw = response.read(max_bytes + 1)
    require(len(raw) <= max_bytes, "response byte budget exceeded")
    if sink:
        sink(raw)
    return _parsed_completion(_wire_event(raw), preserve_tool_arguments=preserve_tool_arguments)


def parse_completion(event, *, preserve_tool_arguments=False):
    """Validate one decoded Chat completion without a JSON round trip."""
    return _parsed_completion(_chat_numbers(event), preserve_tool_arguments=preserve_tool_arguments)


def _parsed_completion(event, *, preserve_tool_arguments):
    _envelope(event, "chat.completion")
    return _choices_completion(event["id"], event["model"], event["choices"],
                               event.get("usage"), event.get("moderation"),
                               event.get("q4t_moderation_usage"),
                               created=event.get("created"), service_tier=event.get("service_tier"),
                               metadata=event.get("metadata"),
                               preserve_tool_arguments=preserve_tool_arguments)


SCHEMA_INSTRUCTION = (
    "Return exactly one JSON object matching the following JSON Schema. "
    "Use its descriptions to interpret the fields and enum values. "
    "Do not include markdown fences.\n")


def with_json_schema(body, schema, *, name="answer"):
    """Opt in to schema semantics AND decoding, for text/media/final tool turns.

    Append to the last user message, preserving actual tool results. This is
    application prompt construction, not a server guarantee of factual truth.
    Tools may remain active; their successful terminal still gates execution.
    Decimal and integer schema values retain exact JSON spelling. No retries.
    """
    require(isinstance(body, dict) and "response_format" not in body,
            "response_format already set or invalid request")
    require(isinstance(schema, dict) and
            (schema.get("type") == "object" or isinstance(schema.get("$ref"), str)),
            "an object JSON Schema is required")
    require(isinstance(name, str) and 1 <= len(name) <= 64 and
            all(c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
                "0123456789_-" for c in name), "invalid schema name")
    try:
        encoded = dump_json(schema)
        require(len(encoded.encode("utf-8")) <= 2 * 1024 * 1024,
                "schema exceeds 2 MiB")
        checked = load_json(encoded, exact_numbers=True)
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as error:
        raise ProtocolError("invalid JSON schema: " + str(error)) from error
    tools = body.get("tools")
    require(tools is None or (isinstance(tools, list) and len(tools) <= 128),
            "tools must be an array with at most 128 declarations")
    for tool in tools or []:
        require(isinstance(tool, dict) and tool.get("type") in ("function", "custom"),
                "invalid tool definition")
        definition = tool.get(tool["type"])
        require(isinstance(definition, dict) and
                isinstance(definition.get("name"), str) and definition["name"],
                "tool definition requires name")
    require(body.get("parse_response") is not False,
            "schema requires parsed messages")
    messages = body.get("messages")
    require(isinstance(messages, list) and messages and
            all(isinstance(m, dict) for m in messages) and
            any(m.get("role") in ("system", "developer", "user", "assistant")
                for m in messages), "schema requires a valid message history")
    result = deepcopy(body)
    _project_saved_history(result["messages"])
    user = next((m for m in reversed(result["messages"])
                 if m.get("role") == "user"), None)
    instruction = SCHEMA_INSTRUCTION + encoded
    if user is None:
        result["messages"].insert(0, dict(role="system", content=instruction))
    elif isinstance(user.get("content"), str):
        user["content"] += "\n\n" + instruction
    else:
        require(isinstance(user.get("content"), list), "invalid user content")
        user["content"].append(dict(type="text", text=instruction))
    result["response_format"] = dict(type="json_schema", json_schema=dict(
        name=name, strict=True, schema=checked))
    return result


def _omit_empty_legacy_calls(message):
    """Drop only an unused modern list on a private legacy history copy."""
    if (isinstance(message.get("function_call"), dict) and
            message.get("tool_calls") == []):
        del message["tool_calls"]


def _assistant_reference(message):
    """Project a validated assistant copy, leaving the original receipt intact."""
    # Older moderation and Evals readers stop at their preferred key, even
    # when null. Keep the active spelling and leave conflicts visible.
    if isinstance(message.get("reasoning"), str) and message.get("reasoning_content") is None:
        message.pop("reasoning_content", None)
    elif isinstance(message.get("reasoning_content"), str) and message.get("reasoning") is None:
        message.pop("reasoning", None)
    if message.get("tool_calls") is None:
        message.pop("tool_calls", None)
    _omit_empty_legacy_calls(message)
    if message.get("audio") is not None:
        message["audio"] = {"id": message["audio"]["id"]}
    return message


def _check_saved_history(history, *, stored_input=False):
    """Validate without losing fields that distinguish a saved request."""
    for message in history:
        if not isinstance(message, dict):
            continue
        if message.get("annotations") is not None:
            require(message.get("role") == "assistant", "citations require an assistant")
            _annotations(message["annotations"], message.get("content"),
                         limit=_MAX_HISTORY_CITATIONS)
        if message.get("role") != "assistant":
            continue
        audio = message.get("audio")
        if audio is not None:
            if isinstance(audio, dict) and set(audio) == {"id"}:
                _audio_identity("id", audio["id"])
            else:
                require(not stored_input, "invalid stored audio reference")
                # Never turn a partial/corrupt response into a usable reference.
                _audio_message(audio)


def _project_saved_history(history):
    """Normalize a private copy of prior replies or already projected inputs."""
    _check_saved_history(history)
    return _project_assistants(history)


def _project_assistants(history):
    for message in history:
        if isinstance(message, dict) and message.get("role") == "assistant":
            _assistant_reference(message)
    return history


def _stored_image(image, *, frame=False):
    result = {"url": image} if isinstance(image, str) else image
    details = ("auto",) if frame else ("auto", "low", "high", "original")
    require(isinstance(result, dict) and set(result) <= {"url", "detail"}
            and result.get("detail", "auto") in details, "invalid stored image")
    url = _text(result.get("url"), "invalid stored image URL", True)
    # Standalone images use ParseImageInputSource. Frame URLs go directly
    # to DecodeMediaUrl, which only accepts inline frames.
    if url.startswith(("http://", "https://")):
        authority = re.match(r"https?://([^/?#]+)", url)
        require(not frame and len(url.encode()) <= 8192 and authority and
                "@" not in authority[1] and not re.search(r"[\x00-\x20\x7f\\]", url),
                "invalid stored remote image")
        return result
    if url.startswith("data:"):
        header = re.match(r"data:image/(png|jpeg|gif|webp);base64,", url)
        require(header and (not frame or header[1] != "webp") and header.end() < len(url),
                "invalid stored image data URI")
        canonical_media_size(url[header.end():])
        return result
    canonical_media_size(url)
    for prefix, mime in (("iVBORw0KGgo", "png"), ("/9j/", "jpeg"),
                         ("R0lGOD", "gif"), ("UklGR", "webp")):
        if url.startswith(prefix):
            require(not frame or mime != "webp", "invalid stored video frame format")
            return dict(result, url=f"data:image/{mime};base64,{url}")
    return result


def video_frame_seconds(value):
    """Check the original range, then use the native frame clock for ordering."""
    require(type(value) in (int, float, Decimal) and
            (not isinstance(value, Decimal) or value.is_finite()) and
            0 <= value <= 86400, "invalid video timestamp")
    seconds = float(value)
    require(seconds != 0 or value == 0, "video timestamp underflows to zero")
    return seconds


def _cache_breakpoint(part):
    if "prompt_cache_breakpoint" not in part:
        return
    marker = part["prompt_cache_breakpoint"]
    # The native cache planner infers a missing type for text only.
    require(("type" in part or "text" in part) and
            isinstance(marker, dict) and marker.get("mode") == "explicit" and
            marker.keys() <= {"mode", "ttl"} and marker.get("ttl", "30m") in ("30m", "12h"),
            "invalid cache breakpoint")


_MEDIA_BASE64 = re.compile(r"[A-Za-z0-9+/]*={0,2}")


def canonical_media_size(data, start=0):
    # Standard alphabet, final padding only, and zero unused bits. Avoid
    # materializing another decoded copy of an entire media attachment.
    length = len(data) - start
    require(length > 0 and length % 4 == 0 and _MEDIA_BASE64.fullmatch(data, start),
            "invalid stored media base64")
    size = length // 4 * 3
    if data.endswith("=="):
        require(data[-3] in "AQgw", "invalid stored media padding")
        return size - 2
    if data.endswith("="):
        require(data[-2] in "AEIMQUYcgkosw048", "invalid stored media padding")
        return size - 1
    return size


def _media_header(data, offset, count, start=0):
    # Only decode the quanta covering this header, including inside data URIs.
    first, skip = divmod(offset, 3)
    end = (offset + count + 2) // 3
    return base64.b64decode(data[start+first*4:start+end*4], validate=True)[skip:skip+count]


def _audio_little(value):
    return int.from_bytes(value, "little")


def matches_audio_container(data, size, fmt):
    """Mirror audio_detail::Detect and WaveTag in src/server/file_audio.cpp."""
    if fmt not in ("wav", "mp3") or size < 12:
        return False
    header = _media_header(data, 0, 12)
    if fmt == "mp3":
        # ID3 may precede AAC or FLAC too. Skip metadata without decoding it.
        offset = tags = 0
        while header.startswith(b"ID3"):
            tags += 1
            version, revision, flags = header[3:6]
            if (tags > 4096 or not 2 <= version <= 4 or revision == 255
                    or flags & (0xff >> version)):
                return False
            length = 0
            for byte in header[6:10]:
                if byte & 0x80:
                    return False
                length = (length << 7) | byte
            offset += 10 + length
            if version == 4 and flags & 0x10:
                if offset + 10 > size or _media_header(data, offset, 10) != b"3DI" + header[3:10]:
                    return False
                offset += 10
            if offset + 12 > size:
                return False
            header = _media_header(data, offset, 12)
        return (header[4:8] != b"ftyp" and header[0] == 0xff and header[1] & 0xe0 == 0xe0
                and header[1] & 0xf6 != 0xf0 and header[1] & 0x06 != 0)
    if (header[:4] != b"RIFF" or header[8:] != b"WAVE"
            or _audio_little(header[4:8]) != size - 8):
        return False
    offset, tag, chunks, samples = 12, 0, 0, False
    while offset < size:
        chunks += 1
        if chunks > 4096 or size - offset < 8:
            return False
        head = _media_header(data, offset, 8)
        length = _audio_little(head[4:])
        offset += 8
        padded = length + (length & 1)
        if padded > size - offset:
            return False
        if head[:4] == b"fmt ":
            if tag or length < 16:
                return False
            fields = _media_header(data, offset, min(40, length))
            tag = _audio_little(fields[:2])
            if tag == 0xfffe:
                if (length < 40 or _audio_little(fields[16:18]) < 22
                        or fields[26:40] != bytes.fromhex("000000001000800000aa00389b71")):
                    return False
                tag = _audio_little(fields[24:26])
        elif head[:4] == b"data":
            if samples or not length:
                return False
            samples = True
        offset += padded
    return samples and tag != 0


def _quicktime_file(data, start, size, prefix):
    # FileDocument classification gives video containers priority over
    # a PDF filename or MIME hint. Match file_video_container.h.
    if prefix[4:8] == b"ftyp":
        at = 16 if int.from_bytes(prefix[:4], "big") == 1 else 8
        return size >= at + 4 and prefix[at:at+4] not in (
            b"avif", b"avis", b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1")
    offset = 0
    movie = media = False
    for _ in range(65536):
        if size - offset < 8:
            return False
        head = _media_header(data, offset, 16, start)
        length = int.from_bytes(head[:4], "big")
        header = 16 if length == 1 else 8
        if length == 1:
            length = int.from_bytes(head[8:16], "big")
        elif not length:
            length = size - offset
        if not header <= length <= size - offset or head[4:8] == b"ftyp":
            return False
        movie |= head[4:8] == b"moov" and length >= header + 8
        media |= head[4:8] == b"mdat" and length > header
        offset += length
        if offset == size:
            return movie and media
    return False


def chat_file_size(value):
    """Check a Chat file source before extraction. Stored IDs need server I/O."""
    require(isinstance(value, dict), "invalid stored file object")
    require(value.keys() <= {"file_data", "file_id", "filename"} and
            ("file_id" in value) != ("file_data" in value), "expected one stored file source")
    if "filename" in value:
        name = _text(value["filename"], "invalid stored filename", True)
        require(len(name.encode()) <= 1024 and not re.search(r"[\x00-\x1f\x7f]", name),
                "invalid stored filename")
    if "file_id" in value:
        require(isinstance(value["file_id"], str) and
                re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value["file_id"]), "invalid stored file ID")
        return 0
    data = value["file_data"]
    require(isinstance(data, str), "invalid stored file data")
    start, mime = 0, ""
    if data.startswith("data:"):
        comma = data.find(",", 5, 321)
        require(comma >= 0, "invalid stored file URI")
        header = re.fullmatch(r"([a-z0-9+.-]+/[a-z0-9+.-]+)(?:;charset=utf-8)?;base64",
                              data[5:comma], re.ASCII | re.IGNORECASE)
        require(header and len(header[1]) <= 255, "invalid stored file media type")
        start, mime = comma + 1, header[1].lower()
    size = canonical_media_size(data, start)
    prefix = _media_header(data, 0, 20, start)
    if prefix.startswith(b"%PDF-"):
        return size
    name = value.get("filename", "").lower()
    require((mime == "application/pdf" or name.endswith(".pdf"))
            and not mime.startswith("video/")
            and not name.endswith((".mp4", ".m4v", ".mov", ".webm", ".mkv"))
            and not prefix.startswith((b"PK\x03\x04", b"PK\x05\x06", b"{\\rtf",
                                       b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"\x1a\x45\xdf\xa3"))
            and not _quicktime_file(data, start, size, prefix),
            "Chat file input requires a PDF")
    return size


def _stored_content(row):
    """Reverse PublicStoredMessage only after checking the visible projection."""
    parts = row.pop("content_parts")
    source = row.pop("original_content_parts", parts)
    if source is None:
        require(parts is None and (isinstance(row["content"], str) or
                row["content"] is None and row["role"] in ("assistant", "function")),
                "missing stored message content")
        return 0, 0, 0
    audio_parts = visual_items = file_sources = 0
    require(isinstance(source, list) and source, "invalid stored parts")
    projected, texts, refusals = [], [], []
    for part in source:
        require(isinstance(part, dict), "invalid stored content part")
        kind = part.get("type")
        require("type" not in part or isinstance(kind, str), "invalid stored part type")
        _cache_breakpoint(part)
        if kind == "refusal":
            require(row["role"] == "assistant" and set(part) == {"type", "refusal"},
                    "invalid stored refusal")
            refusals.append(_text(part["refusal"], "invalid stored refusal"))
        elif "text" in part:
            require(kind in (None, "text") and set(part) <= {"type", "text", "prompt_cache_breakpoint"},
                    "invalid stored text part")
            texts.append(_text(part["text"], "invalid stored text"))
            projected.append(dict(part, type="text"))
        else:
            require(row["role"] == "user", "media requires a user message")
            allowed = {"type", "prompt_cache_breakpoint"}
            # Count the source before projecting one video to many images.
            if "video_frames" in part or "image_url" in part:
                visual_items += 1
            if kind in ("image_url", "file"):
                file_sources += 1
            if "video_frames" in part:
                frames = part["video_frames"]
                require(kind in (None, "video_frames") and isinstance(frames, list)
                        and 2 <= len(frames) <= 32 and part.get("detail", "auto") in ("auto", "low", "high")
                        and set(part) <= allowed | {"video_frames", "video_timestamps", "detail"},
                        "invalid stored frames")
                if "video_timestamps" in part:
                    times = part["video_timestamps"]
                    require(isinstance(times, list) and len(times) == len(frames), "invalid frame count")
                    previous = -1
                    for t in times:
                        current = video_frame_seconds(t)
                        require(current > previous, "invalid stored frame timestamp")
                        previous = current
                projected.extend(dict(type="image_url", image_url=_stored_image(frame, frame=True))
                                 for frame in frames)
                if "prompt_cache_breakpoint" in part:
                    projected[-1]["prompt_cache_breakpoint"] = part["prompt_cache_breakpoint"]
            elif "image_url" in part:
                require(kind in (None, "image_url") and set(part) <= allowed | {"image_url"},
                        "invalid stored image part")
                projected.append(dict(part, type="image_url", image_url=_stored_image(part["image_url"])))
            else:
                require(kind in ("file", "input_audio") and isinstance(part.get(kind), dict)
                        and set(part) <= allowed | {kind},
                        "invalid stored media part")
                if kind == "file":
                    chat_file_size(part[kind])
                else:
                    audio = part[kind]
                    require(set(audio) == {"format", "data"} and audio["format"] in ("wav", "mp3"),
                            "invalid stored audio format")
                    data = _text(audio["data"], "missing stored audio data", True)
                    size = canonical_media_size(data)
                    require(matches_audio_container(data, size, audio["format"]),
                            "stored audio container and format differ")
                    audio_parts += 1
                projected.append(part)
    require(same_json_value(parts, projected or None) and
            row["content"] == ("".join(texts) if texts else None),
            "stored content projection mismatch")
    if refusals:
        require(isinstance(row.get("refusal"), str), "missing stored refusal")
        # A distinct top-level explanation coexists with the original parts.
        if row["refusal"] == "".join(refusals):
            del row["refusal"]
    row["content"] = source
    return audio_parts, visual_items, file_sources


def _stored_call_id(call):
    require(isinstance(call, dict), "invalid stored tool call")
    identified = "id" in call
    kind = call.get("type", None if identified else "function")
    if kind == "custom":
        payload = call.get(kind)
        require(set(call) == {"type", "id", "custom"} and isinstance(payload, dict)
                and set(payload) == {"name", "input"}, "invalid stored custom call")
        _tool_name(payload["name"], kind)
        _text(payload["input"], "invalid stored custom input")
    else:
        require(kind == "function" and (not identified or "function" in call),
                "invalid stored function call")
        if "function" in call:
            payload = call["function"]
            require(set(call) <= {"id", "type", "function"} and isinstance(payload, dict)
                    and set(payload) == {"name", "arguments"}, "invalid stored function")
        else:
            require(set(call) <= {"name", "arguments", "type"}, "invalid flat function")
            payload = call
        _tool_name(payload.get("name"), kind)
        args = payload.get("arguments")
        if not isinstance(args, dict):
            # Rejected API arguments are historical data. Never prepare a tool here.
            if identified:
                _argument_text(args)
            else:
                _arguments(args)
    return _tool_id(call["id"]) if identified else None


def _check_stored_turns(messages):
    pending = legacy = None
    for msg in messages:
        role = msg["role"]
        if legacy is not None:
            require(role == "function" and msg.get("name") == legacy,
                    "missing or mismatched legacy result")
            pending, legacy = set(), None
            continue
        if role == "tool":
            if pending is None:
                require("tool_call_id" not in msg, "orphan stored result")
            else:
                key = _tool_id(msg.get("tool_call_id"))
                require(key in pending, "unexpected stored tool result")
                pending.remove(key)
            continue
        require(not pending and role != "function", "incomplete stored tool batch")
        pending = None
        if role != "assistant":
            continue
        calls = msg.get("tool_calls")
        require(calls is None or isinstance(calls, list) and len(calls) <= MAX_TOOL_CALLS,
                "invalid stored call list")
        fn = msg.get("function_call")
        if fn is not None:
            require(not calls and isinstance(fn, dict) and set(fn) == {"name", "arguments"},
                    "invalid stored legacy call")
            legacy = _tool_name(fn["name"], "legacy")
            _argument_text(fn["arguments"])
        elif calls:
            ids = {_stored_call_id(call) for call in calls}
            if ids != {None}:
                require(None not in ids and len(ids) == len(calls), "mixed or repeated stored IDs")
                pending = ids
    require(not pending and legacy is None, "missing stored tool results")


def _check_stored_id(completion_id):
    require(isinstance(completion_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", completion_id),
            "invalid stored completion ID")


def _check_creation_receipt(body, key, capabilities, completion_id):
    require(isinstance(body, dict) and body.get("store") is True and
            "q4t_replay_only" not in body, "expected the original stored Chat request")
    require(type(key) is str and 1 <= len(key) <= 255 and "," not in key and
            all(33 <= ord(c) <= 126 for c in key), "invalid Chat creation key")
    caps = validate_capabilities(capabilities, body.get("model"))
    state = caps.get("application_state")
    receipt = state.get("stored_chat_creation_receipt") if isinstance(state, dict) else None
    require(isinstance(receipt, dict) and receipt.get("header") == "Idempotency-Key" and
            receipt.get("requires_store") is True and receipt.get("claim_before_preparation") is True and
            receipt.get("lookup_field") == "q4t_replay_only" and receipt.get("lookup_value") is True and
            receipt.get("replay") == "stored_completion" and receipt.get("stream") == "reconstructed_deltas" and
            receipt.get("missing_receipt") == "stored_write_outcome_unknown",
            "stored Chat creation receipt unavailable")
    if completion_id is not None:
        _check_stored_id(completion_id)
        require(body.get("request_id", completion_id) == completion_id,
                "stored Chat request ID mismatch")


def _check_history_count(expected_count):
    require(expected_count is None or type(expected_count) is int and 1 <= expected_count <= 4096,
            "invalid expected message count")


def _check_history_options(page_size, expected_count, shrink_on_pressure):
    _check_history_count(expected_count)
    require(type(page_size) is int and 1 <= page_size <= 100, "invalid page size")
    require(type(shrink_on_pressure) is bool, "shrink_on_pressure must be boolean")


def _stored_turn_inputs(request, count, expected_history_id=None):
    """Pin the caller's inputs before the first callback, matching the stored projection."""
    require(isinstance(request, dict), "expected the original stored Chat request")
    if "prompt" in request:
        require("messages" not in request and isinstance(request["prompt"], str),
                "invalid stored Chat prompt")
        source = [{"role": "user", "content": request["prompt"]}]
    elif "messages" in request:
        source = request["messages"]
    else:
        # A fresh detail and all its pages can belong to a replacement
        # created under the same completion ID before our first GET.
        require(expected_history_id is not None, "stored Chat needs original input or history ID")
        return None
    require(isinstance(source, list) and 1 <= len(source) <= 4096 and
            (count is None or len(source) == count), "invalid stored Chat input count")
    # Use the same bounded, lossless JSON representation as a submitted request.
    messages = load_json(dump_json(source), exact_numbers=True)
    for msg in messages:
        require(isinstance(msg, dict), "invalid stored Chat input")
        if msg.get("name") is None:
            msg.pop("name", None)
        # Storage writes null for permitted omissions. Check the original
        # presence first, while a missing legacy result is distinguishable.
        if "content" not in msg:
            calls = msg.get("tool_calls")
            require(msg.get("role") == "assistant" and (
                isinstance(calls, list) and calls or
                isinstance(msg.get("function_call"), dict) or
                isinstance(msg.get("refusal"), str) or isinstance(msg.get("audio"), dict)),
                "missing stored Chat input content")
            msg["content"] = None
        content = msg["content"]
        require(content is not None or msg.get("role") in ("assistant", "function"),
                "unexpected null stored Chat input content")
        if msg.get("role") == "assistant" and isinstance(content, list):
            parts = [v["refusal"] for v in content if isinstance(v, dict) and
                     v.get("type") == "refusal" and isinstance(v.get("refusal"), str)]
            # PublicStoredMessage synthesizes this field from refusal parts.
            if parts and msg.get("refusal") in (None, "".join(parts)):
                msg.pop("refusal", None)
    _check_saved_history(messages, stored_input=True)
    return messages


def _valid_history_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _history_header(headers, required):
    name = "x-q4t-chat-history"
    values = headers.get_list(name) if hasattr(headers, "get_list") else headers.get_all(name, [])
    require((not values and not required) or (len(values) == 1 and _valid_history_id(values[0])),
            "missing or invalid stored Chat history ID")
    return values[0] if values else None


class _StoredMessages:
    def __init__(self, completion_id, expected_count, *, require_history_id=False,
                 expected_history_id=None):
        _check_stored_id(completion_id)
        require(type(require_history_id) is bool, "require_history_id must be boolean")
        require(expected_history_id is None or _valid_history_id(expected_history_id),
                "invalid expected stored Chat history ID")
        self.expected_history_id = expected_history_id
        self.require_history_id = require_history_id or expected_history_id is not None
        self.history_id = expected_history_id
        _check_history_count(expected_count)
        self.completion_id = completion_id
        self.expected = expected_count
        self.messages = []
        self.audio_parts = 0
        self.visual_items = 0
        self.file_sources = 0
        self.more = True
        self.after = None

    def bind_page(self, headers):
        """A reused completion ID can have the very same message cursors."""
        current = _history_header(headers, self.require_history_id)
        require((self.after is None and self.expected_history_id is None) or current == self.history_id,
                "stored Chat history changed")
        self.history_id = current

    def reduced_limit(self, limit, status, headers, body):
        """Only a complete, unambiguous page reservation refusal can shrink a GET."""
        available = limit if self.expected is None else min(limit, self.expected - len(self.messages))
        if available <= 1 or status != 503 or headers is None or not body:
            return None
        # Standard-library HTTPMessage and the SDK's HTTPX headers both
        # preserve repeated fields. Never short-circuit a requested delay.
        values = getattr(headers, "get_list", None) or (lambda key: headers.get_all(key, []))
        media = values("content-type")
        if (len(media) != 1 or "," in media[0] or
                media[0].partition(";")[0].strip().lower() != "application/json" or
                any(values(key) for key in ("content-range", "retry-after", "retry-after-ms")) or
                [v.strip().lower() for v in values("x-should-retry")] not in ([], ["true"])):
            return None
        # _open truncates diagnostic bodies and replaces malformed UTF-8.
        if isinstance(body, str):
            if "\ufffd" in body:
                return None
            body = body.encode()
        if len(body) >= 65536 or not deadline_http.complete_body_length(headers, len(body)):
            return None
        try:
            result = load_json(body)
        except ProtocolError:
            return None
        error = result.get("error") if isinstance(result, dict) else None
        if not isinstance(error, dict) or error.get("code") != "chat_page_memory_exhausted":
            return None
        # Keep this smaller size on subsequent pages. At most five reductions
        # for the entire traversal, even with the initial 100-message page.
        return min(16, available // 2)

    def add(self, page, limit=100):
        require(self.more and isinstance(page, dict) and page.get("object") == "list"
                and set(page) == {"object", "data", "first_id", "last_id", "has_more"}
                and type(page["has_more"]) is bool, "invalid stored Chat page")
        rows = page["data"]
        require(isinstance(rows, list) and 1 <= len(rows) <= limit and
                len(self.messages) + len(rows) <= (self.expected or 4096) and
                all(isinstance(r, dict) for r in rows) and
                (page["first_id"], page["last_id"]) == (rows[0].get("id"), rows[-1].get("id")),
                "inconsistent stored Chat page")
        for row in rows:
            key = f"{self.completion_id}:{len(self.messages)}".encode()
            require(row.get("id") == "chatmsg_" + hashlib.sha256(key).hexdigest(),
                    "wrong stored Chat completion or position")
            require({"role", "content", "content_parts"} <= row.keys() and row.keys() <= {
                "id", "role", "name", "content", "content_parts", "original_content_parts",
                "audio", "refusal", "annotations", "reasoning", "reasoning_content",
                "tool_calls", "function_call", "tool_call_id"}, "unexpected stored message fields")
            role = row["role"]
            require(role in ("system", "developer", "user", "assistant", "tool", "function")
                    and (role == "tool" or "tool_call_id" not in row)
                    and ("original_content_parts" not in row or row["original_content_parts"] is not None)
                    and (role == "assistant" or not {"tool_calls", "function_call", "refusal",
                                                    "reasoning", "reasoning_content"}.intersection(row)),
                    "invalid stored message role or parts")
            msg = deepcopy(row)
            del msg["id"]
            if msg.get("name") is None:
                msg.pop("name", None)
            else:
                name = _text(msg["name"], "invalid stored name")
                require(len(name.encode()) <= 4096, "stored name exceeds byte limit")
            for key in ("reasoning", "reasoning_content", "refusal"):
                if msg.get(key) is not None:
                    _text(msg[key], "invalid stored assistant text")
            require(msg.get("reasoning") is None or msg.get("reasoning_content") is None
                    or msg["reasoning"] == msg["reasoning_content"], "conflicting stored reasoning")
            if msg.get("audio") is not None:
                require(role == "assistant" and isinstance(msg["audio"], dict)
                        and set(msg["audio"]) == {"id"}, "invalid stored audio reference")
            if role == "function":
                require(row["content_parts"] is None and "original_content_parts" not in row
                        and "audio" not in row and "annotations" not in row, "invalid stored legacy result")
            audio, visual, files = _stored_content(msg)
            self.audio_parts += audio
            self.visual_items += visual
            self.file_sources += files
            require(self.file_sources <= 32, "too many stored file sources")
            require(self.audio_parts <= 8, "too many stored audio parts")
            require(self.visual_items <= 8, "too many stored visual items")
            _check_saved_history([msg], stored_input=True)
            self.messages.append(msg)
        self.more, self.after = page["has_more"], page["last_id"]
        require(not self.more or len(self.messages) < (self.expected or 4096), "unexpected next page")

    def finish(self, inputs=None):
        require(not self.more and (self.expected is None or len(self.messages) == self.expected),
                "incomplete stored Chat history")
        _check_stored_turns(self.messages)
        # Compare the reversible storage projection first. Preparing a new
        # turn can erase nulls and empty legacy call lists.
        require(inputs is None or same_json_value(inputs, self.messages), "stored Chat input mismatch")
        return _project_assistants(self.messages)


def _snapshot_stored_page(page):
    # Materialize lazy collections once, before measuring and restoring the
    # same page. A JSON round trip could change Decimal frame timestamps.
    nodes = 0

    def freeze(value, depth):
        nonlocal nodes
        nodes += 1
        require(depth <= 64 and nodes <= _MAX_REQUEST_VALUES, "JSON complexity limit")
        if isinstance(value, list):
            return [freeze(item, depth + 1) for item in value]
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                require(isinstance(key, str) and key not in result,
                        "expected unique JSON text keys")
                # As in dump_json, both the key and its value count.
                name = freeze(key, depth + 1)
                result[name] = freeze(child, depth + 1)
            return result
        return value

    try:
        return freeze(page, 0)
    except ProtocolError:
        raise
    except (ValueError, RecursionError, OverflowError) as error:
        # Lazy page reads used to run inside dump_json.
        raise ProtocolError("invalid JSON: " + str(error)) from error


def restore_stored_messages(completion_id, pages, *, expected_count=None):
    """Restore complete ascending q4t input pages. Never append or execute the generated reply."""
    history = _StoredMessages(completion_id, expected_count)
    remaining = MAX_RESPONSE_BYTES
    for page in pages:
        require(remaining > 0, "stored Chat history exceeds byte limit")
        snapshot = _snapshot_stored_page(page)
        remaining -= len(dump_json(snapshot, max_bytes=remaining).encode())
        history.add(snapshot)
    return history.finish()


def make_request(messages, tools, *, model="qwen3.8-flash-next", stream=True,
                 thinking=False, max_tokens=512, timeout_ms=DEFAULT_REQUEST_TIMEOUT_MS,
                 session_id=None, reasoning_field=None, include_reasoning=None,
                 thinking_token_budget=None, stop=None, json_schema=None,
                 schema_name="answer", moderation=None, include_usage=True, parse_response=True):
    require(isinstance(messages, list) and messages, "messages are required")
    require(isinstance(tools, list), "tools must be a list")
    require(type(stream) is bool and type(thinking) is bool and
            type(include_usage) is bool, "invalid mode")
    require(type(max_tokens) is int and 1 <= max_tokens <= 2147483647,
            "invalid output budget")
    timeout_ms = request_timeout_ms(timeout_ms)
    history = _project_saved_history(deepcopy(messages))
    body = dict(model=model, messages=history, tools=deepcopy(tools),
                parse_response=parse_response, temperature=0, top_p=1, n=1,
                stream=stream, max_tokens=max_tokens, tool_choice="auto",
                parallel_tool_calls=True, request_timeout_ms=timeout_ms,
                request_id="agent-" + secrets.token_hex(16),
                cancel_token=secrets.token_hex(32), chat_template_kwargs=dict(
                    enable_thinking=thinking, preserve_thinking=True,
                    reasoning_effort="low"))
    if parse_response is False:
        del body["tool_choice"], body["parallel_tool_calls"]
    if moderation is not None:
        require(isinstance(moderation, dict), "moderation must be an object")
        body["moderation"] = deepcopy(moderation)
    if stream:
        body["stream_options"] = dict(include_usage=include_usage)
    if reasoning_field is not None:
        require(reasoning_field in ("reasoning_content", "reasoning"),
                "invalid reasoning field")
        body["reasoning_field"] = reasoning_field
    if include_reasoning is not None:
        require(type(include_reasoning) is bool, "invalid include_reasoning")
        body["include_reasoning"] = include_reasoning
    if thinking_token_budget is not None:
        require(type(thinking_token_budget) is int and
                0 <= thinking_token_budget <= 2147483647,
                "invalid thinking token budget")
        body["thinking_token_budget"] = thinking_token_budget
    if stop is not None:
        require(isinstance(stop, (str, list)), "invalid stop type")
        stops = [stop] if isinstance(stop, str) else stop
        require(len(stops) <= 4, "stop allows at most 4 strings")
        for item in stops:
            require(isinstance(item, str), "invalid stop entry")
            try:
                length = len(item.encode("utf-8", errors="strict"))
            except UnicodeError as exc:
                raise ProtocolError("stop must be valid UTF-8") from exc
            require(1 <= length <= 256, "invalid stop byte length")
        body["stop"] = deepcopy(stop)
    if session_id is not None:
        require(isinstance(session_id, str) and len(session_id) == 64 and
                all(c in "0123456789abcdef" for c in session_id),
                "invalid session capability")
        body["session_id"] = session_id
    _check_chat_mode(body, require_input=True)
    return (with_json_schema(body, json_schema, name=schema_name)
            if json_schema is not None else body)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_model_id(value):
    name = _text(value, "invalid model identifier", nonempty=True)
    require(len(name.encode("utf-8")) <= 256 and
            not re.search(r"[\x00-\x20\x7f]", name), "invalid model identifier")
    return name


def _control_body(reader, limit, label):
    raw = reader.read(limit + 1)
    require(len(raw) <= limit, f"oversized {label} response")
    # Offline capability files have no HTTP headers. Injected HTTP readers
    # may expose a complete JSON value even when the framing is inconsistent.
    headers = getattr(reader, "headers", None)
    if headers is not None:
        require(deadline_http.complete_body_length(headers, len(raw)),
                f"inconsistent {label} response length")
    return raw


def read_capabilities(reader, model, *, protocol_sha256=None, template_sha256=None):
    raw = _control_body(reader, MAX_CAPABILITY_BYTES, "capability")
    result = validate_capabilities(load_json(raw), model,
        protocol_sha256=protocol_sha256, template_sha256=template_sha256)
    if len(raw) > 65536:
        # Preserve the original limit for the rest of the capability document.
        aliases = result.get("model_aliases")
        require(aliases and len(raw) <= 65536 + len(dump_json(
            {"model_aliases": aliases}).encode("utf-8")), "oversized capability response")
    return result


def validate_capabilities(value, model, *, protocol_sha256=None,
                          template_sha256=None):
    """Validate the features this client needs; this is not release approval."""
    require(isinstance(value, dict) and
            value.get("object") == "q4t.capabilities" and
            type(value.get("schema_version")) is int and
            value["schema_version"] == 1, "unsupported capability document")
    served = validate_model_id(value.get("model"))
    aliases = value.get("model_aliases", [])
    require(isinstance(aliases, list) and len(aliases) <= 32, "invalid model aliases")
    names = {served}
    for alias in aliases:
        require(validate_model_id(alias) not in names, "duplicate model alias")
        names.add(alias)
    require(validate_model_id(model) in names, "capability model mismatch")
    chat, tools, template = (value.get(key) for key in
                             ("chat", "tools", "template"))
    require(all(isinstance(item, dict) for item in (chat, tools, template)),
            "missing capability sections")
    for key in ("messages", "reasoning_content", "tool_calls", "stream",
                "stream_include_usage"):
        require(chat.get(key) is True, "required chat capability: " + key)
    require(tools.get("type") == "function" and
            tools.get("execution") == "client" and
            isinstance(tools.get("tool_choice"), list) and
            all(isinstance(item, str) for item in tools["tool_choice"]) and
            "auto" in tools["tool_choice"] and
            isinstance(tools.get("parallel_tool_calls"), list) and
            all(type(item) is bool for item in tools["parallel_tool_calls"]) and
            any(item is True for item in tools["parallel_tool_calls"]),
            "incompatible tool protocol")
    require(isinstance(template.get("id"), str) and template["id"],
            "missing template identity")
    if template.get("message_profile") == "qwen3.8-openai-v4":
        refusal = chat.get("refusal_output")
        require(isinstance(refusal, dict) and refusal.get("profile") == "q4t-refusal-v1"
                and refusal.get("chat_json") is True and refusal.get("chat_sse") is True,
                "incompatible refusal capability")
    for section, keys in ((value, ("protocol_source_sha256",)), (template,
            ("reference_sha256", "renderer_source_sha256",
             "tool_history_source_sha256", "fixture_sha256"))):
        for key in keys:
            text = section.get(key)
            require(isinstance(text, str) and len(text) == 64 and
                    all(c in "0123456789abcdef" for c in text),
                    "invalid capability identity: " + key)
    require(protocol_sha256 is None or
            value["protocol_source_sha256"] == protocol_sha256,
            "protocol source identity mismatch")
    require(template_sha256 is None or
            template["reference_sha256"] == template_sha256,
            "native template reference mismatch")
    return deepcopy(value)


def _audio_preflight(result, parts):
    required = {"object", "profile", "status", "input", "output", "audio",
                "checks", "execution_guaranteed"}
    require(required <= result.keys() <= required | {"model", "protocol_source_sha256", "requested_model"}
            and result["status"] == "requires_audio_preparation"
            and result["execution_guaranteed"] is False, "invalid audio preflight")
    source, output, audio = result["input"], result["output"], result["audio"]
    require(isinstance(source, dict) and source.keys() == {"tokens", "mode", "capacity"}
            and source["tokens"] is None and source["mode"] == "context_upper_bound"
            and type(source["capacity"]) is int and source["capacity"] > 0,
            "invalid pre-transcription input bound")
    require(isinstance(audio, dict) and audio.keys() == {"parts", "transcribed"}
            and type(audio["parts"]) is int and 1 <= parts == audio["parts"] <= 8
            and audio["transcribed"] is False, "preflight audio parts mismatch")
    limits = {"reserved_tokens": 1, "auxiliary_tokens": 0, "preparation_tokens": 1}
    require(isinstance(output, dict) and output.keys() == limits.keys()
            and all(type(output[k]) is int and output[k] >= v for k, v in limits.items()),
            "invalid pre-transcription output bound")
    checked = {"input", "file_inputs", "container_headers"}
    pending = {"audio_decoded", "media", "web_search", "template", "tokenizer",
               "budget", "request_registered", "gpu_executed"}
    checks = result["checks"]
    require(isinstance(checks, dict) and checks.keys() == checked | pending
            and all(checks[k] is (k in checked) for k in checks), "invalid audio preflight checks")


def _complete_response(response, media_type):
    """A complete-looking JSON or SSE body cannot override partial headers."""
    headers = response.headers
    types = headers.get_all("Content-Type", [])
    # Some proxies combine repeated fields into one comma-separated value.
    return ("Content-Range" not in headers and len(types) == 1 and
            "," not in types[0] and headers.get_content_type() == media_type)


def _pin_receipt(body):
    # Callers may reuse the request from a capture callback.
    body = dict(body)
    for key in ("moderation", "tools", "functions", "tool_choice", "function_call",
                "modalities", "audio", "response_format"):
        if body.get(key) is not None:
            body[key] = deepcopy(body[key])
    return body


def _checked_completion(body, result, expected_id, preserve_tool_arguments):
    validate_choice_count(body, result)
    require(result.model == body.get("model") and
            (expected_id is None or result.id == expected_id),
            "response identity mismatch")
    validate_output_receipts(body, result)
    validate_tool_selection(body, result, preserve_tool_arguments=preserve_tool_arguments)
    return result


class ChatClient:
    def __init__(self, base_url, *, api_key=None, ca_file=None,
                 connect_host=None, timeout=None):
        url = urllib.parse.urlsplit(base_url)
        path = url.path.removesuffix('/')
        require(url.scheme in ("http", "https") and url.hostname and
                not url.username and not url.password and not url.query and
                not url.fragment and len(url.path) <= 516 and
                (not path or re.fullmatch(r'(?:/[A-Za-z0-9._~-]+)*/v1', path)) and
                not {'.', '..'}.intersection(path.split('/')),
                "base URL must be an http(s) origin or prefixed /v1 endpoint")
        self.base = urllib.parse.urlunsplit((url.scheme, url.netloc, path or "/v1", "", ""))
        self.api_key = api_key
        require(api_key is None or isinstance(api_key, str) and 1 <= len(api_key) <= 4096 and
                all(33 <= ord(c) <= 126 for c in api_key), "invalid API key")
        require(timeout is None or type(timeout) in (int, float) and
                0 < timeout <= MAX_REQUEST_TIMEOUT_MS / 1000 + NETWORK_GRACE_SECONDS,
                "invalid client network deadline")
        require(ca_file is None or url.scheme == "https", "CA requires HTTPS")
        if connect_host is not None:
            ipaddress.ip_address(connect_host)
        self.timeout = timeout
        context = ssl.create_default_context(cafile=ca_file)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            deadline_http.HTTPHandler(connect_host),
            deadline_http.HTTPSHandler(context, connect_host))

    def _post(self, path, body, timeout, *, key=None):
        data = dump_json(body).encode()
        require(len(data) <= 16 * 1024 * 1024, "request exceeds 16 MiB")
        headers = {"Content-Type": "application/json"}
        if key is not None:
            headers["Idempotency-Key"] = key
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.base + path, data=data,
                                         headers=headers, method="POST")
        return self._open(request, timeout)

    def _open(self, request, timeout):
        require(type(timeout) in (int, float) and math.isfinite(timeout) and
                timeout > 0, "positive finite request deadline required")
        if hasattr(self, "_history_headers"):
            require(self.opener.addheaders == self._history_headers,
                    "stored Chat opener headers changed")
        if self.timeout is not None:
            timeout = min(timeout, self.timeout)
        deadline = request.q4t_deadline = time.monotonic() + timeout
        try:
            return deadline_http.Response(
                self.opener.open(request, timeout=timeout), deadline)
        except urllib.error.HTTPError as error:
            with deadline_http.Response(error, deadline) as response:
                raw = response.read(65536).decode("utf-8", errors="replace")
            raise RemoteError(error.code, raw, headers=error.headers) from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise TimeoutError("request network deadline") from error
            raise

    def stored_completion(self, completion_id, request, *, preserve_tool_arguments=False,
                          received_sse=None, expected_history_id=None):
        """GET the final JSON with the original output rules. Never repeat creation."""
        result, _ = self._stored_completion(completion_id, request, preserve_tool_arguments, received_sse,
                                            expected_history_id)
        return result

    def _history_reader(self):
        # Keep the endpoint, credential, opener and timeout for this read.
        # The standard opener adds its own defaults after request construction.
        reader = copy(self)
        if isinstance(reader.opener, urllib.request.OpenerDirector):
            reader._history_headers = deepcopy(reader.opener.addheaders)
        return reader

    def stored_turn(self, completion_id, request, *, page_size=100, expected_count=None,
                    shrink_on_pressure=False, preserve_tool_arguments=False, received_sse=None,
                    expected_history_id=None):
        """Return a matching answer and input history, or fail without exposing a partial turn."""
        reader = self._history_reader()
        deadline = time.monotonic() + (reader.timeout or DEFAULT_REQUEST_TIMEOUT_MS / 1000)
        _check_history_options(page_size, expected_count, shrink_on_pressure)
        inputs = _stored_turn_inputs(request, expected_count, expected_history_id)
        if inputs is not None:
            expected_count = len(inputs)
        result, tag = reader._stored_completion(completion_id, request, preserve_tool_arguments,
                                                received_sse, expected_history_id, deadline=deadline)
        messages = reader._stored_messages(completion_id, page_size, expected_count, shrink_on_pressure,
                                           True, tag, deadline, inputs)
        return dict(completion=result, messages=messages, history_id=tag)

    def _stored_completion(self, completion_id, request, preserve_tool_arguments, received_sse,
                           expected_history_id, *, deadline=None):
        _check_stored_id(completion_id)
        require(expected_history_id is None or _valid_history_id(expected_history_id),
                "invalid expected stored Chat history ID")
        require_history = deadline is not None or expected_history_id is not None
        require(type(preserve_tool_arguments) is bool, "preserve_tool_arguments must be boolean")
        require(isinstance(request, dict) and request.get("store") is True and
                request.get("request_id", completion_id) == completion_id,
                "expected the original stored Chat request")
        _check_chat_mode(request, require_input=False)
        validate_model_id(request.get("model"))
        body = _pin_receipt(request)
        received = _received_stream(received_sse, body, completion_id)
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        url = f"{self.base}/chat/completions/{completion_id}"
        if expected_history_id is not None:
            url += "?" + urllib.parse.urlencode(dict(q4t_history_id=expected_history_id))
        get = urllib.request.Request(url, headers=headers, method="GET")
        timeout = self.timeout or DEFAULT_REQUEST_TIMEOUT_MS / 1000
        if deadline is not None:
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                raise TimeoutError("stored Chat network deadline")
        with self._open(get, timeout) as response:
            require(response.status == 200 and _complete_response(response, "application/json"),
                    "unexpected stored Chat response")
            tag = _history_header(response.headers, True) if require_history else None
            require(expected_history_id is None or tag == expected_history_id, "stored Chat history changed")

            def check_length(raw):
                require(deadline_http.complete_body_length(response.headers, len(raw)),
                        "inconsistent stored Chat response length")

            result = read_json(response, preserve_tool_arguments=preserve_tool_arguments,
                               sink=check_length)
        result = _checked_completion(body, result, completion_id, preserve_tool_arguments)
        _check_received_stream(received, result)
        return result, tag

    def stored_messages(self, completion_id, *, page_size=100, expected_count=None,
                        shrink_on_pressure=False, require_history_id=False, expected_history_id=None):
        """An expected history ID also binds the first page to a previous detail read."""
        reader = self._history_reader()
        deadline = time.monotonic() + (reader.timeout or DEFAULT_REQUEST_TIMEOUT_MS / 1000)
        return reader._stored_messages(completion_id, page_size, expected_count, shrink_on_pressure,
                                       require_history_id, expected_history_id, deadline)

    def _stored_messages(self, completion_id, page_size, expected_count, shrink_on_pressure,
                         require_history_id, expected_history_id, deadline, inputs=None):
        history = _StoredMessages(completion_id, expected_count, require_history_id=require_history_id,
                                  expected_history_id=expected_history_id)
        _check_history_options(page_size, expected_count, shrink_on_pressure)
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        path = f"{self.base}/chat/completions/{completion_id}/messages"
        remaining = MAX_RESPONSE_BYTES
        while history.more:
            query = dict(order="asc", limit=page_size)
            if expected_history_id is not None:
                query["q4t_history_id"] = expected_history_id
            if history.after is not None:
                query["after"] = history.after
            request = urllib.request.Request(path + "?" + urllib.parse.urlencode(query),
                                             headers=headers, method="GET")
            require(remaining > 0, "stored Chat history exceeds byte limit")
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                raise TimeoutError("stored Chat network deadline")
            try:
                opened = self._open(request, timeout)
            except RemoteError as error:
                if not shrink_on_pressure:
                    raise
                smaller = history.reduced_limit(page_size, error.status, error.headers, error.body)
                if smaller is None:
                    raise
                page_size = smaller
                continue
            with opened as response:
                require(response.status == 200 and _complete_response(response, "application/json"),
                        "unexpected stored Chat response")
                history.bind_page(response.headers)
                raw = response.read(remaining + 1)
                remaining -= len(raw)
                require(remaining >= 0, "stored Chat history exceeds byte limit")
                require(deadline_http.complete_body_length(response.headers, len(raw)),
                        "inconsistent stored Chat response length")
                page = load_json(raw, exact_numbers=True)
                # Apply the same depth, node and string limits as offline replay
                # before making copies of potentially nested tool arguments.
                dump_json(page, max_bytes=MAX_RESPONSE_BYTES)
                history.add(page, page_size)
        return history.finish(inputs)

    def capabilities(self, *, model="qwen3.8-flash-next", protocol_sha256=None,
                     template_sha256=None):
        """Explicit GET; 404/invalid metadata never silently assumes support."""
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.base + "/capabilities",
                                         headers=headers, method="GET")
        with self._open(request, 10) as response:
            require(response.status == 200 and _complete_response(response, "application/json"),
                    "unexpected capability response")
            return read_capabilities(response, model,
                protocol_sha256=protocol_sha256, template_sha256=template_sha256)

    @staticmethod
    def _extension(response, *, object_names, profile, max_bytes):
        require(response.status == 200 and _complete_response(response, "application/json"),
                "unexpected extension response")
        result = load_json(_control_body(response, max_bytes, "extension"))
        require(isinstance(result, dict) and result.get("object") in object_names
                and result.get("profile") == profile,
                "unsupported extension profile")
        # Early audio plans have no issuer identity. The caller can still
        # inspect the bound, but cannot match such a plan to a protocol pin.
        if result["object"] != "q4t.preflight" or "protocol_source_sha256" in result:
            digest = result.get("protocol_source_sha256")
            require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest),
                    "invalid extension protocol identity")
        return result

    def configuration(self):
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.base + "/config", headers=headers,
                                         method="GET")
        with self._open(request, 10) as response:
            return self._extension(response, object_names=("q4t.serve.config",),
                                   profile="q4t-config-v1", max_bytes=65536)

    def preflight(self, body, *, include_prompt=False, include_token_ids=False,
                  protocol_sha256=None):
        """Read-only planning; never executes, reserves, or automatically retries."""
        require(isinstance(body, dict) and type(include_prompt) is bool and
                type(include_token_ids) is bool, "invalid preflight arguments")
        request_credentials(body)
        stream_requires_usage(body)
        if "request_timeout_ms" in body:
            request_timeout_ms(body["request_timeout_ms"])
        # An in-flight caller can reuse even the nested message dictionaries.
        # Pin only what the reply must match, without copying media payloads.
        has_model, sent_model = "model" in body, body.get("model")
        messages = body.get("messages")
        parts = 0
        for message in messages if isinstance(messages, list) else ():
            if (isinstance(message, dict) and message.get("role") == "user"
                    and isinstance(message.get("content"), list)):
                parts += sum(isinstance(p, dict) and p.get("type") == "input_audio"
                             for p in message["content"])
        envelope = dict(request=body, include_prompt=include_prompt,
                        include_token_ids=include_token_ids)
        with self._post("/chat/preflight", envelope, 30) as response:
            result = self._extension(response, object_names=("q4t.chat.preflight", "q4t.preflight"),
                                     profile="q4t-preflight-v1", max_bytes=8 * 1024 * 1024)
        require(result.get("execution_guaranteed") is False,
                "preflight cannot guarantee execution")
        if protocol_sha256 is not None:
            require(result.get("protocol_source_sha256") == protocol_sha256,
                    "preflight protocol identity mismatch")
        deferred = result["object"] == "q4t.preflight"
        require(deferred == bool(parts), "preflight input mode mismatch")
        if deferred:
            _audio_preflight(result, parts)
            require(("model" in result) == ("protocol_source_sha256" in result)
                    and ("requested_model" not in result or "model" in result),
                    "incomplete audio preflight identity")
        if "model" in result or not deferred:
            model = _text(result.get("model"), "missing preflight model", True)
            requested = result.get("requested_model", model)
            if "requested_model" in result:
                require(isinstance(requested, str) and requested != model
                        and requested == sent_model, "preflight alias mismatch")
            if has_model:
                require(requested == sent_model, "preflight model mismatch")
        if deferred:
            return result
        count = result.get("prompt_tokens")
        require(type(count) is int and count > 0, "invalid preflight token count")
        require(("prompt" in result) == include_prompt and
                ("token_ids" in result) == include_token_ids,
                "preview selection mismatch")
        for section, keys in (("checks", ("gpu_executed", "request_registered")),
                              ("admission", ("slot_reserved", "availability_checked")),
                              ("file_preparation", ("snapshots_persisted",)),
                              ("moderation", ("scores_executed",))):
            if section in result:
                block = result[section]
                require(isinstance(block, dict) and all(block.get(k) is False for k in keys),
                        "invalid read-only preflight " + section)
        if "file_preparation" in result:
            steps = result["file_preparation"].get("model_steps")
            require(type(steps) is int and steps == 0, "file preflight executed model")
        if include_prompt:
            preview = _text(result["prompt"], "preflight prompt", nonempty=True)
            if "prompt_bytes" in result:
                require(type(result["prompt_bytes"]) is int and
                        len(preview.encode("utf-8")) == result["prompt_bytes"],
                        "preflight prompt byte count mismatch")
        if include_token_ids:
            ids = result["token_ids"]
            require(isinstance(ids, list) and len(ids) == count and
                    all(type(n) is int and n >= 0 for n in ids),
                    "invalid preflight token IDs")
        return result

    def complete(self, body, *, sink=None, preserve_tool_arguments=False, with_history_id=False):
        """For store=true, opt into a verified {completion, history_id} after terminal and EOF."""
        return self._complete(body, sink, preserve_tool_arguments, with_history_id=with_history_id)

    def create_stored_completion(self, body, *, key, capabilities, sink=None,
                                 preserve_tool_arguments=False, with_history_id=False):
        """Send the initial stored Chat once. Persist the key and body before calling."""
        _check_creation_receipt(body, key, capabilities, None)
        return self._complete(body, sink, preserve_tool_arguments, key=key,
                              with_history_id=with_history_id)

    def recover_stored_completion(self, body, *, key, capabilities, completion_id=None,
                                  sink=None, preserve_tool_arguments=False, received_sse=None,
                                  with_history_id=False, expected_history_id=None):
        """Only look up the original stored Chat. A stream starts at its first chunk."""
        _check_creation_receipt(body, key, capabilities, completion_id)
        received = _received_stream(received_sse, body, body.get("request_id", completion_id))
        return self._complete(dict(body, q4t_replay_only=True), sink, preserve_tool_arguments,
                              key=key, expected_id=completion_id, received=received,
                              with_history_id=with_history_id, expected_history_id=expected_history_id)

    def _complete(self, body, sink, preserve_tool_arguments, *, key=None, expected_id=None,
                  received=None, with_history_id=False, expected_history_id=None):
        require(type(with_history_id) is bool and (not with_history_id or body.get("store") is True),
                "with_history_id requires store=true")
        require(expected_history_id is None or _valid_history_id(expected_history_id),
                "invalid expected Chat history ID")
        bind = with_history_id or expected_history_id is not None
        require(type(preserve_tool_arguments) is bool, "preserve_tool_arguments must be boolean")
        credentials = request_credentials(body)
        # The server may default a missing model and commit a stored write.
        # Require the identity _checked_completion will compare before POST.
        validate_model_id(body.get("model"))
        _check_chat_mode(body, require_input=True)
        body = _pin_receipt(body)
        require_usage = stream_requires_usage(body)
        stream = body.get("stream") is True
        timeout = request_timeout_ms(body.get("request_timeout_ms", DEFAULT_REQUEST_TIMEOUT_MS))
        with self._post("/chat/completions", body, timeout / 1000 + NETWORK_GRACE_SECONDS,
                        key=key) as response:
            require(response.status == 200, "unexpected HTTP success status")
            expected = "text/event-stream" if stream else "application/json"
            require(_complete_response(response, expected),
                    "unexpected response content type")
            tag = _history_header(response.headers, True) if bind else None
            require(expected_history_id is None or tag == expected_history_id, "stored Chat history changed")
            total = 0

            def capture(raw):
                nonlocal total
                total += len(raw)
                if sink:
                    sink(raw)

            if stream:
                result = read_sse(response, sink=capture, require_usage=require_usage,
                                  preserve_tool_arguments=preserve_tool_arguments)
            else:
                result = read_json(response, sink=capture, preserve_tool_arguments=preserve_tool_arguments)
            require(deadline_http.complete_body_length(response.headers, total),
                    "inconsistent Chat response length")
        if key is not None and not credentials:
            require(re.fullmatch(r"chatcmpl-auto-[0-9a-f]{32}", result.id),
                    "unexpected generated Chat ID")
        result = _checked_completion(body, result, credentials[0] if credentials else expected_id,
                                     preserve_tool_arguments)
        _check_received_stream(received, result)
        return dict(completion=result, history_id=tag) if with_history_id else result

    def cancel(self, body):
        """Explicit cancellation only; 202 is acceptance, not completed cleanup."""
        request_id, token = request_credentials(body, required=True)
        payload = dict(request_id=request_id, cancel_token=token)
        with self._post("/requests/cancel", payload, 10) as response:
            require(response.status == 202, "cancellation was not accepted")
            require(_complete_response(response, "application/json"),
                    "unexpected cancel response content type")
            result = load_json(_control_body(response, 65536, "cancel"))
            require(isinstance(result, dict) and len(result) == 1
                    and result.get("cancel_requested") is True,
                    "invalid cancellation receipt")
            return result


@dataclass(frozen=True)
class ToolInvocation:
    call_id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class CustomToolInvocation:
    call_id: str
    name: str
    input: str
    type: str = "custom"


def _invocation_calls(message):
    if message.get("function_call") is not None:
        # Legacy result association uses the function name, not a wire ID.
        function = message["function_call"]
        return [dict(id=function["name"], type="function", function=function)]
    return message.get("tool_calls", [])


def prepare_tool_calls(completion, validators, *, custom_validators=None):
    """Validate the entire batch without executing any tool or changing history.

    validators maps allowed names to pure checks: return None or raise.
    The application, not this helper, owns execution and any side effects.
    """
    calls = _invocation_calls(_tool_turn_message(completion, _arguments))
    for kind, name in getattr(completion, "_extended_names", {}).get(0, ()):
        registry = (custom_validators or {}) if kind == "custom" else validators
        require(name not in registry, "registered tool name changed after input began")
    planned = []
    for call in calls:
        if call["type"] == "custom":
            name, value = call["custom"]["name"], call["custom"]["input"]
            registry = custom_validators or {}
            require(name in registry and callable(registry[name]),
                    "unregistered custom tool: " + name)
            require(registry[name](value) is None, "custom validator must return None or raise")
            planned.append(CustomToolInvocation(call["id"], name, value))
            continue
        name = call["function"]["name"]
        require(name in validators and callable(validators[name]),
                "unregistered tool: " + name)
        args = _arguments(call["function"]["arguments"])
        verdict = validators[name](deepcopy(args))
        require(verdict is None, "tool validator must return None or raise")
        planned.append(ToolInvocation(call["id"], name, args))
    return planned


def _history_message(value, *, check_arguments=_arguments):
    return _assistant_reference(_message(value, check_arguments=check_arguments))


def _tool_turn_message(completion, check_arguments):
    require(hasattr(completion, "message") and hasattr(completion, "finish_reason"),
            "select an explicit choice before handling tools")
    message = _history_message(completion.message, check_arguments=check_arguments)
    legacy = message.get("function_call") is not None
    require(message.get("refusal") is None and (legacy or message.get("tool_calls")) and
            completion.finish_reason == ("function_call" if legacy else "tool_calls"),
            "not a completed tool turn")
    return message


def tool_result_content(value, *, legacy=False, native_text_parts=False):
    """Copy a Chat result. Only the native dialect can infer a missing text tag."""
    require(type(native_text_parts) is bool, "expected a boolean native_text_parts")
    if legacy and value is None:
        return None
    if legacy or isinstance(value, str):
        return _text(value, "expected a text tool result")
    require(isinstance(value, list) and value, "expected nonempty tool text parts")
    for part in value:
        require(isinstance(part, dict) and
                (part.get("type") == "text" or native_text_parts and "type" not in part) and
                part.keys() <= {"type", "text", "prompt_cache_breakpoint"},
                "expected a text part in tool result")
        _text(part.get("text"), "invalid tool result text")
        _cache_breakpoint(part)
    return deepcopy(value)


def append_tool_results(history, completion, results, *, native_text_parts=False):
    return _append_tool_messages(history, completion, results, _arguments, native_text_parts)


def append_tool_errors(history, completion, errors, *, native_text_parts=False):
    """Return caller-supplied feedback for every call without decoding or dispatching it."""
    return _append_tool_messages(history, completion, errors, _argument_text, native_text_parts)


def _append_tool_messages(history, completion, results, check_arguments, native_text_parts):
    message = _tool_turn_message(completion, check_arguments)
    calls = _invocation_calls(message)
    require(isinstance(results, dict) and
            set(results) == {c["id"] for c in calls},
            "provide exactly one result for every tool call id")
    following = [message]
    legacy = message.get("function_call") is not None
    for call in calls:
        content = tool_result_content(results[call["id"]], legacy=legacy,
                                      native_text_parts=native_text_parts)
        following.append(dict(role="function", name=call["id"], content=content) if legacy else
                         dict(role="tool", tool_call_id=call["id"], content=content))
    return _project_saved_history(deepcopy(history)) + following


def append_final(history, completion):
    require(completion.finish_reason == "stop" and
            not completion.message.get("tool_calls") and
            not completion.message.get("function_call"),
            "length or tool turn is not a final answer")
    return _project_saved_history(deepcopy(history)) + [_history_message(completion.message)]
