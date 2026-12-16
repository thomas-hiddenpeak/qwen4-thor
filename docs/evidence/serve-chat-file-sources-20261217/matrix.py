"""Exercise Chat file admission up to source resolution, without a renderer."""
import base64, gzip, hashlib, json, struct, subprocess, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())
CID='chatcmpl_local'


def encode(raw):
    return base64.b64encode(raw).decode()


def part(**fields):
    return dict(type='file', file=fields)


def user(*parts, role='user'):
    return dict(role=role, content=list(parts))


def inputs(large=False):
    pdf=encode(b'%PDF-1.7\n')
    a=part(file_id='file_example')
    b=part(file_data=pdf)
    i=dict(type='image_url',image_url=dict(url='data:image/png;base64,iVBORw0KGgo='))
    for key, rows in [
        ('one',[user(a)]), ('inline',[user(b)]), ('cache',[user(dict(b,prompt_cache_breakpoint=dict(mode='explicit')))]),
        ('role-assistant',[user(a,role='assistant')]), ('role-system',[user(b,role='system')]),
        ('31',[user(*[a]*31)]),('32',[user(*[a]*32)]),('33',[user(*[a]*33)]),
        ('split32',[user(*[a]*20),user(*[b]*12)]),('split33',[user(*[b]*13),user(*[a]*20)]),
        ('plus-image',[user(*[a]*31,i)]),('too-many-plus-image',[user(*[a]*32,i)]),
        ('mixed',[user(*[a]*24),user(*[i]*8)]),('mixed-over',[user(*[a]*25),user(*[i]*8)]),
        ('later',[user(b),user(part(file_data='AAB=',filename='test.pdf'))]),
    ]:
        yield key,dict(messages=rows)
    for k, file in [
        ('empty',{}),('bad-id',dict(file_id='file/A')),('missing',dict(file_id=None)),
        ('null',dict(file_data=None)),('both',dict(file_id='file',file_data=pdf)),
        ('url',dict(file_url='https://q4t.invalid/file.pdf')),('badname',dict(file_id='f',filename='a\nb')),
        ('empty-name',dict(file_id='f',filename='')),('namelimit',dict(file_id='f',filename='中'*341+'x')),
        ('nameover',dict(file_id='f',filename='中'*341+'xy')),('idlimit',dict(file_id='a'*128)),
        ('idover',dict(file_id='a'*129)),('other',dict(file_id='f',foo='x')),
        ('magic',dict(file_data=pdf,filename='file.mov')),('extension',dict(file_data='eA==',filename='a.PDF')),
        ('video-mime',dict(file_data='data:video/mp4;base64,eA==',filename='a.PDF')),
        ('video-name',dict(file_data='data:application/pdf;base64,eA==',filename='a.mp4')),
        ('raw-not-pdf',dict(file_data='eA==')),
    ]:
        yield k, dict(messages=[user(part(**file))])
    for k, data in [
        ('raw-empty',''),('single','A'),('omitted-pad','YQ'),('newline',pdf+'\n'),
        ('spaced',' '+pdf[1:]),('badalphabet','-w=='),('midpad','A=AA'),('pad1','AAB='),
        ('pad2','AB=='),('upper','data:APPlication/PDF;CHARSET=UTF-8;BASE64,eA=='),
        ('ok','data:application/pdf;base64,AA=='),('empty-uri','data:application/pdf;base64,'),
        ('wrong-prefix','DATA:application/pdf;base64,'+pdf),('plain','data:application/pdf,'+pdf),
        ('comma','data:application/pdf;base64'),('empty-mime','data:;base64,'+pdf),
        ('many-slash','data:x/y/z;base64,'+pdf),('wrong-charset','data:x/y;charset=ascii;base64,'+pdf),
        ('mime-unicode','data:K/y;base64,'+pdf),('mime-lf','data:x/y;base64\n,'+pdf),
        ('mime255','data:a/'+'b'*253+';base64,'+pdf),('mime256','data:a/'+'b'*254+';base64,'+pdf),
        ('short-header','data:a/+.-;base64,'+pdf),('pdf-magic-wins','data:video/webm;base64,'+pdf),
    ]:
        yield k,dict(messages=[user(part(file_data=data,filename='a.pdf'))])
    for k, raw in [('zip',b'PK\x03\x04'),('zip-empty',b'PK\x05\x06'),
        ('ole',bytes.fromhex('d0cf11e0a1b11ae1')),('rtf',b'{\\rtf'),('ebml',bytes.fromhex('1a45dfa3')),
        ('short-brand',b'0000ftypabc'),('ftyp',b'0000ftypisom'),('heic',b'0000ftypheic'),
        ('extended-brand',struct.pack('>I4sQ4s',1,b'ftyp',20,b'isom')),
        ('quicktime',struct.pack('>I4sQI4sc',16,b'moov',0,9,b'mdat',b'a')),
        ('quicktime-large',struct.pack('>I4sQQI4sc',1,b'moov',24,0,0,b'mdat',b'a')),
        ('truncated-atom',struct.pack('>I4sQI4s',16,b'moov',0,9,b'mdat'))]:
        yield k,dict(messages=[user(part(file_data=encode(raw),filename='a.pdf'))])
    if large:
        def fill(n):
            return part(file_data=encode(b'%PDF-'+b'x'*(n-5)))
        for n in (50000000,50000001):
            yield str(n), dict(messages=[user(fill(24500000)),user(fill(n-24500000))])


def page(body, original):
    data=[]
    for n,m in enumerate(body['messages']):
        item=dict(id='chatmsg_'+hashlib.sha256(f'{CID}:{n}'.encode()).hexdigest(),role=m['role'],
                  content=None,content_parts=m['content'])
        if original:item['original_content_parts']=m['content']
        data.append(item)
    return dict(object='list',data=data,first_id=data[0]['id'],last_id=data[-1]['id'],has_more=False)


def compare(phase):
    sys.path[:0]=[str(ROOT),str(ROOT/'docs/evidence/serve-assistant-history-relations-20261216')]
    from relations import schemas
    from tools.serve_protocol.check_contract import Validator,load_validators
    from tools.serve_chat_storage.python_client import stored_messages_validator
    from tools.ci.selected_unit import schema_versions_match
    assert schema_versions_match()
    validators={n:Validator(s) for n,s,_ in schemas(ROOT/'docs') if n not in ('text','messages')}
    validators['helper']=stored_messages_validator()
    validators.update({'ref-'+n:v for n,v in load_validators().items() if n in ('chat','preflight')})
    if phase=='before':
        assert hashlib.sha256((HERE/'probe').read_bytes()).hexdigest()==json.loads((HERE/'probe-build.json').read_bytes())['sha256']
    else:prior=json.loads((HERE/'before.json').read_bytes())
    result={}
    bad={}
    for k,body in inputs(True):
        raw=json.dumps(body,separators=(',',':')).encode()
        sha=hashlib.sha256(raw).hexdigest()
        if phase=='before':
            out=subprocess.run([HERE/'probe'],input=raw+b'\n',capture_output=True,timeout=40)
            if out.returncode:raise RuntimeError((k,out.returncode,out.stderr[:250]))
            native=out.stdout.decode().strip()
        else:
            assert prior[k]['sha']==sha
            native=prior[k]['native']
        ok=native.startswith('source ')
        row=result[k]=dict(sha=sha,native=native,checks={})
        for n,v in validators.items():
            for original in ([False,True] if n in ('helper','application','stored') else [None]):
                value=page(body,original) if original is not None else (dict(request=body) if 'preflight' in n else body)
                outcome=v.is_valid(value)
                code=n+('-original' if original else '')
                row['checks'][code]=outcome
                if outcome!=ok:bad.setdefault(k,[]).append(code)
        print(k,native,len(bad.get(k,[])),flush=True)
        if phase=='before':(HERE/'partial.json').write_text(json.dumps(result))
    (HERE/(phase+'.json')).open('x').write(json.dumps(result))
    print('cases',len(result),'bad',len(bad),'differences',sum(map(len,bad.values())),flush=True)
    if phase!='before':assert not bad,bad


if __name__=='__main__':compare(sys.argv[1])
