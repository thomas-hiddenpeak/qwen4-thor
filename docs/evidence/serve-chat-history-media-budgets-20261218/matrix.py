"""Compare local Chat byte admission on the same bodies at the published ceiling."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE.parent/'serve-assistant-history-relations-20261216')]
from relations import schemas
from tools.serve_protocol.check_contract import Validator, load_validators
from tools.serve_chat_storage.python_client import stored_messages_validator
from tools.ci.selected_unit import schema_versions_match


def parts():
    # Only source admission is tested at 50 MB. Padded bodies are not sent to codecs.
    images = ROOT/'tests/fixtures/file_images'
    png = (images/'original.png').read_bytes()
    jpg = (images/'original.jpg').read_bytes()
    pdf = (ROOT/'tests/fixtures/file_nested/page.pdf').read_bytes()
    encode = lambda data: base64.b64encode(data).decode('ascii')
    def picture(raw, label='png', bare=False):
        data = encode(raw)
        return dict(type='image_url', image_url=dict(url=(
            data if bare else 'data:image/'+label+';base64,'+data)))
    def document(raw):
        return dict(type='file', file=dict(file_data='data:application/pdf;base64,'+encode(raw)))
    p, j, file = picture(png), picture(jpg, 'jpeg'), document(pdf)
    yield 'real', [[p, file], [j]]
    yield 'repeated', [[p, file], [p, file]]
    yield 'unresolved', [[dict(type='file',file=dict(file_id='file_1')), file],
                         [dict(type='image_url',image_url=dict(url='https://example.invalid/i.png')), p]]
    # Reuse a common part for multiple occurrences. Each occurrence is charged.
    size = 12_500_000
    pic = picture(png.ljust(size,b'\0'))
    excess = picture(png.ljust(size+1,b'\0'))
    yield 'images-at', [[pic,pic],[pic,pic]]
    yield 'images-over', [[pic,pic],[pic,excess]]
    last = picture(png.ljust(size-len(pdf),b'\0'))
    more = picture(png.ljust(size-len(pdf)+1,b'\0'))
    yield 'mixed-at', [[pic,pic],[pic,last,file]]
    yield 'file-over', [[pic,pic],[pic,more,file]]
    yield 'image-over', [[file,pic],[pic,pic,more]]
    yield 'raw-image-over', [[file,pic],[pic,pic,picture(png.ljust(size-len(pdf)+1,b'\0'),bare=True)]]


def page(messages, keep):
    rows = []
    for n,msg in enumerate(messages):
        public = []
        for part in msg['content']:
            url = part.get('image_url',{}).get('url','')
            if url.startswith('iVBORw0KGgo'):
                part = dict(part,image_url=dict(url='data:image/png;base64,'+url))
            public.append(part)
        row = dict(id='message_'+str(n),role='user',content=None,content_parts=public)
        if keep:
            row['original_content_parts'] = msg['content']
        rows.append(row)
    return dict(object='list',data=rows,first_id=rows[0]['id'],last_id=rows[-1]['id'],has_more=False)


def run(mode,work):
    assert schema_versions_match()
    validators = {key:Validator(schema) for key,schema,_ in schemas(ROOT/'docs')
                  if key not in ('text','messages')}
    validators['helper'] = stored_messages_validator()
    validators.update({'ref-'+key:v for key,v in load_validators().items() if key in ('chat','preflight')})
    if mode=='before':
        assert hashlib.sha256((work/'probe').read_bytes()).hexdigest()==json.loads((HERE/'probe.json').read_bytes())['binary']
    else:
        original = json.loads((work/'before.json').read_bytes())
    observations = {}
    for name,groups in parts():
        body = dict(messages=[dict(role='user',content=group) for group in groups])
        raw = json.dumps(dict(body,limit=50000000),separators=(',',':')).encode()
        digest = hashlib.sha256(raw).hexdigest()
        if mode=='before':
            proc = subprocess.run([work/'probe'],input=raw+b'\n',capture_output=True,timeout=25)
            assert not proc.returncode,(name,proc.returncode,proc.stderr[:80])
            native = list(map(int,proc.stdout.split()))
        else:
            assert digest==original[name]['input_sha256']
            native = original[name]['native']
        del raw
        assert native[0]==(413 if name.endswith('-over') else 200)
        row = observations[name] = dict(input_sha256=digest,native=native,checks={})
        stored = [page(body['messages'],keep) for keep in (False,True)]
        for key,v in validators.items():
            inputs = stored if key in ('stored','application','helper') else [
                dict(request=body) if 'preflight' in key else body]
            for index,value in enumerate(inputs):
                errors = list(v.iter_errors(value))
                label = key+('-original' if index else '')
                row['checks'][label] = [list(err.absolute_path) for err in errors]
        misses = sum(bool(paths)!=(native[0]==413) for paths in row['checks'].values())
        print(name,native,len(row['checks']),misses,flush=True)
        if mode=='after':
            assert not misses and all(len(paths)<=1 for paths in row['checks'].values())
    with (work/(mode+'.json')).open('x') as f:
        json.dump(observations,f,indent=2)


if __name__=='__main__':
    run(sys.argv[1],Path(sys.argv[2]))
