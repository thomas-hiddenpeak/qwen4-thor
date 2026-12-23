"""Exercise the qualified speech backend and transcribe its actual response."""
import base64
import hashlib
import http.client
import json
from pathlib import Path
import re

from tools.examples.chat_client import load_json
from tools.serve_recovery import profile_evidence
from tools.serve_soak.native_contract import require, same_record

MAX_AUDIO = 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]
SPEECH_RECEIPT = 'docs/evidence/serve-tts-sampling-20261205/capacities.json'
SPEECH_PROMPTS = 'tools/native_tts/builtin_voice_prompts.py'
SPEECH_WITNESS = 'speech-request-sampling.json'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def sampled_binding(profile, identity):
    from tools.native_tts.builtin_voice_prompts import STYLES, TEXT
    from tools.serve_recovery import profile_live_reuse as history

    receipt = history.SPEECH_REQUEST_SAMPLING_RECEIPT
    witness = profile['business']['live']['evidence_sha256'][receipt]
    require(witness == history.SPEECH_REQUEST_SAMPLING_WITNESSES['primary'],
            'speech sampler witness differs from the measured primary')
    for _ in range(len(history.REUSE_FORMAT)):
        if profile['format'] == history.SPEECH_REQUEST_SAMPLING_RECORD:
            break
        profile = history.previous_record(profile)
    else:
        raise ValueError('speech sampler witness has no registered ancestor')
    observed = history.speech_request_sampling_witness(profile)
    data = (ROOT/SPEECH_RECEIPT).read_bytes()
    require(digest(data) == observed['accepted_business'] and profile['profile'] == 'primary',
            'speech requests differ from the authenticated business receipt')
    primary = load_json(data)['results']['primary']
    requests = {row['label']: row for row in primary['requests']}
    speech = observed['speech']
    require(speech['styles'] == list(STYLES) and speech['transcripts'] == [TEXT, TEXT],
            'qualified speech styles or transcripts differ')
    references = []
    for i, style in enumerate(speech['styles']):
        request = dict(model=identity['native_tts']['model'], input=TEXT, voice='ryan',
                       instructions=STYLES[style], response_format='wav', speed=1.0)
        row = requests[f'ryan-{style}-speech']
        ms = speech['duration_ms'][i]
        ref = dict(speech=request, asr_model=identity['native_asr']['model'],
                   bytes=44 + int(ms * 24) * 2, sha256=speech['wav_sha256'][i],
                   request_sha256=row['request_sha256'])
        require(row['status'] == 200 and row['wire_sha256'] == ref['sha256'] and
                row['accept'] == row['mime'] == 'application/octet-stream' and
                digest(speech_body(ref)) == row['request_sha256'],
                'sampled speech differs from its original HTTP exchange')
        references.append(ref)
    return dict(styles=references, witness_sha256=witness)


def binding(package, manifest, *, version=None):
    profiles = manifest['recovery_profiles']
    identity = profiles['identity']
    asr = identity.get('native_asr')
    require(asr and identity.get('native_tts'), 'issued audio backends required')
    raw = (Path(package)/'profile-primary.json').read_bytes()
    require(digest(raw) == profiles['qualifications']['primary']['evidence_sha256'],
            'audio reference differs from the registered primary profile')
    profile = load_json(raw)
    if version != 2:
        receipts = (profile['business'].get('live') or {}).get('evidence_sha256', {})
        if SPEECH_WITNESS in receipts:
            return sampled_binding(profile, identity)
        require(version != 3, 'no qualified request-local speech sampler')
    sample = profile['business']['tts']
    request = profile_evidence.tts_requests()['speech']
    require(request == sample['requests']['speech'] and request['input'].strip(),
            'reviewed speech request differs')
    profile_evidence.tts_audio(sample['speech_base64'], 'speech',
                               sampling_profile=sample.get('sampling_profile'))
    data = base64.b64decode(sample['speech_base64'], validate=True)
    return dict(speech=request, bytes=len(data), sha256=digest(data),
                asr_model=asr['model'])


def reference_for(plan, cycle):
    ref = plan['audio_roundtrip']
    if plan['version'] == 3:
        return ref['styles'][plan['audio_cycles'].index(cycle) % len(ref['styles'])]
    return ref


def filename(reference):
    return 'speech.wav' if 'request_sha256' in reference else 'speech.mp3'


def labels(reference):
    return ('speech-request.json', filename(reference), 'transcription-request.bin',
            'transcription.json', 'speech-http.json', 'transcription-http.json')


def speech_body(reference):
    request = reference['speech']
    if 'request_sha256' not in reference:
        return json.dumps(request).encode()
    # The SDK wrote these fields in this order. Plans may be stored with sorted keys.
    names = ('model', 'input', 'voice', 'instructions', 'response_format', 'speed')
    require(set(request) == set(names), 'sampled speech request fields differ')
    ordered = {name: request[name] for name in names}
    return json.dumps(ordered, separators=(',', ':'), ensure_ascii=False).encode()


def multipart(audio, model, name='speech.mp3'):
    # Use a deterministic boundary absent from the payload so the independent
    # report can reconstruct the entire submitted input, including its headers.
    boundary = 'q4t-' + digest(audio)
    require(boundary.encode() not in audio, 'multipart boundary in speech')
    start = ('--' + boundary + '\r\n').encode()
    def field(name, value):
        return start + f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    mime = {'speech.mp3': 'audio/mpeg', 'speech.wav': 'audio/wav'}[name]
    body = (field('model', model) + field('response_format', 'json') + start
            + f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'.encode()
            + f'Content-Type: {mime}\r\n\r\n'.encode() + audio
            + ('\r\n--' + boundary + '--\r\n').encode())
    return body, 'multipart/form-data; boundary=' + boundary


def post(stage, label, route, content_type, body, limit, *, accept=None):
    stage.budget.reserve('chats', label)
    conn = http.client.HTTPConnection('127.0.0.1', stage.port, timeout=120)
    try:
        headers = {'Authorization': 'Bearer ' + stage.keys['alpha'], 'Content-Type': content_type}
        if accept is not None:
            headers['Accept'] = accept
        conn.request('POST', route, body, headers)
        response = conn.getresponse()
        wire = response.read(limit + 1)
        require(len(wire) <= limit, label + ' exceeds response bound')
        meta = dict(status=response.status, type=response.getheader('Content-Type', ''),
                    request_sha256=digest(body))
        if accept is not None:
            meta['accept'] = accept
        return meta, wire
    finally:
        conn.close()


def verify_speech(reference, audio, response):
    mime = 'audio/mpeg'
    if 'request_sha256' in reference:
        mime = 'application/octet-stream'
        require(response.get('accept') == mime and
                response['request_sha256'] == reference['request_sha256'],
                'sampled speech request or content negotiation changed')
    require(type(response['status']) is int and response['status'] == 200
            and response['type'].split(';')[0].lower() == mime
            and len(audio) == reference['bytes'] and digest(audio) == reference['sha256'],
            'synthesized audio differs from the issued speech contract')


def verify_transcription(reference, wire):
    require(len(wire) <= 65536, 'transcription exceeds response bound')
    result = load_json(wire)
    require(type(result) is dict and 'error' not in result, 'invalid ASR result')
    text = result.get('text')
    require(isinstance(text, str) and re.findall(r'\w+', text.casefold()) ==
            re.findall(r'\w+', reference['speech']['input'].casefold()),
            'ASR did not recover the spoken sentence')
    # Both frozen clips are nonempty and use the native JSON token contract.
    usage = result.get('usage')
    require(type(usage) is dict and usage.get('type') == 'tokens' and
            all(type(usage.get(k)) is int and usage[k] > 0
                for k in ('input_tokens', 'output_tokens', 'total_tokens')) and
            usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'],
            'invalid ASR token usage')
    details = usage.get('input_token_details')
    require(type(details) is dict and
            all(type(details.get(k)) is int for k in ('audio_tokens', 'text_tokens')) and
            details['audio_tokens'] > 0 and details['text_tokens'] >= 15 and
            details['audio_tokens'] + details['text_tokens'] == usage['input_tokens'],
            'invalid ASR audio and text token usage')


def verify(reference, path):
    def data(name): return path.with_name(path.name + '-' + name).read_bytes()
    speech_request = data('speech-request.json')
    require(same_record(load_json(speech_request), reference['speech']), 'speech input changed')
    audio = data(filename(reference))
    speech = load_json(data('speech-http.json'))
    verify_speech(reference, audio, speech)
    upload, mime = multipart(audio, reference['asr_model'], filename(reference))
    receipt = load_json(data('transcription-http.json'))
    require(data('transcription-request.bin') == upload and receipt['request_sha256'] == digest(upload)
            and receipt['input_type'] == mime and speech['request_sha256'] == digest(speech_request),
            'ASR input differs from the synthesized clip')
    require(type(receipt['status']) is int and receipt['status'] == 200
            and receipt['type'].split(';')[0].lower() == 'application/json',
            'transcription HTTP response differs')
    verify_transcription(reference, data('transcription.json'))


def exercise(stage, prefix, reference):
    path = stage.output / prefix
    def write(name, data):
        with path.with_name(prefix + '-' + name).open('xb') as f:
            f.write(data)
    body = speech_body(reference)
    write('speech-request.json', body)
    accept = 'application/octet-stream' if 'request_sha256' in reference else None
    speech, audio = post(stage, prefix+'-speech', '/v1/audio/speech', 'application/json',
                         body, MAX_AUDIO, accept=accept)
    write('speech-http.json', json.dumps(speech).encode())
    write(filename(reference), audio)
    verify_speech(reference, audio, speech)
    upload, mime = multipart(audio, reference['asr_model'], filename(reference))
    write('transcription-request.bin', upload)
    transcription, wire = post(stage, prefix+'-asr', '/v1/audio/transcriptions', mime, upload, 65536)
    write('transcription.json', wire)
    write('transcription-http.json', json.dumps(dict(transcription, input_type=mime)).encode())
    verify(reference, path)
