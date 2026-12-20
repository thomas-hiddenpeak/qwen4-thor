"""Recorded q4t jobs and metadata, plus explicitly constructed failure cases."""
from base64 import b64encode
from copy import deepcopy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
INDEX = HERE.parent/'serve-batch-result-index-20261221'
NATIVE = HERE.parent/'serve-batch-public-api-cpu-20261111/native-sdk.json'
sys.path.insert(0,str(INDEX))
from cases import fixtures, BATCH


def wire(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def encoded(value):
    return b64encode(value).decode('ascii')


def scenarios():
    rows = {}
    valid, invalid = fixtures()

    def add(name, sample, files, *, index=None):
        job = sample['batch']
        path = '/snapshot/v1/'
        targets = [path+'batches/'+sample['batch_id']] + [path+'files/'+f['id'] for f in files]
        replies = [dict(code=200,raw=wire(obj),headers={}) for obj in (job,*files)]
        case = dict(batch_id=sample['batch_id'],request=sample['request'],targets=targets,
                    replies=replies,expected='accept',value=dict(batch=job,files=files))
        if index:
            case['index'] = index
            case['input'] = encoded(sample['input_bytes'])
            case['chunks'] = {f['file']['id']:encoded(f['chunks']) for f in sample['files']}
        rows[name] = case

    # File and Batch objects here were captured on the same native CPU request sequence.
    log = json.loads(NATIVE.read_bytes())['requests']
    objects = [r['response'] for r in log if r['method']=='GET' and r['status']==200 and 'response' in r]
    job = next(o for o in objects if o.get('output_file_id'))
    info = next(o for o in objects if o.get('id')==job['output_file_id'])
    request = {key:job[key] for key in ('endpoint','input_file_id','completion_window','metadata')}
    request['output_expires_after'] = dict(anchor='created_at',seconds=3600)
    add('native',dict(batch=job,batch_id=job['id'],request=request),[info])
    for key in ('chat','program','cancel','rollback','embedding-cancel','custom-ttl','expired','alias-responses'):
        row = valid[key]
        add(key,row,[v['file'] for v in reversed(row['files'])],index=key)
    for key,suffix in [('initial','create'),('running','poll-0')]:
        job = json.loads((BATCH/f'chat-{suffix}.wire').read_bytes())
        add(key,dict(valid['chat'],batch=job),[])
    for key in ('capacity','unsettled'):
        add(key,invalid[key],[])

    def negative(name, step=0, outcome='reject', base='chat'):
        item = rows[name] = deepcopy(rows[base])
        item['expected'] = outcome
        del item['value']
        item['targets'] = item['targets'][:step+1]
        return item

    negative('id-before-get',-1)['batch_id'] += '?extra=true'
    negative('request-before-get',-1)['request']['q4t_replay_only'] = True
    negative('id-mismatch')['batch_id'] = 'batch_'+'0'*32
    rows['id-mismatch']['targets'][0] = '/snapshot/v1/batches/'+rows['id-mismatch']['batch_id']
    negative('wrong-input')['request']['input_file_id'] = 'file_other'
    negative('wrong-metadata',base='native')['request']['metadata']['fixture'] = 'wrong'
    negative('wrong-expiry',1,base='native')['request'].pop('output_expires_after')
    for key in ('native','custom-ttl'):
        item = rows['integral-'+key] = deepcopy(rows[key])
        item['request']['output_expires_after']['seconds'] = 3600.0
    for key,value in [('low',3599.0),('high',2592001.0),('bool',True),('fraction',3600.1)]:
        item = negative('invalid-ttl-'+key,-1,base='native')
        item['request']['output_expires_after']['seconds'] = value
    for step in range(3):
        def change(label):
            return negative(f'{step}/{label}',step)['replies'][step]
        for status in ('lost',307,401,404,429,503):
            item = negative(f'{step}/http-{status}',step,str(status))['replies'][step]
            item.update(code=status,raw=wire(dict(error=dict(code='controlled_error',message='fixture'))))
        for code in (202,206):
            change(str(code))['code'] = code
        for key,value in [('content-length','1'),('content-range','bytes 0-9/10'),('content-type','text/plain')]:
            change(key)['headers'][key] = value
        duplicate = change('duplicate')
        duplicate['raw'] = r'{"\u0069d":"other",'+duplicate['raw'][1:]
        fractional = change('fraction')
        key = 'created_at' if not step else 'bytes'
        obj = json.loads(fractional['raw'])
        token = f'"{key}":{obj[key]}'
        fractional['raw'] = fractional['raw'].replace(token,token+'.00000000000000000001',1)
        change('incomplete')['raw'] = '{"id":'
        if step:
            for key,value in [('id',rows['chat']['value']['files'][2-step]['id']),('filename','other.jsonl'),
                              ('purpose','batch'),('status','deleted'),('bytes',0),('expires_at',1)]:
                fault = change('wrong-'+key)
                fault['raw'] = wire(dict(json.loads(fault['raw']),**{key:value}))
    return rows
