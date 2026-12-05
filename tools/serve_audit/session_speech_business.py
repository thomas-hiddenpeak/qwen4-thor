"""Bind SDK Agent events and Speech bytes to an issued release and the actual audio upload."""
import base64
from email import policy
from email.parser import BytesParser
import hashlib
import json
import re

from tools.native_tts.builtin_voice_business import TEXT, audio_measure, content_matches
from .agent_registry_business import GENERIC, MODEL
from .producer_sdk_evidence import require


CREATE = '/agents/sessions'
SUBSCRIBE = '/agents/sessions/{session_id}/events'
SPEECH = '/audio/speech'
TRANSCRIPTION = dict(model='qwen3-asr-0.6b', response_format='json')
UTTERANCE = dict(model='qwen3-tts-12hz-1.7b-customvoice', input=TEXT, voice='serena',
                 response_format='wav', speed=1.0, stream_format='sse')
CONTROL = dict(model=MODEL, temperature=0, max_completion_tokens=64,
               messages=[{'role': 'user', 'content': 'Compute 17 + 25. Reply only with the decimal number.'}])


def session_body(publication):
    doc = {key: publication[key] for key in ('publication_revision', 'primary')}
    return dict(environment={'type': 'none'}, stream=True,
                agent={'model': MODEL, 'reasoning': {'effort': 'none'},
                       'instructions': 'Look up the requested field in the supplied q4t release record. Answer with just the integer.'},
                input='Return publication_revision from this actual release record.\n' + json.dumps(doc))


def structured_body(publication):
    payload = session_body(publication)
    payload['agent']['instructions'] = 'Read the release record and return the requested field in the provided JSON format.'
    payload['agent']['text'] = {'format': {'type': 'json_schema', 'schema': {
        'type': 'object', 'properties': {'publication_revision': {'type': 'integer'}},
        'required': ['publication_revision'], 'additionalProperties': False}}}
    return payload


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def frames(raw, *, identified):
    require(0 < len(raw) <= 2 << 20, 'unbounded or empty SSE')
    parts = raw.decode().replace('\r\n', '\n').split('\n\n')
    require(parts.pop() == '', 'incomplete SSE frame')
    values = []
    ids = set()
    expected = {'event', 'data', 'id'} if identified else {'event', 'data'}
    for frame in parts:
        lines = [line.partition(': ') for line in frame.splitlines() if line and not line.startswith(':')]
        if not lines:
            continue
        fields = {key: value for key, _, value in lines}
        require(len(lines) == len(expected) and set(fields) == expected and all(sep for _, sep, _ in lines),
                'incorrect SSE fields')
        event = json.loads(fields['data'])
        require(isinstance(event, dict) and event['type'] == fields['event'], 'SSE event type differs')
        if identified:
            key = event['event_id']
            require(key and key == fields['id'] and key not in ids, 'duplicated or incorrect Agent event ID')
            ids.add(key)
        values.append(event)
    require(values, 'missing event stream')
    return values


def agent_turn(actor, response):
    events = frames(response, identified=True)
    types = [e['type'] for e in events]
    require(actor['events'] == events and len(events) <= 256 and types[0] == 'agent.session.created' and
            types[-1] == 'agent.session.idle' and types.count('agent.session.idle') == 1 and
            types.count('agent.session.created') == types.count('agent.session.turn.completed') == 1,
            'typed Agent events or terminal differ')
    first, last = events[0]['session'], events[-1]['session']
    sid = first['id']
    completed = next(e for e in events if e['type'] == 'agent.session.turn.completed')
    tid = completed['turn_id']
    answer = ''.join(e['delta'] for e in events if e['type'] == 'agent.session.turn.output_text.delta')
    text_done = [e['text'] for e in events if e['type'] == 'agent.session.turn.output_text.done']
    require(last['id'] == sid and last['status'] == 'idle' and completed['turn']['id'] == tid and
            completed['turn']['status'] == 'completed' and completed['usage']['output_tokens'] > 0 and
            all(e.get('session_id', e.get('session', {}).get('id')) == sid for e in events) and
            all(e.get('turn_id', tid) == tid for e in events) and text_done == [answer],
            'Agent identity, turn usage or text differs')
    expected = dict(session=sid, turn=tid, text=answer) if actor['named'] else None
    require(actor['final'] == expected, 'named Agent result disagrees with its wire')
    return sid, tid, len(events), answer


def agent_result(actor, response, revision):
    sid, tid, count, answer = agent_turn(actor, response)
    require(answer.strip() == str(revision), 'Agent release answer differs')
    return sid, tid, count


def speech_result(actor, response):
    values = frames(response, identified=False)
    require(len(values) > 1 and all(v['type'] == 'speech.audio.delta' for v in values[:-1]) and
            values[-1]['type'] == 'speech.audio.done', 'missing Speech audio or terminal')
    wav = b''.join(base64.b64decode(v['audio'], validate=True) for v in values[:-1])
    usage = values[-1]['usage']
    require(all(type(usage[k]) is int and usage[k] > 0 for k in ('input_tokens', 'output_tokens', 'total_tokens'))
            and usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'], 'invalid Speech usage')
    require(actor['speech_sha256'] == digest(response) and actor['wav_sha256'] == digest(wav),
            'SDK byte response or reconstructed audio differs')
    return wav, len(values), usage


def check_upload(content_type, request, wav):
    message = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: ' + content_type.encode('ascii') + b'\r\n\r\n' + request)
    require(message.is_multipart() and len(request) <= 2 << 20, 'missing bounded ASR form')
    fields = {}
    for part in message.iter_parts():
        key = part.get_param('name', header='content-disposition')
        require(key not in fields, 'duplicate ASR input')
        if key == 'file':
            require(part.get_filename() == 'speech.wav' and part.get_content_type() == 'audio/wav',
                    'wrong ASR filename or media')
        fields[key] = part.get_payload(decode=True)
    require(fields == {**{k: v.encode() for k, v in TRANSCRIPTION.items()}, 'file': wav},
            'ASR input differs from the streamed WAV or includes an extra prompt')


def verify_protocol(actor, packets, publication, *, control):
    rows = actor['requests']
    sdk = actor['sdk']
    lang, version = sdk.split('-', 1)
    require(len(rows) == len(packets) == 4 + int(control) and actor['named'] == (sdk not in GENERIC)
            and (lang != 'python' or actor['strict'] is True), 'wrong SDK interface or request count')
    sid, tid, agent_count, answer = agent_turn(actor, packets[0][1])
    paths = [CREATE, CREATE + '/' + sid, SPEECH, '/audio/transcriptions']
    methods = ['POST', 'GET', 'POST', 'POST']
    mime = ['text/event-stream', 'application/json', 'text/event-stream', 'application/json']
    status = [201, 404, 200, 200]
    roles = ['owner', 'peer', 'owner', 'owner']
    if control:
        paths.append('/chat/completions')
        methods.append('POST')
        mime.append('application/json')
        status.append(200)
        roles.append('owner')
    for i, row in enumerate(rows):
        require((row['path'], row['method'], row['media'], row['status'], row['role']) ==
                ('/v1' + paths[i], methods[i], mime[i], status[i], roles[i]) and not row['query'] and
                row['lang'] == ('python' if lang == 'python' else 'js') and row['version'] == version and
                re.fullmatch(r'req-[0-9a-f]{32}', row['trace']), 'SDK HTTP method, tenant, media or version differs')
    require(len({r['trace'] for r in rows}) == len(rows) and all(r['beta'] == 'agents=v1' for r in rows[:2]),
            'duplicate request ID or incorrect Agents negotiation')
    require(json.loads(packets[0][0]) == session_body(publication) and packets[1][0] == b'' and
            json.loads(packets[2][0]) == UTTERANCE, 'original Agent or Speech request differs')
    require(actor['error'] == dict(kind='NotFoundError', code='object_not_found') and
            json.loads(packets[1][1])['error']['code'] == actor['error']['code'], 'peer isolation error differs')
    wav, speech_count, usage = speech_result(actor, packets[2][1])
    audio = audio_measure(wav)
    check_upload(rows[3]['request_media'], packets[3][0], wav)
    require(actor['transcript'] == json.loads(packets[3][1])['text'] and content_matches(actor['transcript']),
            'transcribed words differ from generated speech')
    if control:
        reply = json.loads(packets[4][1])
        require(json.loads(packets[4][0]) == CONTROL and reply['choices'][0]['message']['content'] ==
                actor['control'] and actor['control'].strip() == '42', 'independent Chat differs')
    else:
        require(actor['control'] is None, 'unexpected control answer')
    return dict(sdk=sdk, named=actor['named'], session=sid, turn=tid, agent_answer=answer,
                exact_release_answer=answer.strip() == str(publication['publication_revision']), create_trace=rows[0]['trace'],
                speech_trace=rows[2]['trace'], peer_trace=rows[1]['trace'], asr_trace=rows[3]['trace'],
                agent_events=agent_count, speech_events=speech_count, speech_usage=usage, audio=audio,
                transcript=actor['transcript'])


def verify(actor, packets, publication, *, control):
    result = verify_protocol(actor, packets, publication, control=control)
    require(result['exact_release_answer'], 'Agent release answer differs')
    return result
