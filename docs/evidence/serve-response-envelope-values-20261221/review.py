"""Independent first-review counterexamples. Retain both old and fixed outcomes."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify
from cases import fixture

DATA = HERE / 'review.json.gz'


def samples():
    batch = fixture()
    references = [row for row in batch['rows'] if row['name'].endswith('/original')]
    rows = []
    for ref in references:
        stream = ref['action'] in ('resume','stream')
        lines = ref['raw'].split('\r\n') if stream else [ref['raw']]
        snapshots = [i for i,s in enumerate(lines) if s.startswith('data: {') and
                     'response' in json.loads(s[6:])] if stream else [0]

        def change(tag, field, token, valid, *, sparse=False):
            index = snapshots[0 if sparse else -1]
            raw = json.loads(lines[index][6:] if stream else lines[index])
            response = raw['response'] if stream else raw
            if sparse:
                assert response['status']=='in_progress'
                for key in ('object','output','created_at'):
                    response.pop(key)
                owner = response
            else:
                error = dict(type='error',code='busy',message='busy')
                response['moderation'] = dict(input=error,output=error)
                owner = dict(input_tokens=0,output_tokens=0,total_tokens=0,model_steps=0)
                response['q4t_moderation_usage'] = owner
            if field:
                assert field in owner
                owner[field] = '@fault@'
            parts = list(lines)
            parts[index] = ('data: ' if stream else '') + json.dumps(raw).replace('"@fault@"',token)
            rows.append(dict(ref,name=ref['name'].split('/')[0]+'/'+tag,raw='\r\n'.join(parts),
                             valid=valid,early=sparse))

        if len(snapshots)>1:
            change('progress',None,'',True,sparse=True)
            for field, token in [('background','0'),('top_logprobs','false'),
                                 ('max_output_tokens','32.00000000000000001'),('temperature','1e-400')]:
                change('progress-'+field,field,token,False,sparse=True)
        change('moderation',None,'',True)
        for field in ('input_tokens','output_tokens','total_tokens','model_steps'):
            for tag, token, valid in [('round','1e-400',False),('zero','0.0',True),('flag','false',False)]:
                change(field+'-'+tag,field,token,valid)
        change('steps-limit','model_steps','3',False)
        change('wrong-total','total_tokens','1',False)
    return dict(batch,rows=rows)


def check():
    rows = samples()
    versions = dict(old=json.loads((HERE/'pre.json').read_bytes()),new=verify.receipts()['new'])
    assert versions['old']['previous_archive_sha256']==verify.receipts()['old']['final_archive_sha256']
    if len(sys.argv)==3:
        result = verify.collect(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]),rows,
                                packages=versions,prior='pre')
        result['archives'] = {k:v['final_archive_sha256'] for k,v in versions.items()}
    else:
        result = json.loads(gzip.decompress(DATA.read_bytes()))
    counts = verify.audit(result,rows,versions)
    assert len(rows['rows']) == 165
    assert counts==dict(accepted=530,rejected=1120,old_false_reject=320,
                        old_false_accept=188,old_false_terminal=52)
    print('1650 review pairs and 330 no-source controls', dict(counts))
    if len(sys.argv)==3:
        DATA.write_bytes(gzip.compress(json.dumps(result,sort_keys=True,separators=(',',':')).encode(),mtime=0))


if __name__ == '__main__':
    check()
