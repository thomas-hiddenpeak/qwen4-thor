"""Chat input_audio admission through the container header, without a codec."""
from base64 import b64decode
import re

from jsonschema import ValidationError


def _size(data):
    # Match FileInput's padded standard alphabet, including unused bits.
    if not data or len(data) % 4 or not re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", data):
        return None
    size = len(data) // 4 * 3
    if data.endswith("=="):
        return size - 2 if data[-3] in "AQgw" else None
    if data.endswith("="):
        return size - 1 if data[-2] in "AEIMQUYcgkosw048" else None
    return size


def _header(data, offset, count):
    # Only decode the quanta covering this header. Never copy a whole clip.
    first, skip = divmod(offset, 3)
    end = (offset + count + 2) // 3
    return b64decode(data[first*4:end*4], validate=True)[skip:skip+count]


def _little(value):
    return int.from_bytes(value, "little")


def _matches(data, size, fmt):
    """Mirror audio_detail::Detect and WaveTag in src/server/file_audio.cpp."""
    if size < 12:
        return False
    header = _header(data, 0, 12)
    if fmt == "mp3":
        if header[4:8] == b"ftyp":
            return False
        return header.startswith(b"ID3") or (
            header[0] == 0xff and header[1] & 0xe0 == 0xe0
            and header[1] & 0xf6 != 0xf0 and header[1] & 0x06 != 0)
    if (header[:4] != b"RIFF" or header[8:] != b"WAVE"
            or _little(header[4:8]) != size - 8):
        return False
    offset, tag, chunks, samples = 12, 0, 0, False
    while offset < size:
        chunks += 1
        if chunks > 4096 or size - offset < 8:
            return False
        head = _header(data, offset, 8)
        length = _little(head[4:])
        offset += 8
        padded = length + (length & 1)
        if padded > size - offset:
            return False
        if head[:4] == b"fmt ":
            if tag or length < 16:
                return False
            fields = _header(data, offset, min(40, length))
            tag = _little(fields[:2])
            if tag == 0xfffe:
                if (length < 40 or _little(fields[16:18]) < 22
                        or fields[26:40] != bytes.fromhex("000000001000800000aa00389b71")):
                    return False
                tag = _little(fields[24:26])
        elif head[:4] == b"data":
            if samples or not length:
                return False
            samples = True
        offset += padded
    return samples and tag != 0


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
            size = _size(data)
            if size is None:
                yield ValidationError("expected canonical audio base64", path=path+["input_audio", "data"])
                return
            if size > remaining:
                yield ValidationError("audio input shared budget exceeded", path=path)
                return
            remaining -= size
            if not _matches(data, size, audio["format"]):
                yield ValidationError("audio container and format differ", path=path+["input_audio", "format"])
                return
