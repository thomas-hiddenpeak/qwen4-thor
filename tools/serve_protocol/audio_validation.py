"""Chat input_audio admission through the container header, without a codec."""
from jsonschema import ValidationError

from tools.examples.chat_client import ProtocolError, canonical_media_size, matches_audio_container


def audio_items(validator, options, messages, schema):
    """Count originals once across a request or the visible stored page."""
    if not isinstance(messages, list):
        return
    remaining = options["max_bytes"]
    count = 0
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
            if not isinstance(part, dict) or part.get("type") != "input_audio":
                continue
            path = [index, field, slot]
            count += 1
            if message.get("role") != "user":
                yield ValidationError("audio input requires a user message", path=path)
                return
            if count > options["limit"]:
                yield ValidationError("audio part capacity exceeded", path=path)
                return
            audio = part.get("input_audio")
            if (not isinstance(audio, dict) or audio.get("format") not in ("wav", "mp3")
                    or not isinstance(audio.get("data"), str)):
                continue  # The part schema reports shape errors.
            data = audio["data"]
            try:
                size = canonical_media_size(data)
            except ProtocolError:
                yield ValidationError("expected canonical audio base64", path=path+["input_audio", "data"])
                return
            if size > remaining:
                yield ValidationError("audio input shared budget exceeded", path=path)
                return
            remaining -= size
            if not matches_audio_container(data, size, audio["format"]):
                yield ValidationError("audio container and format differ", path=path+["input_audio", "format"])
                return
