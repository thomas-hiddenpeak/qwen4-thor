"""Run a stock SDK process and verify its parsed response against the bytes it actually exchanged."""
from email import policy
from email.parser import BytesParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

here=Path(__file__).resolve().parent
repo=here.parents[1]
original=repo.parent/'live-outbound-sip-src'
sys.path[:0]=[str(repo),str(original)]
from tools.native_tts.voice_service_acceptance import check_wave


def sha(data):return hashlib.sha256(data).hexdigest()


def describe(path):
    data=path.read_bytes()
    return dict(file=path.name,content_type='audio/wav',bytes=len(data),sha256=sha(data))


def request_body(raw,content_type):
    if not raw:return None
    if content_type.partition(';')[0]=='application/json':return json.loads(raw)
    assert content_type.partition(';')[0]=='multipart/form-data' and len(raw)<10*1024**2+65536
    message=BytesParser(policy=policy.default).parsebytes(
        ('Content-Type: '+content_type+'\r\n\r\n').encode()+raw)
    assert message.is_multipart()
    fields={}
    for part in message.iter_parts():
        name=part.get_param('name',header='content-disposition');data=part.get_payload(decode=True)
        assert name and name not in fields and not part.is_multipart()
        fields[name]=(dict(file=part.get_filename(),bytes=len(data),sha256=sha(data),content_type=part.get_content_type())
                      if part.get_filename() else data.decode('utf-8'))
    return fields


def exchange(out,plan,base,certificate,key,sdk,label,role,action,fields,clip,status):
    prefix=out/label
    output=prefix.with_suffix('.wire')
    assert out.is_relative_to(repo/'.q4t-work') and not output.exists()
    name,version=sdk.split('-',1)
    settings=dict(base_url=base,api_key=key,expected_version=version,action=action,request=fields,
                  ca=str(certificate),output=str(output))
    if clip is not None:
        settings['audio']=dict(path=str(clip),sha256=describe(clip)['sha256'])
    interpreter=plan['sdks'][sdk]
    env=dict(os.environ,NO_PROXY='*')
    if name=='python':
        command=[interpreter,'-I','-B',repo/'tools/native_tts/voice_sdk.py']
    else:
        assert name=='node'
        settings['sdk_directory']=interpreter
        env['NODE_EXTRA_CA_CERTS']=str(certificate)
        command=[plan['sdk_node'],repo/'tools/native_tts/voice_sdk.mjs']
    with prefix.with_suffix('.log').open('xb') as log:
        called=subprocess.run(command,cwd=repo,env=env,input=json.dumps(settings).encode(),
                              stdout=subprocess.PIPE,stderr=log,timeout=210)
    if not called.stdout.strip():
        raise RuntimeError('SDK produced no receipt: '+label)
    summary=json.loads(called.stdout)
    prefix.with_suffix('.sdk.json').write_bytes(called.stdout)
    assert summary['version']==version and len(summary['exchanges'])==1 and 'api_key' not in summary
    info=summary['exchanges'][0];uri=urlsplit(info['url']);origin=urlsplit(base)
    assert (uri.scheme,uri.netloc)==(origin.scheme,origin.netloc) and uri.scheme=='https' and uri.hostname=='127.0.0.1'
    raw=output.read_bytes();body=Path(str(output)+'.request').read_bytes()
    assert len(raw)==summary['wire_bytes'] and sha(raw)==summary['wire_sha256']
    assert len(body)==info['request_bytes'] and sha(body)==info['request_sha256']
    assert called.returncode==(0 if summary['ok'] else 1)
    headers=info['response_headers'];mime=headers['content-type'].partition(';')[0]
    audio=(check_wave(raw) if action=='speech' and info['status']==200 else None)
    reply=None if audio else json.loads(raw)
    packet=dict(sdk=sdk,label=label,role=role,invocation=summary['invocation'],sdk_language=info['sdk_language'],
                sdk_version=info['sdk_version'],trace=headers['x-request-id'],method=info['method'],
                path=uri.path,query=dict(parse_qsl(uri.query,strict_parsing=True)),
                request=request_body(body,info['content_type']),request_mime=info['content_type'].partition(';')[0],
                request_accept=info['accept'], request_sha256=sha(body),request_bytes=len(body),status=info['status'],response_mime=mime,
                reply=reply,response_sha256=sha(raw),response_bytes=len(raw),audio=audio,
                sdk_ok=summary['ok'],sdk_result=summary.get('result'),sdk_receipt_sha256=sha(called.stdout))
    prefix.with_suffix('.packet.json').write_text(json.dumps(packet,ensure_ascii=False,indent=2)+'\n')
    if info['status']!=status:
        raise ValueError(f"{label}: expected HTTP {status}, received {info['status']}, "
                         f"error code {reply.get('error',{}).get('code') if isinstance(reply,dict) else None}")
    return packet
