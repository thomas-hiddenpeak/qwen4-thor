"""Verify actual SDK requests, issued prompt voices and Live audio over local TLS."""
import base64
from collections import Counter
from email import policy
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import wave

from tools.serve_audit.voice_lifecycle_business import CLIENTS, LEGACY, TARGET, VOICE
from tools.native_tts.utterance_acceptance import normalize

ROOT = Path(__file__).resolve().parents[2]


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fields(mime, raw):
    if mime.split(';')[0].strip().lower() == 'application/json':
        return json.loads(raw)
    require(mime.startswith('multipart/form-data;'), 'expected JSON or multipart form')
    msg = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: ' + mime.encode('ascii') + b'\r\n\r\n' + raw)
    require(msg.is_multipart() and not msg.defects, 'invalid multipart body')
    result = {}
    for part in msg.iter_parts():
        name = part.get_param('name', header='content-disposition')
        require(part.get_content_disposition() == 'form-data' and
                name and name not in result and not part.defects, 'invalid or duplicate form field')
        value = part.get_payload(decode=True)
        result[name] = (value.decode('utf-8') if part.get_filename() is None else
                        {'filename': part.get_filename(), 'sha256': digest(value)})
    return result


def session_request(voice):
    return dict(model='qwen3.8-flash-next', input=[], store=False,
                instructions='Immediately repeat the sentence spoken by the caller, in English. Say it only once.',
                audio=dict(format=dict(type='audio/pcm', rate=24000), output=dict(voice={'id': voice})),
                delegation=dict(type='client', acknowledgement_delay_ms=600000))


def session_audio(answer, voice, *, check_text=True):
    events = answer['events']
    kinds = [event['type'] for event in events]
    counts = Counter(kinds)
    require(answer['close_code'] == 1000 and 0 < len(events) < 2048 and
            counts['session.started'] == counts['session.closed'] == 1 and
            kinds[-1] == 'session.closed' and 'error' not in counts, 'Live terminal sequence differs')
    session = events[kinds.index('session.started')]['session']
    require(session.get('id') and session['audio']['output']['voice'] == {'id': voice},
            'Live started with a different registered voice')
    require(kinds.index('session.started') < kinds.index('session.output_audio.delta') <
            kinds.index('session.output_transcript.delta') < len(kinds)-1, 'Live audio order differs')
    def parts(kind):
        return [e['delta'] for e in events if e['type'] == kind]
    pcm = b''.join(base64.b64decode(chunk, validate=True)
                   for chunk in parts('session.output_audio.delta'))
    heard = ''.join(parts('session.input_transcript.delta'))
    said = ''.join(parts('session.output_transcript.delta'))
    require(3840 <= len(pcm) <= (4 << 20) and len(pcm) % 2 == 0 and any(pcm),
            'empty or incomplete Live PCM')
    require(heard and said, 'Live transcript absent')
    if check_text:
        require(normalize(heard) == normalize(TARGET) == normalize(said), 'Live transcript differs')
    return pcm, dict(session=session['id'], voice=voice, close_code=1000, events=dict(counts),
                     input=heard, output=said, bytes=len(pcm), pcm_sha256=digest(pcm))


class Clients:
    def __init__(self, out, endpoint, ca, keys, plan, deadline):
        self.out, self.endpoint, self.ca = Path(out), endpoint, str(ca)
        self.keys, self.plan, self.deadline = keys, plan, deadline
        self.http, self.sessions = [], []

    def run(self, sdk, script, config, live=False):
        require(sdk in CLIENTS, 'unregistered SDK')
        directory = self.plan['sdks'][sdk]
        version = sdk.split('-', 1)[1]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        if sdk.startswith('python-'):
            cmd = [directory, '-B', str(ROOT / (script + '.py'))]
            if live:
                env['PYTHONPATH'] = self.plan['websocket_dependency']
        else:
            cmd = [self.plan['sdk_node'], str(ROOT / (script + '.mjs'))]
            env['NODE_EXTRA_CA_CERTS'] = self.ca
        config.update(sdk_directory=directory, expected_version=version, version=version,
                      base_url=self.endpoint, ca=self.ca)
        timeout = min(150, self.deadline-time.monotonic())
        require(timeout > 0, 'prompt voice business deadline exceeded')
        return subprocess.run(cmd, input=json.dumps(config).encode(), capture_output=True,
                              timeout=timeout, env=env)

    def exchange(self, sdk, label, action, request, *, role='alpha', status=200, audio=None):
        require(len(self.http) < 20, 'prompt voice HTTP budget exceeded')
        stem = self.out / (sdk + '-' + label)
        wire = Path(str(stem)+'.wire')
        config = dict(request=request, action=action, output=str(wire), api_key=self.keys[role])
        if audio is not None:
            config['audio'] = dict(path=str(audio), sha256=digest(audio.read_bytes()))
        run = self.run(sdk, 'tools/native_tts/voice_sdk', config)
        Path(str(stem)+'.stderr').write_bytes(run.stderr)
        require(run.stdout, 'SDK process failed before an exchange: '+label)
        receipt = json.loads(run.stdout)
        Path(str(stem)+'.json').write_bytes(run.stdout)
        require(len(receipt['exchanges']) == 1, 'SDK exchange absent or replayed: '+label)
        ex, raw = receipt['exchanges'][0], wire.read_bytes()
        actual = Path(str(wire)+'.request').read_bytes()
        version = sdk.split('-', 1)[1]
        expected_method, path = {
            'voice_create': ('POST', '/audio/voices'), 'transcribe': ('POST', '/audio/transcriptions'),
            'chat': ('POST', '/chat/completions'),
            'voice_delete': ('DELETE', '/audio/voices/'+request.get('voice_id', ''))}[action]
        require((ex['method'], ex['url']) == (expected_method, self.endpoint+path) and
                ex['sdk_version'] == receipt['version'] == version and
                ex['sdk_language'].lower() == ('js' if sdk.startswith('node') else 'python') and
                digest(raw) == receipt['wire_sha256'] and digest(actual) == ex['request_sha256'],
                'SDK route, bytes or version differs: '+label)
        generic = sdk in LEGACY and action in ('voice_create', 'voice_delete')
        require(receipt['invocation'] == ('generic' if generic else 'named'), 'unexpected SDK method')
        row = dict(sdk=sdk, label=label, role=role, action=action, invocation=receipt['invocation'],
                   status=ex['status'], method=expected_method, path=path, request_sha256=digest(actual),
                   response_sha256=digest(raw), request_mime=ex['content_type'].split(';')[0])
        self.http.append(row)
        require(ex['status'] == status and receipt['ok'] == (status == 200) and
                run.returncode == (0 if status == 200 else 1), 'unexpected SDK result: '+str(row))
        value = json.loads(raw)
        if status == 200:
            require(receipt['result'] == value, 'typed SDK consumed a different response')
        else:
            require(receipt['error']['status'] == status and value.get('error'), 'missing API error')
        if action == 'voice_delete':
            require(not actual, 'delete unexpectedly included a body')
        else:
            expected = dict(request)
            if audio is not None:
                expected['file'] = {'filename': audio.name, 'sha256': config['audio']['sha256']}
            require(fields(ex['content_type'], actual) == expected, 'SDK request fields differ')
        return value

    def live(self, sdk, shared, clip):
        with wave.open(str(clip), 'rb') as source:
            require((source.getnchannels(), source.getsampwidth(), source.getframerate()) ==
                    (1, 2, 24000), 'incorrect input format')
            samples = source.readframes(source.getnframes())
        pcm = self.out / 'input.pcm'
        pcm.write_bytes(samples)
        result = self.run(sdk, 'tools/serve_live/prompt_voice_sdk',
            dict(session=session_request(shared), clip=str(pcm), clip_sha256=digest(samples),
                 api_key=self.keys['alpha']), live=True)
        (self.out/(sdk+'-live.stderr')).write_bytes(result.stderr)
        require(result.returncode == 0, 'Live SDK process failed: '+sdk)
        (self.out/(sdk+'-live.json')).write_bytes(result.stdout)
        answer = json.loads(result.stdout)
        require(answer['version'] == sdk.split('-',1)[1], 'Live SDK version differs')
        raw, row = session_audio(answer, shared, check_text=False)
        require(row['session'] not in (e['session'] for e in self.sessions), 'reused Live session ID')
        audio = self.out / (sdk+'-live.wav')
        with wave.open(str(audio), 'wb') as dest:
            dest.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            dest.writeframes(raw)
        asr = self.exchange(sdk, 'live-asr', 'transcribe',
            dict(model='qwen3-asr-0.6b', response_format='json'), audio=audio)
        row.update(sdk=sdk, independent_asr=asr['text'],
                   target_exact=all(normalize(text) == normalize(TARGET)
                                    for text in (row['input'], row['output'], asr['text'])))
        self.sessions.append(row)

    def business(self, clip):
        require(set(self.plan['sdks']) == set(CLIENTS), 'expected six registered SDKs')
        voices = {}
        for i, sdk in enumerate(CLIENTS):
            body = dict(type='prompt', name='Transit '+str(i+1),
                        prompt='An adult man speaking English in a calm, low, resonant voice.')
            if i != len(CLIENTS)-1:
                body['script_hint'] = TARGET
            if i % 2:
                body['model'] = 'auto'
            voice = self.exchange(sdk, 'create', 'voice_create', body)
            require(set(voice) == {'name', 'type', 'prompt', 'id', 'object', 'created_at'} and
                    VOICE.fullmatch(voice['id']) and voice['object'] == 'audio.voice' and
                    type(voice['created_at']) is int and voice['created_at'] > 0 and
                    all(voice[k] == body[k] for k in ('type', 'name', 'prompt')),
                    'saved public prompt voice metadata differs')
            require(voice['id'] not in voices.values(), 'duplicate issued voice ID')
            voices[sdk] = voice['id']
        shared = voices[CLIENTS[0]]
        self.exchange(CLIENTS[-1], 'peer-delete', 'voice_delete', dict(voice_id=shared),
                      role='beta', status=404)
        for sdk in (entry for entry in CLIENTS if entry not in LEGACY):
            self.live(sdk, shared, clip)
        for sdk, voice in voices.items():
            reply = self.exchange(sdk, 'delete', 'voice_delete', dict(voice_id=voice))
            require(reply == dict(id=voice, object='audio.voice.deleted', deleted=True),
                    'delete did not revoke issued voice')
        self.exchange(CLIENTS[0], 'already-deleted', 'voice_delete', dict(voice_id=shared), status=404)
        require(all(row['target_exact'] for row in self.sessions), 'Live transcript or independent ASR differs')
        return voices
