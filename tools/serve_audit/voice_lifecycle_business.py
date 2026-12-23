"""Check the owned voice lifecycle, original request fields and SDK attribution."""
import re
from urllib.parse import quote

from .producer_sdk_evidence import require

CLIENTS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
           'node-6.34.0', 'node-7.47.0')
LEGACY = frozenset(('python-2.8.1', 'python-2.33.0', 'node-6.34.0'))
TARGET = 'The blue train arrives at noon.'
BASE = 'qwen3-tts-12hz-1.7b-base'
ASR = 'qwen3-asr-0.6b'
TRACE = re.compile(r'req-[0-9a-f]{32}')
DIGEST = re.compile(r'[0-9a-f]{64}')
CONSENT = re.compile(r'cons_[0-9a-f]{32}')
VOICE = re.compile(r'voice_[0-9a-f]{32}')


def contract(action, fields):
    consents = '/v1/audio/voice_consents'
    if action == 'consent_create':
        return 'POST', consents, {}, fields
    if action == 'consent_list':
        return 'GET', consents, {k: str(v) for k, v in fields.items()}, None
    if action == 'voice_create':
        return 'POST', '/v1/audio/voices', {}, fields
    if action == 'voice_delete':
        return 'DELETE', '/v1/audio/voices/'+quote(fields['voice_id'], safe=''), {}, None
    if action == 'speech':
        return 'POST', '/v1/audio/speech', {}, fields
    if action == 'transcribe':
        return 'POST', '/v1/audio/transcriptions', {}, fields
    path = consents+'/'+quote(fields['consent_id'], safe='')
    if action == 'consent_update':
        return 'POST', path, {}, {'name': fields['name']}
    require(action in ('consent_delete', 'consent_retrieve'), 'Unknown voice action')
    return ('DELETE' if action == 'consent_delete' else 'GET'), path, {}, None


def check_exchange(row, sdk, role, action, fields, audio, status):
    method, path, query, body = contract(action, fields)
    if audio is not None:
        field = {'consent_create':'recording', 'voice_create':'audio_sample',
                 'transcribe':'file'}[action]
        body = {**body, field: audio}
    language, version = sdk.split('-', 1)
    invocation = ('generic' if sdk in LEGACY and action not in ('speech', 'transcribe')
                  else 'named')
    require((row['sdk'], row['sdk_version'], row['sdk_language'], row['invocation']) ==
            (sdk, version, 'js' if language == 'node' else 'python', invocation),
            'Voice SDK identity or method attribution differs')
    require((row['role'], row['method'], row['path'], row['query'], row['request'],
             row['status']) == (role, method, path, query, body, status),
            'Voice owner, route, request fields or status differs')
    require(TRACE.fullmatch(row['trace']) and DIGEST.fullmatch(row['request_sha256'])
            and DIGEST.fullmatch(row['response_sha256']), 'Missing voice wire identity')
    if audio is not None:
        require(row['request_mime']=='multipart/form-data', 'SDK did not upload multipart audio')
    if status != 200:
        require(isinstance(row['reply'], dict) and row['response_mime']=='application/json'
                and row['sdk_result'] is None and not row['sdk_ok'],
                'Failed SDK request returned a successful voice')
    elif action == 'speech':
        # Each pinned SDK requests binary transport for the named speech method.
        # The response_format field still selects the codec inside that body.
        require(row.get('request_accept') == 'application/octet-stream' and
                row['response_mime'] == 'application/octet-stream' and
                fields.get('response_format') == 'wav',
                'SDK speech request or response content negotiation differs')
        wave = row['audio']
        require(row['sdk_ok'] and isinstance(wave, dict)
                and row['sdk_result']=={'bytes':row['response_bytes'],'sha256':row['response_sha256']}
                and row['reply'] is None and wave['sha256']==row['response_sha256']
                and wave['rate']==24000 and 1920 <= wave['samples'] <= 200*1920
                and wave['peak']>.01 and wave['rms']>.0001,
                'SDK audio bytes, format or signal differs')
    else:
        require(row['sdk_ok'] and row['response_mime']=='application/json' and
                row['sdk_result']==row['reply'], 'Typed SDK result differs from HTTP JSON')


def scenario(sdk, index, role, peer, clips, exchange):
    tag = 'q4t-voice-'+str(index+1)
    traces = set()

    def ask(label, action, fields, *, as_role=role, clip=None, code=None):
        status = (400 if code in ('voice_consent_mismatch', 'voice_speaker_mismatch')
                  else 404 if code else 200)
        row = exchange(label, action, as_role, fields, clip, status)
        check_exchange(row, sdk, as_role, action, fields, clip, status)
        require(row['label']==label and row['trace'] not in traces,
                'Replayed voice request or incorrect stage')
        traces.add(row['trace'])
        if code:
            error = row['reply']
            require('id' not in error and error['error']['code']==code,
                    'Unexpected voice error or issued ID')
        return row

    consent_fields = {'name':tag+'-consent', 'language':'en'}
    if index == 0:
        ask('negated-consent','consent_create',consent_fields,
            clip=clips['negated'],code='voice_consent_mismatch')
    created = ask('consent','consent_create',consent_fields,clip=clips['consent'])['reply']
    consent = created['id']
    require(CONSENT.fullmatch(consent) and created == {
        'id':consent,'object':'audio.voice_consent','language':'en','name':consent_fields['name'],
        'created_at':created['created_at']} and type(created['created_at']) is int
        and created['created_at']>0,'Invalid consent metadata')
    binding = {'consent_id':consent}
    ask('foreign-consent','consent_retrieve',binding,as_role=peer,code='object_not_found')
    renamed = ask('rename','consent_update',dict(binding,name=tag+'-renamed'))['reply']
    require(renamed == dict(created,name=tag+'-renamed'), 'Consent rename changed identity')
    listed = ask('list','consent_list',{'limit':4})['reply']
    require(listed['data']==[renamed] and not listed['has_more'], 'Owned consent page differs')
    require(ask('read','consent_retrieve',binding)['reply']==renamed, 'Stored voice consent differs')
    sample = {'name':tag+'-sample','type':'audio_sample','consent':consent}
    if index == 0:
        ask('speaker-mismatch','voice_create',sample,clip=clips['different'],code='voice_speaker_mismatch')
    voice = ask('register','voice_create',sample,clip=clips['sample'])['reply']
    ident = voice['id']
    require(VOICE.fullmatch(ident) and voice == {'id':ident,'object':'audio.voice',
        'name':sample['name'],'type':'audio_sample','created_at':voice['created_at']}
        and type(voice['created_at']) is int and voice['created_at']>0,'Invalid voice metadata')
    speech = {'model':BASE,'voice':{'id':ident},'input':TARGET,'response_format':'wav'}
    ask('foreign-speech','speech',speech,as_role=peer,code='object_not_found')
    wave = ask('speech','speech',speech)
    generated = dict(file='speech.wav',content_type='audio/wav',bytes=wave['response_bytes'],
                     sha256=wave['response_sha256'])
    transcript = ask('asr','transcribe',{'model':ASR,'response_format':'json'},clip=generated)['reply']
    normalized = lambda s: re.findall(r'[a-z0-9]+',s.casefold())
    require(normalized(transcript['text'])==normalized(TARGET),'Independent unprompted ASR content differs')
    require(ask('revoke','consent_delete',binding)['reply']=={
        'id':consent,'object':'audio.voice_consent','deleted':True},'Consent revocation differs')
    ask('revoked-speech','speech',speech,code='object_not_found')
    require(ask('delete-voice','voice_delete',{'voice_id':ident})['reply']=={
        'id':ident,'object':'audio.voice.deleted','deleted':True},'Voice cleanup differs')
    ask('deleted-consent','consent_retrieve',binding,code='object_not_found')
    return dict(sdk=sdk,role=role,consent=consent,voice=ident,requests=len(traces),
                wave=generated,transcript=transcript['text'])
