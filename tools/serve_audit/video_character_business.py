"""Verify video-character reference uploads, SDK decoding, client isolation and cross-version rereads."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import os

from .producer_sdk_evidence import require

INVALID = b'unplayable'
def sha(data):
    return hashlib.sha256(data).hexdigest()


def name_for(sdk):
    if sdk=='python-3.55.1':
        return '影'*79+'路'
    return '项目机器人 · '+sdk


def execute_reader(runtime,sdk,base,ca,owner,peer,clip,clip_sha,previous):
    actor=Path(__file__).with_name('video_character_reader.py')
    command=[runtime,'-I','-B',actor] if sdk.startswith('python-') else ['node',actor.with_suffix('.mjs'),runtime]
    job=dict(sdk=sdk,base=base,owner=owner,peer=peer,ca=str(ca),clip=str(clip),clip_sha256=clip_sha,
             name=name_for(sdk),previous=previous,boundaries=(sdk=='python-3.55.1'))
    env=dict(os.environ,NODE_EXTRA_CA_CERTS=str(ca))
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED',None)
    proc=subprocess.run(command,input=json.dumps(job),cwd=actor.parent,text=True,capture_output=True,
                        env=env,timeout=90)
    if proc.returncode:
        # Request failures may contain headers. Only reveal the local exception class/location.
        tail=[s for s in proc.stderr.splitlines() if
              re.match(r'^(  File |[A-Za-z\.]+Error\b|    at file:)',s)]
        clean='\n'.join(tail[-4:]).replace(owner,'[redacted]').replace(peer,'[redacted]')
        raise RuntimeError(sdk+' video character request failed: '+clean[:700])
    require(owner not in proc.stdout and peer not in proc.stdout,'Reader exposed a private credential')
    return json.loads(proc.stdout)


def check_actor(result, sdk, previous, clip_digest, clip_bytes, catalog, contract=None):
    asset=result['asset']
    require(result['sdk']==sdk and set(asset)=={'created_at','id','name'} and asset['name']==name_for(sdk)
            and re.fullmatch(r'char_[0-9a-f]{32}',asset['id']) and type(asset['created_at'])==int
            and asset['created_at']>0,'Invalid stored or decoded video character reference')
    language,version=sdk.split('-',1)
    accessor='generic' if sdk=='python-2.8.1' else 'resource'
    expected=[('owner','POST',200,asset,None),('owner','GET',200,asset,None),('peer','GET',404,asset,None)]
    if previous:expected.append(('owner','GET',200,previous,None))
    if sdk=='python-3.55.1':
        expected.extend([('owner','POST',400,asset,'name'),('owner','POST',400,asset,'video')])
    require(len(expected)==len(result['rows']),'Unexpected video character request count')
    seen=set()
    for row,(role,method,status,target,invalid) in zip(result['rows'],expected):
        route='/videos/characters' if method=='POST' else '/videos/characters/{character_id}'
        path='/v1/videos/characters'+('' if method=='POST' else '/'+target['id'])
        require((row['role'],row['method'],row['path'],row['query'],row['status'],row['mime'])==
                (role,method,path,'',status,'application/json') and catalog.match(row,client=sdk)==(method,route),
                'Incorrect resource, owner or HTTP status')
        require((row['sdk_language'],row['sdk_version'],row['accessor'])==
                ('js' if language=='node' else language,version,accessor) and re.fullmatch(r'req-[0-9a-f]{32}',row['trace'])
                and row['trace'] not in seen and re.fullmatch(r'[0-9a-f]{64}',row['reply_sha256'])
                and re.fullmatch(r'[0-9a-f]{64}',row['request_sha256']),'Missing real SDK or capture identity')
        seen.add(row['trace'])
        if method=='POST':
            content=dict(filename='reference.mp4',mime='video/mp4',bytes=len(INVALID) if invalid=='video' else clip_bytes,
                         sha256=sha(INVALID) if invalid=='video' else clip_digest)
            name='影'*81 if invalid=='name' else name_for(sdk)
            require(row['form']==dict(name=name,video=content) and row['request_bytes']>content['bytes'],
                    'The actual multipart file or character name differs')
        else:
            require(row['form'] is None and row['request_bytes']==0 and row['request_sha256']==sha(b''),
                    'Unexpected character read request body')
        if status==200:
            require(row['parsed']==row['reply']==target,'Parsed character does not match its original resource')
        else:
            require(row.get('error_status')==status and row['reply']['error']['code']==row['error_code']
                    and 'parsed' not in row and not {'created_at','name','id'}.intersection(row['reply']),
                    'Invalid character input or cross-tenant read exposed a resource')
        if contract:
            require(contract.check_sdk(row,row['reply'],client=sdk)[:2]==(method,route),
                    'Video character JSON error or success failed its upstream schema')
    return seen
