"""Real Batch rows plus labelled controls. Rebuild File metadata per batch_results.cpp."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HISTORY = Path('docs/evidence')
BATCH = HISTORY/'serve-batch-business-20261111'
MOD = HISTORY/'serve-moderations-business-20261111'
EMB = HISTORY/'serve-embeddings-business-20261111'
PROGRAM = HISTORY/'serve-program-batch-20261220/https.json.gz'


def digest(data):
    return sha256(data).hexdigest()


def pack(*rows):
    return b''.join((json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode() for row in rows)


def assemble(job, ident, data, output=None, error=None, request=None):
    files = []
    created = job[job['status']+'_at']
    ttl = (request or {}).get('output_expires_after',{}).get('seconds',2592000)
    for lane, raw, suffix in [('error',error,'_errors.jsonl'),('output',output,'_output.jsonl')]:
        if raw is not None:
            info = dict(object='file',id=job[lane+'_file_id'],purpose='batch_output',status='processed',
                        created_at=created,expires_at=created+ttl,
                        filename=ident+suffix,bytes=len(raw))
            files.append(dict(file=info,chunks=raw))
    if request is None:
        request = {k:job[k] for k in ('input_file_id','endpoint','completion_window','metadata')}
    return dict(batch=job,request=request,batch_id=ident,input_bytes=data,files=files)


def samples():
    rows = {}
    for name, n in [('chat',6),('completion',2),('responses',27),('cancel',2),('rollback',3),('batch',79)]:
        root = MOD if name=='batch' else BATCH
        def read(suffix):
            return (root/(name+'-'+suffix)).read_bytes()
        rows['moderations' if root==MOD else name] = assemble(
            json.loads(read(f'poll-{n}.wire')),json.loads(read('create.wire'))['id'],
            read('input.jsonl'),read('output.wire'),read('error.wire') if name=='chat' else None)
    # Only the terminal and result JSONL were retained for embeddings.
    for name,n,lane in [('batch',3,'output'),('cancel',9,'error')]:
        job = json.loads((EMB/f'{name}-poll-{n}.wire').read_bytes())
        example = pack(dict(custom_id=name+'-0',method='POST',url=job['endpoint'],
                            body=dict(model=job['model'],input=['fixture'])))
        rows['embedding-'+name] = assemble(job,job['id'],example,**{lane:(EMB/f'{name}-{lane}.wire').read_bytes()})
    # This trace kept parsed arrays with redacted inputs. Re-encode as JSONL.
    source = json.loads(gzip.decompress(PROGRAM.read_bytes()))[0]['messages']
    rows['program'] = assemble(json.loads(source['poll8'][1]),json.loads(source['batch'][1])['id'],
        pack(*json.loads(source['input'][0])),pack(*json.loads(source['output'][1])),
        pack(*json.loads(source['errors'][1])),json.loads(source['batch'][0]))
    return rows


def fixtures():
    real = samples()
    ok = deepcopy(real)
    cases = {}

    def set_bytes(row, data, pos=-1):
        file = row['files'][pos]
        file['chunks'] = data
        file['file']['bytes'] = len(data)

    def variant(name, base='chat', valid=False):
        item = deepcopy(real[base])
        (ok if valid else cases)[name] = item
        return item

    original = real['chat']
    success = original['files'][1]['chunks']
    failure = original['files'][0]['chunks']
    source = original['input_bytes']
    answer = json.loads(success)
    error = json.loads(failure)
    pinned = variant('exact',valid=True)
    pinned['input_sha256'] = digest(source)
    for file in pinned['files']:
        file['sha256'] = digest(file['chunks'])
    variant('crlf',valid=True)['input_bytes'] = source.rstrip(b'\n').replace(b'\n',b'\r\n')+b'\r'
    multi = variant('unicode',valid=True)
    multi['input_bytes'] = source.replace(b'chat-0','文件🌐'.encode()).replace(b'chat-1',b'__proto__')
    set_bytes(multi,success.replace(b'chat-0','文件🌐'.encode()))
    set_bytes(multi,failure.replace(b'chat-1',b'__proto__'),0)
    no_http = variant('row-error',valid=True)
    set_bytes(no_http,pack(dict(error,response=None,error=dict(code='batch_cancelled',message='stopped'))),0)
    expired = variant('expired',valid=True)
    job = expired['batch']
    job['expired_at'] = job.pop('completed_at')
    job['status'] = 'expired'
    for status in ('failed','incomplete'):
        item = variant('inner-'+status,'cancel',True)
        result = json.loads(item['files'][0]['chunks'])
        body = result['response']['body']
        body['status'] = status
        if status=='failed':
            body['error'] = dict(code='server_error',message='failed')
        else:
            body['incomplete_details'] = dict(reason='max_output_tokens')
        set_bytes(item,pack(result))

    variant('bad-input-pin')['input_sha256'] = '0'*64
    variant('bad-file-pin')['files'][1]['sha256'] = '0'*64
    item = variant('same-size')
    item['files'][1]['sha256'] = digest(success)
    set_bytes(item,success.replace(b'chatcmpl-auto-',b'chatcmpl-autoX',1))
    variant('bad-id')['batch_id'] = 'batch_'+'0'*32
    variant('file-filter')['request']['input_file_id'] = 'other'
    variant('selector')['request']['q4t_replay_only'] = True
    variant('absent')['files'].pop(0)
    item = variant('duplicate-file')
    item['files'].append(item['files'][0])
    variant('missing-row')['input_bytes'] = source.splitlines()[0]
    variant('extra-row')['input_bytes'] += source
    variant('duplicate-key')['input_bytes'] = source.replace(b'chat-1',b'chat-0')
    variant('non-post')['input_bytes'] = source.replace(b'"POST"',b'"GET"')
    variant('other-url')['input_bytes'] = source.replace(b'/v1/chat/',b'/v1/')
    variant('input-bom')['input_bytes'] = b'\xef\xbb\xbf'+source
    variant('blank')['input_bytes'] = b'\n'+source
    variant('invalid-utf8')['input_bytes'] = source.replace(b'chat-1',b'chat-\xff')
    variant('stream')['input_bytes'] = source.replace(b'"body":{',b'"body":{"stream":true,')
    variant('input-dupe')['input_bytes'] = source.replace(b'"method":',b'"m\\u0065thod":"POST","method":')
    for k,v in [('purpose','batch'),('status','deleted'),('id',original['request']['input_file_id']),
                ('filename',original['files'][0]['file']['filename']),('bytes',1),('object','files')]:
        variant('bad-'+k)['files'][1]['file'][k] = v
    variant('oversize')['files'][0]['file']['bytes'] = (8 << 30)+1
    custom = variant('custom-ttl',valid=True)
    custom['request']['output_expires_after'] = dict(anchor='created_at',seconds=3600)
    for i,entry in enumerate(custom['files']):
        entry['file']['created_at'] -= i
        entry['file']['expires_at'] = entry['file']['created_at'] + 3600
    variant('wrong-ttl')['request']['output_expires_after'] = dict(anchor='created_at',seconds=3600)
    variant('error-ttl')['files'][0]['file']['expires_at'] -= 1
    variant('output-ttl')['files'][1]['file']['expires_at'] += 1
    variant('missing-created')['files'][0]['file'].pop('created_at')
    variant('missing-expiry')['files'][1]['file'].pop('expires_at')
    variant('unsafe-ttl')['files'][0]['file'].update(created_at=2**53-1,expires_at=2**53-1+2592000)
    variant('zero-created')['files'][1]['file'].update(created_at=0,expires_at=2592000)
    variant('bool-created')['files'][0]['file'].update(created_at=True,expires_at=2592001)
    for name in ('chat','completion','responses','moderations','embedding-batch'):
        echo = name in ('chat','completion','responses')
        alias = variant('alias-'+name,name,True)
        conflict = variant('wrong-alias-'+name,name)
        inputs = [json.loads(line) for line in alias['input_bytes'].splitlines()]
        names = {}
        for i,row in enumerate(inputs):
            names[row['custom_id']] = row['body']['model'] = f'org/别名-{i}'
        alias['input_bytes'] = conflict['input_bytes'] = pack(*inputs)
        results = [json.loads(line) for line in alias['files'][-1]['chunks'].splitlines()]
        for row in results:
            row['response']['body']['model'] = names[row['custom_id']]
        set_bytes(alias if echo else conflict,pack(*results))
        if name == 'responses':
            row0, row1 = [r['response']['body'] for r in results]
            row0['model'], row1['model'] = row1['model'], row0['model']
            swapped = variant('swapped-alias',name)
            swapped['input_bytes'] = alias['input_bytes']
            set_bytes(swapped,pack(*results))
        if name != 'moderations':
            omitted = variant('omitted-'+name,name,name in ('chat','responses'))
            for row in inputs:
                del row['body']['model']
            omitted['input_bytes'] = pack(*inputs)
    for key,value in [('null',None),('space','bad name'),('long','名'*86)]:
        item = variant('bad-model-'+key)
        sample = [json.loads(line) for line in source.splitlines()]
        sample[0]['body']['model'] = value
        item['input_bytes'] = pack(*sample)
    for name in ('chat','completion'):
        right = variant('explicit-'+name,name,True)
        wrong = variant('bad-echo-'+name,name)
        inputs = [json.loads(line) for line in right['input_bytes'].splitlines()]
        for i,row in enumerate(inputs):
            row['body'].update(request_id=f'task-{i}',cancel_token=str(i)*64)
        right['input_bytes'] = wrong['input_bytes'] = pack(*inputs)
        response = json.loads(right['files'][-1]['chunks'])
        response['response']['body']['id'] = 'task-0'
        set_bytes(right,pack(response))
        del inputs[0]['body']['cancel_token']
        variant('missing-token-'+name,name)['input_bytes'] = pack(*inputs)
    for state,name in [('cancelled','cancel'),('failed','inner-failed'),('incomplete','inner-incomplete')]:
        item = cases['completion-time-'+state] = deepcopy(ok[name])
        result = json.loads(item['files'][0]['chunks'])
        body = result['response']['body']
        body['completed_at'] = body['created_at']
        set_bytes(item,pack(result))
    for key,value in [('id','file_x'),('completed_at',None)]:
        item = variant('invalid-resp-'+key,'responses')
        results = [json.loads(line) for line in item['files'][0]['chunks'].splitlines()]
        results[0]['response']['body'][key] = value
        set_bytes(item,pack(*results))
    item = variant('reused-response','responses')
    results = [json.loads(line) for line in item['files'][0]['chunks'].splitlines()]
    results[1]['response']['body']['id'] = results[0]['response']['body']['id']
    set_bytes(item,pack(*results))
    variant('truncated')['files'][0]['chunks'] = failure[:-1]
    set_bytes(variant('missing-lf'),success[:-1])
    set_bytes(variant('extra'),success+b'\n')
    set_bytes(variant('nested-duplicate'),success.replace(b'"model":',b'"model":"other","model":'))
    set_bytes(variant('invalid-number'),success.replace(b'"status_code":200',b'"status_code":200.000000000000000001'))
    set_bytes(variant('double-result'),success+success)
    set_bytes(variant('wrong-lane'),failure)
    set_bytes(variant('wrong-error-lane'),success,0)
    set_bytes(variant('reordered','responses'),b''.join(reversed(
        real['responses']['files'][0]['chunks'].splitlines(keepends=True))))
    for k,v in [('duplicate-result',dict(id=error['id'])),('bad-result-id',dict(id='r')),
                ('cross-lane',dict(custom_id='chat-1')),('foreign',dict(custom_id='other')),
                ('extra-property',dict(other=True)),('dual-outcome',dict(error=dict(code='bad'))),
                ('neither',dict(response=None))]:
        set_bytes(variant(k),pack(dict(answer,**v)))
    for k,v in [('duplicate-request',dict(request_id=error['response']['request_id'])),
                ('bad-request-id',dict(request_id='r')),('redirect',dict(status_code=307)),
                ('bool',dict(status_code=True)),('empty',dict(body={})),
                ('wrong-model',dict(body=dict(answer['response']['body'],model='other'))),
                ('wrong-object',dict(body=dict(answer['response']['body'],object='response')))]:
        set_bytes(variant(k),pack(dict(answer,response=dict(answer['response'],**v))))
    for k,v in [('pending',dict(status='queued')),('contradiction',dict(error=dict(code='bad'))),
                ('missing-details',dict(status='incomplete')),('no-failure',dict(status='failed'))]:
        row = variant(k,'cancel')
        result = json.loads(row['files'][0]['chunks'])
        result['response']['body'].update(v)
        set_bytes(row,pack(result))
    job = variant('capacity')['batch']
    job.update(status='failed',failed_at=job.pop('completed_at'),errors=dict(object='list',data=[
        dict(code='batch_output_capacity_exceeded',message='partial',line=2)]))
    job = variant('unsettled')['batch']
    job.update(status='finalizing',output_file_id=None,error_file_id=None)
    job.pop('completed_at')
    return ok,cases
