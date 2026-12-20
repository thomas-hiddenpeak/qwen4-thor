"""Check a complete q4t speech, transcription or translation before using it."""
import base64
from copy import deepcopy
from decimal import Decimal
import math
import re
import struct

from tools.serve_responses.write_client import _parse_object, _response_bytes, single_write_client

_SPEECH = dict(wav='audio/wav', pcm='audio/pcm', mp3='audio/mpeg', opus='audio/ogg',
               aac='audio/aac', flac='audio/flac')
_TEXT = dict(text='text/plain', srt='application/x-subrip', vtt='text/vtt')
_STREAM = 'text/event-stream'


def _check(ok, message='Inconsistent audio result'):
    if not ok:
        raise ValueError(message)


def _count(value):
    return type(value) is int and 0 <= value < 1 << 53


def _seconds(value):
    return type(value) in (int, Decimal) and 0 <= value <= 600


def _text(value):
    if not isinstance(value, str):
        return False
    value.encode('utf-8')
    return True


def _numbers(value):
    if isinstance(value, list):
        return [_numbers(x) for x in value]
    if isinstance(value, dict):
        return {k: _numbers(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        number = float(value)
        _check(math.isfinite(number) and (number or not value))
        return number
    return value


def _usage(value, *, transcription=False):
    _check(isinstance(value, dict) and all(_count(value.get(k)) for k in
           ('input_tokens', 'output_tokens', 'total_tokens'))
           and value['input_tokens'] + value['output_tokens'] == value['total_tokens'],
           'Invalid audio token usage')
    if transcription:
        parts = value.get('input_token_details')
        _check(value.get('type') == 'tokens' and isinstance(parts, dict)
               and _count(parts.get('audio_tokens')) and _count(parts.get('text_tokens'))
               and parts['audio_tokens'] + parts['text_tokens'] == value['input_tokens'],
               'Invalid transcription input usage')
    else:
        _check(value['input_tokens'] and value['output_tokens'], 'Missing speech token usage')
    return value


def _events(data, terminal):
    # Native audio streams have one named JSON record per event and no [DONE].
    text = data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    _check(text.endswith('\n\n'), 'Incomplete audio event')
    done = False
    for record in text[:-2].split('\n\n'):
        fields = {}
        for line in record.split('\n'):
            if not line or line.startswith(':'):
                continue
            name, sep, value = line.partition(':')
            _check(sep and name in ('event', 'data') and name not in fields, 'Invalid audio event')
            fields[name] = value.removeprefix(' ')
        if not fields:
            continue
        _check(not done and len(fields) == 2, 'Unexpected audio event')
        row = _parse_object(fields['data'])
        _check(row.get('type') == fields['event'] and 'error' not in row, 'Audio event mismatch')
        done = fields['event'] == terminal
        yield row
    _check(done, 'Missing audio terminal')


def _check_audio(data, fmt):
    _check(data, 'Empty speech audio')
    if fmt == 'wav':
        _check(len(data) > 44 and len(data) % 2 == 0 and data[:4] == b'RIFF'
               and data[8:16] == b'WAVEfmt ' and data[36:40] == b'data'
               and struct.unpack_from('<I', data, 4)[0] == len(data)-8
               and struct.unpack_from('<IHHIIHH', data, 16) == (16, 1, 1, 24000, 48000, 2, 16)
               and struct.unpack_from('<I', data, 40)[0] == len(data)-44, 'Invalid q4t WAV')
    elif fmt == 'pcm':
        _check(len(data) % 2 == 0, 'Partial PCM sample')
    elif fmt == 'opus':
        offset, final = 0, False
        while offset < len(data):
            _check(not final and offset+27 <= len(data) and data[offset:offset+5] == b'OggS\x00')
            final = bool(data[offset+5] & 4)
            start = offset + 27
            end = start + data[offset+26]
            _check(end <= len(data) and (offset or data[end:end+8] == b'OpusHead'))
            offset = end + sum(data[start:end])
        _check(final and offset == len(data), 'Incomplete Ogg stream')
    elif fmt == 'flac':
        _check(len(data) >= 42 and data[:4] == b'fLaC' and data[4] & 127 == 0
               and data[5:8] == b'\0\0\x22', 'Invalid FLAC stream info')
        offset = 4
        while True:
            _check(offset+4 <= len(data))
            last = data[offset] & 128
            offset += 4 + int.from_bytes(data[offset+1:offset+4], 'big')
            if last:
                break
        _check(offset+6 < len(data) and data[offset] == 255 and data[offset+1] & 254 == 248)
    else:
        # The native encoder emits raw 24 kHz MPEG-2 Layer III or ADTS.
        rates = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
        offset = 0
        while offset < len(data):
            _check(offset+7 <= len(data) and data[offset] == 255)
            a, b, c, d, e = data[offset+1:offset+6]
            if fmt == 'aac':
                _check(a & 0xf6 == 0xf0 and b & 60 == 24)
                size = ((c & 3) << 11) | (d << 3) | (e >> 5)
            else:
                _check(a & 254 == 242 and b & 12 == 4)
                size = rates[b >> 4] * 3 + ((b >> 1) & 1)
            _check(size > 7 and offset+size <= len(data), 'Incomplete speech frame')
            offset += size


def _speech(data, fmt, stream):
    usage = None
    if stream:
        parts = []
        for row in _events(data, 'speech.audio.done'):
            if row['type'] == 'speech.audio.done':
                usage = _usage(row.get('usage'))
                continue
            encoded = row.get('audio')
            _check(row['type'] == 'speech.audio.delta' and isinstance(encoded, str)
                   and 0 < len(encoded) <= 87384, 'Invalid speech event')
            chunk = base64.b64decode(encoded, validate=True)
            _check(len(chunk) <= 65536 and base64.b64encode(chunk).decode() == encoded,
                   'Invalid speech encoding')
            parts.append(chunk)
        data = b''.join(parts)
    _check_audio(data, fmt)
    return dict(audio=data, usage=usage)


def _subtitles(text, fmt):
    if fmt == 'vtt':
        _check(text.startswith('WEBVTT\n\n'), 'Missing WebVTT header')
        text = text[8:]
    if not text:
        return  # Silent recordings have no cues.
    stamp = r'[0-9]{2}:[0-5][0-9]:[0-5][0-9]' + (r'\.' if fmt == 'vtt' else ',') + '[0-9]{3}'
    _check(text.endswith('\n\n'), 'Incomplete subtitle')
    previous = ''
    limit = '00:10:00.000' if fmt == 'vtt' else '00:10:00,000'
    for i, cue in enumerate(text[:-2].split('\n\n'), 1):
        lines = cue.split('\n')
        _check(len(lines) == 3 and lines[0] == str(i) and lines[2]
               and re.fullmatch(stamp+' --> '+stamp, lines[1]), 'Invalid subtitle cue')
        start, end = lines[1].split(' --> ')
        _check(previous <= start < end <= limit, 'Invalid subtitle timing')
        previous = end


def _segments(result, diarized):
    duration = result.get('duration')
    _check(_seconds(duration) and isinstance(result.get('segments'), list))
    previous = 0
    for i, row in enumerate(result['segments']):
        _check(isinstance(row, dict) and _seconds(row.get('start')) and _seconds(row.get('end'))
               and row['start'] <= row['end'] <= duration and _text(row.get('text')))
        if diarized:
            _check(row.get('type') == 'transcript.text.segment' and row.get('id') == str(i)
                   and _text(row.get('speaker')) and row['speaker'])
        else:
            _check(_count(row.get('id')) and row['id'] == i and row['text']
                   and previous <= row['start'])
            previous = row['end']
    if not diarized:
        _check(' '.join(row['text'] for row in result['segments']) == result['text'],
               'Segment text mismatch')


def _probabilities(rows):
    _check(isinstance(rows, list))
    for row in rows:
        _check(isinstance(row, dict) and _text(row.get('token'))
               and type(row.get('logprob')) in (int, Decimal) and row['logprob'] <= 0
               and isinstance(row.get('bytes'), list) and row['bytes']
               and all(_count(b) and b < 256 for b in row['bytes']), 'Invalid ASR probability')
    return rows


def _transcript(data, request, translation, fmt, stream):
    deltas, segments, scores = [], [], []
    diarized = fmt == 'diarized_json'
    logprobs = 'logprobs' in (request.get('include') or [])
    if stream:
        for row in _events(data, 'transcript.text.done'):
            kind = row['type']
            if kind == 'transcript.text.delta':
                _check(_text(row.get('delta')) and row['delta'])
                if diarized:
                    _check(len(deltas) == len(segments) and row.get('segment_id') == str(len(segments)))
                deltas.append(row['delta'])
                if logprobs:
                    scores.extend(_probabilities(row.get('logprobs')))
            elif kind == 'transcript.text.segment':
                _check(diarized and len(deltas) == len(segments)+1 and _text(row.get('text'))
                       and _seconds(row.get('start')) and _seconds(row.get('end'))
                       and deltas[-1] in (row['text'], ' '+row['text']))
                segments.append(row)
            else:
                _check(kind == 'transcript.text.done', 'Unexpected transcript event')
                result = row
        _check(''.join(deltas) == result.get('text'), 'Transcript deltas disagree')
        if diarized:
            _check(len(segments) == len(deltas) and segments == result.get('segments'),
                   'Speaker segments disagree')
        if logprobs:
            _check(scores == result.get('logprobs'))
    elif fmt in _TEXT:
        text = data.decode('utf-8')
        if fmt != 'text':
            _subtitles(text, fmt)
        return text
    else:
        result = _parse_object(data.decode('utf-8'))
        _check('type' not in result)
    _check('error' not in result and _text(result.get('text')), 'Invalid transcript')
    if translation:
        if fmt == 'verbose_json':
            _check(result.get('language') == 'english' and _seconds(result.get('duration')))
        else:
            _check(result.keys() == {'text'}, 'Unexpected translation format')
    elif fmt == 'verbose_json':
        _check(_text(result.get('language')) and _seconds(result.get('duration')))
        usage = result.get('usage')
        _check(isinstance(usage, dict) and usage.get('type') == 'duration'
               and _seconds(usage.get('seconds')) and usage['seconds'] == result['duration'])
        stamps = request.get('timestamp_granularities') or ['segment']
        if 'segment' in stamps:
            _segments(result, False)
        if 'word' in stamps:
            _check(isinstance(result.get('words'), list))
            previous = 0
            for row in result['words']:
                _check(isinstance(row, dict) and _text(row.get('word')) and row['word']
                       and _seconds(row.get('start')) and _seconds(row.get('end'))
                       and previous <= row['start'] <= row['end'] <= result['duration'])
                previous = row['end']
    else:
        _usage(result.get('usage'), transcription=True)
        if diarized:
            _check(result.get('task') == 'transcribe')
            _segments(result, True)
            offset = 0
            for row in result['segments']:
                # q4t can insert one space at a clip boundary.
                if offset and not result['text'].startswith(row['text'], offset):
                    _check(result['text'].startswith(' ', offset))
                    offset += 1
                _check(result['text'].startswith(row['text'], offset))
                offset += len(row['text'])
            _check(offset == len(result['text']), 'Speaker text mismatch')
        if logprobs:
            _check(bool(_probabilities(result.get('logprobs'))) == bool(result['text']),
                   'Transcript probability coverage mismatch')
    return _numbers(result)


def _plan(route, request):
    _check(route in ('speech', 'transcriptions', 'translations') and isinstance(request, dict)
           and all(isinstance(k, str) for k in request) and _text(request.get('model')) and request['model']
           and not any(k.startswith('extra_') for k in request), 'Expected an audio request body')
    speech, translate = route == 'speech', route == 'translations'
    fmt = request.get('response_format', 'mp3' if speech else 'json')
    _check(isinstance(fmt, str))
    if speech:
        mode = request.get('stream_format', 'audio')
        _check(mode in ('audio', 'sse') and fmt in _SPEECH)
        return fmt, mode == 'sse', _STREAM if mode == 'sse' else _SPEECH[fmt]
    stream = request.get('stream', False)
    _check(request.get('file') is not None and type(stream) is bool and (not translate or not stream)
           and fmt in (*_TEXT, 'json', 'verbose_json', 'diarized_json')
           and (not translate or fmt != 'diarized_json')
           and (not stream or fmt in ('json', 'text', 'diarized_json')))
    return fmt, stream, _STREAM if stream else _TEXT.get(fmt, 'application/json')


def read_audio(reply, route, request):
    """Validate an already read SDK response without issuing another request."""
    plan = _plan(route, request)
    fmt, stream, media = plan
    data = _response_bytes(reply, media, allow_empty=not stream and fmt in ('text', 'srt'))
    if route == 'speech':
        return _speech(data, fmt, stream)
    return _transcript(data, request, route == 'translations', fmt, stream)


def _call(client, route, request):
    plan = _plan(route, request)
    request = {key: v if key == 'file' else deepcopy(v) for key,v in request.items()}
    target = getattr(single_write_client(client).audio, route)
    return request, target.with_streaming_response.create(**request, extra_headers={'Accept':plan[2]})


def _create(client, route, request):
    request, manager = _call(client, route, request)
    with manager as reply:
        reply.read()
        return read_audio(reply, route, request)


async def _create_async(client, route, request):
    request, manager = _call(client, route, request)
    async with manager as reply:
        await reply.read()
        return read_audio(reply, route, request)


def create_speech(client, request: dict) -> dict:
    """Return audio bytes and, for SSE, terminal usage after one request."""
    return _create(client, 'speech', request)


async def create_speech_async(client, request: dict) -> dict:
    return await _create_async(client, 'speech', request)


def create_transcription(client, request: dict):
    """Return a transcript object or requested text/subtitle string, never a prefix."""
    return _create(client, 'transcriptions', request)


async def create_transcription_async(client, request: dict):
    return await _create_async(client, 'transcriptions', request)


def create_translation(client, request: dict):
    """Return one English translation in the requested format."""
    return _create(client, 'translations', request)


async def create_translation_async(client, request: dict):
    return await _create_async(client, 'translations', request)
