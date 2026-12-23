"""Issue, verify and redeem stock SDK credentials without persisting bearer values."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from .producer_sdk_evidence import require

MODEL = 'qwen3.8-flash-next'
ASR = 'qwen3-asr-0.6b'
TTL = 180
HIDDEN = '[redacted client secret]'
ROUTES = {
    'standard':'/realtime/client_secrets',
    'legacy':'/realtime/sessions',
    'transcription':'/realtime/transcription_sessions',
    'translation':'/realtime/translations/client_secrets',
}
TRANSLATION_GENERIC = {'python-2.8.1','python-2.33.0','node-6.34.0'}


def parameters(kind, sdk):
    instructions = f'Answer the arithmetic question using only the resulting integer. Session for {sdk}.'
    lifetime = dict(anchor='created_at',seconds=TTL)
    if kind == 'standard':
        return dict(expires_after=lifetime,session=dict(type='realtime',model=MODEL,
            instructions=instructions,output_modalities=['text']))
    if kind == 'legacy':
        return dict(model=MODEL,modalities=['text'],instructions=instructions,temperature=.75,
            turn_detection=None,max_response_output_tokens=64,client_secret={'expires_after':{'seconds':TTL}})
    if kind == 'transcription':
        return dict(input_audio_format='pcm16',input_audio_transcription=dict(model=ASR,language='zh'),
                    client_secret={'expires_at':lifetime})
    require(kind == 'translation','Unknown credential audience')
    return dict(expires_after=lifetime,session=dict(model='gpt-realtime-translate',audio={
        'input':{'transcription':{'model':'gpt-realtime-whisper'}},'output':{'language':'en'}}))


@contextmanager
def reader(sdk, runtime, base, ca, key, errors):
    lang, version = sdk.split('-',1)
    script = Path(__file__).with_name('realtime_credential_reader.py')
    cmd = [runtime,'-I','-B',script] if lang == 'python' else ['node',script.with_suffix('.mjs'),runtime]
    env = dict(os.environ,NODE_EXTRA_CA_CERTS=str(ca))
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED',None)
    proc = subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,env=env,text=True)
    def send(value):
        proc.stdin.write(json.dumps(value)+'\n')
        proc.stdin.flush()
        data = proc.stdout.readline(1<<20)
        require(data.endswith('\n'),'Incomplete local SDK response')
        return json.loads(data)
    try:
        require(send(dict(version=version,base=base,ca=str(ca),key=key)) == {'version':version},
                'Different installed SDK version')
        yield send
    finally:
        proc.stdin.close()
        try:
            code = proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait()
            raise
        require(code == 0,'Local credential reader failed')


def secret_block(obj, kind):
    return obj if kind in ('standard','translation') else obj['client_secret']


def public_receipt(packet, kind, sdk, role, catalog, contract=None):
    row = packet['wire']
    expected = parameters(kind,sdk)
    path = ROUTES[kind]
    require((row['method'],row['path'],row['query'],row['body'],row['mime'],row['status']) ==
            ('POST','/v1'+path,'',expected,'application/json',200) and
            catalog.match(row,client=sdk) == ('POST',path), 'Credential request or HTTP disposition changed')
    language, version = sdk.split('-',1)
    require((row['sdk_language'],row['sdk_version']) == ('js' if language=='node' else language, version)
            and re.fullmatch(r'req-[0-9a-f]{32}',row['trace']) and re.fullmatch(r'[0-9a-f]{64}',row['wire_sha256']),
            'SDK header or request identity changed')
    require('no-store' in {v.strip().lower() for v in (row['cache'] or '').split(',')},
            'Cacheable client secret response')
    generic = kind == 'translation' and sdk in TRANSLATION_GENERIC
    require(packet['accessor'] == ('generic' if generic else 'resource'), 'Wrong stock SDK accessor')
    raw, parsed = row['reply'], packet['parsed']
    require(isinstance(raw,dict) and isinstance(parsed,dict) and all(parsed.get(k)==v for k,v in raw.items()),
            'Decoded SDK credential differs from the wire response')
    secret = secret_block(raw,kind)
    token,expires = secret['value'],secret['expires_at']
    require(isinstance(token,str) and token.startswith('ek_') and 32<=len(token)<=200 and token.isascii(),
            'Invalid temporary credential format')
    require(type(expires) is int and packet['since']+TTL<=expires<=packet['until']+TTL,
            'Credential expiry differed from the requested duration')
    resource = raw['session'] if kind in ('standard','translation') else raw
    if kind == 'standard':
        require(resource['type']=='realtime' and resource['instructions']==expected['session']['instructions']
                and resource['output_modalities']==['text'],'Incorrect Realtime grant settings')
    elif kind == 'legacy':
        require(resource['object']=='realtime.session' and resource['temperature']==.75
                and resource['instructions']==expected['instructions'] and resource['modalities']==['text']
                and resource['max_response_output_tokens']==64,'Incorrect legacy conversation settings')
    elif kind == 'transcription':
        require(resource['object']=='realtime.transcription_session' and resource['input_audio_format']=='pcm16'
                and resource['input_audio_transcription']['language']=='zh' and 'turn_detection' not in resource
                and 'languages' not in resource['input_audio_transcription'],
                'Incorrect legacy transcription settings')
    else:
        require(resource['type']=='translation' and resource['audio']['output']['language']=='en',
                'Incorrect translation grant settings')
    if contract:
        require(contract.check_sdk(row,raw,client=sdk)[:2] == ('POST',path),
                'Credential response differs from the upstream operation')
    public = deepcopy(packet)
    for obj in (public['wire']['reply'],public['parsed']):
        block = secret_block(obj,kind)
        require(block['value']==token,'SDK lost the temporary secret')
        block['value']=HIDDEN
    public.update(role=role,kind=kind,sdk=sdk,secret_sha256=hashlib.sha256(token.encode()).hexdigest(),
                  secret_bytes=len(token))
    encoded = json.dumps(public)
    require(token not in encoded and 'ek_' not in encoded,'Credential escaped redaction')
    return public, token
