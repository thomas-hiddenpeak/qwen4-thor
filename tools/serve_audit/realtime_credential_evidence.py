"""Verify six SDKs' redacted Realtime credential responses and their WebSocket exchanges."""
from collections import Counter
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .realtime_credential_business import HIDDEN, ROUTES, TRANSLATION_GENERIC, TTL, parameters, secret_block

LEAD = 'python-3.55.1'
FINGERPRINT = re.compile(r'[0-9a-f]{64}')
REQUEST = re.compile(r'req-[0-9a-f]{32}')


def verify_issue(packet, kind, sdk, role, catalog, contract=None):
    row = packet['wire']
    resource = row['reply']
    parsed = packet['parsed']
    request = parameters(kind, sdk)
    operation = ('POST', ROUTES[kind])
    lang, version = sdk.split('-', 1)
    require((packet['kind'], packet['sdk'], packet['role']) == (kind, sdk, role)
            and (row['method'], row['path'], row['query'], row['status'], row['mime']) ==
            ('POST', '/v1'+operation[1], '', 200, 'application/json')
            and row['body'] == request and catalog.match(row, client=sdk) == operation,
            'Credential HTTP route, body, response status or owner differs')
    beta = 'assistants=v2' if kind in ('legacy','transcription') else None
    generic = kind == 'translation' and sdk in TRANSLATION_GENERIC
    require((row['sdk_language'], row['sdk_version'], row['beta']) ==
            ('js' if lang=='node' else lang, version, beta)
            and packet['accessor'] == ('generic' if generic else 'resource')
            and REQUEST.fullmatch(row['trace']) and FINGERPRINT.fullmatch(row['wire_sha256']),
            'Credential SDK identity, selector, request ID or wire digest differs')
    require('no-store' in {v.strip().lower() for v in (row['cache'] or '').split(',')}
            and isinstance(parsed, dict) and all(parsed.get(k)==v for k,v in resource.items()),
            'SDK decoded a different credential resource or caching was allowed')
    block = secret_block(resource, kind)
    since, until = packet['since'], packet['until']
    require(type(since) is int and type(until) is int and since<=until
            and type(block['expires_at']) is int and since+TTL<=block['expires_at']<=until+TTL
            and block['value']==secret_block(parsed, kind)['value']==HIDDEN
            and FINGERPRINT.fullmatch(packet['secret_sha256']) and 32<=packet['secret_bytes']<=200
            and 'ek_' not in json.dumps(packet), 'Credential lifetime, digest or redaction differs')
    if contract:
        require(contract.check_sdk(row, resource, client=sdk)[:2] == operation,
                'Issued response does not match its frozen upstream schema')
    session = resource['session'] if kind in ('standard','translation') else resource
    require(isinstance(session['id'],str) and session['id'], 'Missing issued session ID')
    if kind in ('standard','legacy'):
        expected = request if kind=='legacy' else request['session']
        modes = 'modalities' if kind=='legacy' else 'output_modalities'
        require(session['instructions']==expected['instructions'] and session[modes]==['text'],
                'Conversation credential lost its requested settings')
        if kind == 'legacy':
            require(session['temperature']==.75 and session['max_response_output_tokens']==64,
                    'Legacy credential lost response limits')
    elif kind == 'transcription':
        audio = session['input_audio_transcription']
        require((session['object'], session['input_audio_format'], audio['language']) ==
                ('realtime.transcription_session','pcm16','zh') and 'turn_detection' not in session
                and 'languages' not in audio, 'Legacy transcription credential reintroduced a missing setting')
    else:
        require(session['type']=='translation' and session['audio']['output']['language']=='en',
                'Translation credential lost the requested target language')
    return row


def translated_meaning(text):
    return bool(re.search(r'trad(?:e|es|ing)|transaction',text,re.I)
                and re.search(r'stagn|halt|standstill|stop|stall|froze|frozen|suspend|cease|slow|grind|ground',text,re.I))


def verify_redemption(issued, used, source_audio, translation_audio, match_transcript):
    kind, sdk = issued['kind'], issued['sdk']
    require((used['kind'],used['issuer'],used['sdk'],used['secret_sha256'],used['close_code']) ==
            (kind,sdk,'node-7.47.0',issued['secret_sha256'],1000) and used['business'] is (sdk==LEAD)
            and isinstance(used['session'],str) and used['session'], 'Socket used another grant or closed abnormally')
    events = used['events']
    require(bool(events) and events[0]['type']=='session.created'
            and all(e['id'] and e['type']!='error' for e in events), 'Socket lacked a valid created event')
    kinds = Counter(e['type'] for e in events)
    require(kinds['session.created']==1, 'Socket received multiple identities')
    if kind in ('standard','legacy'):
        p=parameters(kind,sdk)
        instruction=(p if kind=='legacy' else p['session'])['instructions']
        require(used['instructions_sha256']==hashlib.sha256(instruction.encode()).hexdigest(),
                'Socket received different conversation instructions')
        if sdk==LEAD:
            require(used['answer']=='42' and used['response'] and used['usage_tokens']>0 and kinds['response.done']==1,
                    'Model failed the arithmetic turn or usage was missing')
    elif kind=='transcription':
        require(used['language']=='zh','Socket lost transcription language')
        if sdk==LEAD:
            require(used['clip_sha256']==source_audio['sha256'] and used['item']
                    and match_transcript(used['transcript'],source_audio['expected_transcript'])
                    and kinds['conversation.item.input_audio_transcription.completed']==1,
                    'The uploaded project recording did not produce its actual transcript')
    else:
        require(used['language']=='en' and events[-1]['type']=='session.closed',
                'Translation socket did not finish cleanly in the requested language')
        if sdk==LEAD:
            require(used['clip_sha256']==translation_audio['sha256'] and '交易' in used['source']
                    and translated_meaning(used['english']) and translated_meaning(used['spoken'])
                    and FINGERPRINT.fullmatch(used['wav_sha256']) and used['pcm_bytes']>9600
                    and used['pcm_bytes']%2==0 and REQUEST.fullmatch(used['asr_trace'])
                    and kinds['session.output_audio.delta']>0 and 0<used['events_before_finish']<len(events),
                    'Translation did not produce independently transcribed speech')


def check_exchanges(issued_by_sdk, used_by_sdk, clients, roles, source_audio, translation_audio,
                    catalog, match_transcript, contract=None):
    require(set(issued_by_sdk)==set(used_by_sdk)==set(roles)==set(clients)
            and len(clients)==6, 'Incomplete credential SDK capture')
    traces, secrets, sessions = set(), set(), set()
    rows = []
    for sdk in clients:
        require(set(issued_by_sdk[sdk])==set(used_by_sdk[sdk])==set(ROUTES),
                'Missing or unexpected credential audience')
        for kind in ROUTES:
            grant=issued_by_sdk[sdk][kind]
            socket=used_by_sdk[sdk][kind]
            row=verify_issue(grant,kind,sdk,roles[sdk],catalog,contract)
            verify_redemption(grant,socket,source_audio,translation_audio,match_transcript)
            require(row['trace'] not in traces and grant['secret_sha256'] not in secrets
                    and socket['session'] not in sessions,'A request, grant or socket was counted twice')
            traces.add(row['trace']); secrets.add(grant['secret_sha256']); sessions.add(socket['session'])
            rows.append((sdk,row))
    require(len(rows)==len(traces)==len(secrets)==len(sessions)==24,
            'Expected 24 independently issued and redeemed grants')
    return rows
