"""Generate PCM WAVE containers, without speech, service calls or decoding."""
from pathlib import Path
import base64
import hashlib
import json
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())


def wave(size):
    n = size - 44
    prefix = struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',size-8,b'WAVE',b'fmt ',16,
                         1,1,16000,16000,1,8,b'data',n)
    return base64.b64encode(prefix + b'\x80' * n).decode()


def clip(data, fmt='wav'):
    return dict(type='input_audio',input_audio=dict(data=data,format=fmt))


def row(*parts,role='user'):
    return dict(role=role,content=list(parts))


def inputs():
    data = wave(64)
    a = clip(data)
    text = dict(type='text',text='count')
    image = dict(type='image_url',image_url=dict(url='data:image/png;base64,iVBORw0KGgo='))
    for k,parts in [
        ('none',[row(text)]),('one',[row(text,a)]),('two',[row(a,a)]),
        ('markers',[row(dict(a,prompt_cache_breakpoint=dict(mode='explicit')),text)]),
        ('one-pad',[row(clip(wave(65)))]),('no-pad',[row(clip(wave(66)))]),
        ('eight',[row(*([a]*8))]),('nine',[row(*([a]*9))]),
        ('split-eight',[row(*([a]*4)),row(*([a]*4))]),
        ('split-nine',[row(*([a]*4)),row(*([a]*5))]),
        ('eight-messages',[row(text,a)]*8),('nine-messages',[row(text,a)]*9),
        ('eight-plus-eight',[row(*([a,image]*8))]),('nine-plus-one',[row(image,*([a]*9))]),
        ('assistant',[row(a,role='assistant')]),('system',[row(a,role='system')]),
        ('null-data',[row(clip(None))]),('empty',[row(clip(''))]),
        ('omit-format',[row(dict(type='input_audio',input_audio=dict(data=data)))]),
        ('null-format',[row(clip(data,None))]),('too-many-pads',[row(clip(data[:-3]+'==='))]),
        ('bad-length',[row(clip(data[:-1]))]),('start-pad',[row(clip('='+data[1:]))]),
        ('spaced',[row(clip(' '+data[1:]))]),('newline',[row(clip(data+'\n'))]),
        ('url-alphabet',[row(clip(data[:-4]+'-w=='))]),('utf8',[row(clip('水'+data[1:]))]),
        ('tail-2',[row(clip(data[:-3]+'B=='))]),('tail-1',[row(clip(wave(65)[:-2]+'B='))]),
        ('data-url',[row(clip('data:audio/wav;base64,'+data))]),
        ('bad-later',[row(a,text),row(a,clip(data[:-3]+'B=='))]),
    ]:
        yield k,dict(messages=parts)
    def chunk(name, data):
        return name + struct.pack('<I',len(data)) + data + (b'\x00' if len(data)%2 else b'')
    def riff(*chunks):
        content=b'WAVE'+b''.join(chunks)
        return b'RIFF'+struct.pack('<I',len(content))+content
    fmt=chunk(b'fmt ',struct.pack('<HHIIHH',1,1,16000,16000,1,8))
    pcm=chunk(b'data',b'abc')
    junk=chunk(b'JUNK',b'')
    ext=struct.pack('<HHIIHHHHI',0xfffe,1,16000,16000,1,8,22,8,0)+bytes.fromhex('0100000000001000800000aa00389b71')
    for key,fmt_name,raw in [
        ('one-pad-even','wav',base64.b64decode(wave(68))),
        ('padded-odd','wav',riff(fmt,pcm)),('chunks','wav',riff(junk,pcm,fmt,junk)),
        ('extensible','wav',riff(chunk(b'fmt ',ext),pcm)),
        ('ext-bad-guid','wav',riff(chunk(b'fmt ',ext[:-1]+b'X'),pcm)),
        ('ext-short','wav',riff(chunk(b'fmt ',ext[:38]),pcm)),
        ('ext-bad-cb','wav',riff(chunk(b'fmt ',ext[:16]+b'\x10'+ext[17:]),pcm)),
        ('empty-data','wav',riff(fmt,chunk(b'data',b''))),
        ('missing-data','wav',riff(fmt)),('no-fmt','wav',riff(pcm)),
        ('two-fmt','wav',riff(fmt,fmt,pcm)),('two-data','wav',riff(fmt,pcm,pcm)),
        ('bad-riff-size','wav',riff(fmt,pcm)+b'x'),('short-last','wav',riff(fmt,pcm,b'x')),
        ('truncated','wav',riff(fmt,pcm[:-2])),('short-fmt','wav',riff(chunk(b'fmt ',b'x'),pcm)),
        ('limit-chunks','wav',riff(fmt,junk*4094,pcm)),('over-chunks','wav',riff(fmt,junk*4095,pcm)),
        ('zero-tag','wav',riff(chunk(b'fmt ',bytes(16)),pcm)),
        ('mp3-id3','mp3',b'ID3'+bytes(9)),('mp3-mpeg','mp3',bytes.fromhex('fffb')+bytes(10)),
        ('short','mp3',b'ID3'+bytes(8)),('adts','mp3',bytes.fromhex('fff1')+bytes(10)),
        ('ftyp','mp3',b'ID3xftyp'+bytes(4)),('unknown','mp3',bytes(12)),
        ('declared-wav','wav',b'ID3'+bytes(9)),('declared-mp3','mp3',riff(fmt,pcm))]:
        yield key,dict(messages=[row(clip(base64.b64encode(raw).decode(),fmt_name))])
    cap = 25<<20
    for size in (cap-1,cap,cap+1):
        yield 'aggregate-'+str(size),dict(messages=[row(clip(wave(10<<20))),row(clip(wave(size-(10<<20))))])
    yield 'single-over',dict(messages=[row(clip(wave(cap+1)))])


def page(body, original):
    data=[]
    for i,m in enumerate(body['messages']):
        parts=m['content']
        row=dict(id=f'chatmsg_{i}',role=m['role'],content_parts=parts,
                 content=''.join(p.get('text','') for p in parts) or None)
        if original:
            row['original_content_parts']=parts
        data.append(row)
    return dict(object='list',data=data,first_id=data[0]['id'],last_id=data[-1]['id'],has_more=False)


def compare(phase):
    sys.path[:0]=[str(ROOT),str(ROOT/'docs/evidence/serve-assistant-history-relations-20261216')]
    from relations import schemas
    from tools.serve_protocol.check_contract import Validator,load_validators
    from tools.ci.selected_unit import schema_versions_match
    from tools.serve_chat_storage.python_client import stored_messages_validator
    from jsonschema import Draft202012Validator
    assert schema_versions_match()
    before = phase in ("before","extra")
    result={}
    known=json.loads((HERE/'before.json').read_bytes()) if phase=='extra' else {}
    probe=HERE/'probe'
    if before:
        assert hashlib.sha256(probe.read_bytes()).hexdigest()==json.loads((HERE/'probe-build.json').read_bytes())['sha256']
    else:
        prior=json.loads((HERE/'extra.json').read_bytes())
    validators={n:Validator(s) for n,s,_ in schemas(ROOT/'docs')}
    plain=Draft202012Validator(validators['text'].schema)
    validators.update({'helper':stored_messages_validator()})
    other=load_validators()
    validators.update({'ref-'+name:other[name] for name in ['chat','preflight']})
    mismatch={}
    for key,body in inputs():
        raw=json.dumps(body,separators=(',',':')).encode()
        sha=hashlib.sha256(raw).hexdigest()
        if key in known:
            assert known[key]['input']==sha
            result[key]=known[key]
            continue
        if before:
            proc=subprocess.run([probe],input=raw+b'\n',capture_output=True,check=True,timeout=20)
            assert not proc.stderr
            native=proc.stdout.decode().strip()
        else:
            assert sha==prior[key]['input']
            native=prior[key]['native']
        active = dict(input=sha,native=native,checks={})
        media='plus' in key
        if not media:active['standard']=plain.is_valid(body)
        for name,v in validators.items():
            if media and name in ('text','messages'):continue
            for source in ([False,True] if name in ('stored','application','helper') else [None]):
                sample=page(body,source) if source is not None else (dict(request=body) if 'preflight' in name else body)
                code=name+('-original' if source else '')
                good=v.is_valid(sample)
                active['checks'][code]=good
                if good != native.startswith('200 '):
                    mismatch.setdefault(code,[]).append(key)
        result[key]=active
        print(key,native,flush=True)
    print('matrix',len(result),sum(len(r['checks']) for r in result.values()),
          sum(r['native'].startswith('200 ') for r in result.values()),'differences',mismatch,flush=True)
    (HERE/(phase+'.json')).open('x').write(json.dumps(result,indent=2)+'\n')
    if not before:assert not mismatch


if __name__=='__main__':
    compare(sys.argv[1])
