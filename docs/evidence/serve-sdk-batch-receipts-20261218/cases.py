"""Explicitly distinguish recorded Batch lookups, historic states and mutations."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent/'serve-batch-write-recovery-20261217'


def fixtures():
    wire = json.loads(gzip.decompress((ORIGIN/'wire.json.gz').read_bytes()))
    caps = json.loads(wire['capabilities.wire'])['batches']
    request = json.loads(wire['create.request'])
    rows = []

    def add(name, reply, verdict='accept', code=200, body=request):
        rows.append(dict(name=name, reply=reply, expected=verdict, code=code, body=body))

    for key in ('lookup', 'final', 'foreign-lookup'):
        assert json.loads(wire[key+'.request']) == dict(request,q4t_replay_only=True)
        foreign = key == 'foreign-lookup'
        add('wire/'+key, json.loads(wire[key+'.wire']), '409' if foreign else 'accept', 409 if foreign else 200)
    initial = rows[0]['reply']
    final = rows[1]['reply']
    assert initial['id'] == final['id'] and initial['status']=='validating' and final['status']=='completed'
    pages = {name:json.loads(raw) for name,raw in json.loads(gzip.decompress((HERE/'pages.json.gz').read_bytes())).items()}
    originals = {r['id']:{k:r[k] for k in ('input_file_id','endpoint','completion_window','metadata')}
                 for name,r in pages.items() if name.endswith('-create.wire')}
    assert len(pages)==55 and len(originals)==5
    for name,page in pages.items():
        add('history/'+name, page, body=originals[page['id']])

    stamp = final['completed_at']
    counts = dict(total=2,completed=1,failed=1)
    error = dict(object='list',data=[dict(code='invalid_request',message='bad row',line=1,param=None)])
    partial = dict(final,status='failed',failed_at=stamp,errors=dict(error,data=[
        dict(error['data'][0],code='batch_output_capacity_exceeded',line=2)]),request_counts=counts)
    del partial['completed_at']
    add('control/partial',partial)
    add('control/validation',dict(initial,status='failed',failed_at=stamp,errors=error))
    add('control/expired',dict(initial,status='expired',expired_at=initial['expires_at']))
    add('control/cancelled',dict(initial,status='cancelled',cancelling_at=stamp,cancelled_at=stamp))
    both = dict(final,request_counts=counts,error_file_id='file_'+'e'*32)
    del both['usage']
    add('control/both-files',both)
    finishing = dict(both,status='finalizing',output_file_id=None,error_file_id=None)
    del finishing['completed_at']
    add('control/finalizing',finishing)
    metadata={'项目':'版本','__proto__':'raw','constructor':'native'}
    add('control/nested',dict(final,metadata=metadata),body=dict(request,metadata=metadata,
        output_expires_after=dict(anchor='created_at',seconds=3600)))
    add('control/null',dict(initial,metadata=None),body=dict(request,metadata=None))
    add('control/omitted',dict(initial,metadata=None),body={k:v for k,v in request.items() if k!='metadata'})

    for field,value in dict(id='batch_foreign', object='file', endpoint='/v1/responses',
            input_file_id='file_'+'f'*32, completion_window='12h', metadata={'scope':'different'},
            created_at=True, expires_at=final['expires_at']+1, status='unknown',model=False,
            request_counts=False,output_file_id=None,error_file_id='file_'+'a'*32,
            errors=error,completed_at=0,expired_at=stamp,usage=None).items():
        add('invalid/'+field,dict(final,**{field:value}),'reject')
    for field in ('metadata','in_progress_at','finalizing_at','completed_at','error_file_id','errors'):
        add('invalid/missing-'+field,{k:v for k,v in final.items() if k!=field},'reject')
    for label,changes in (('overrun',dict(total=0)),('limit',dict(total=50001,completed=50001)),
                          ('short',dict(total=2)),('boolean',dict(completed=True)),('negative',dict(failed=-1))):
        add('invalid/'+label,dict(final,request_counts=dict(final['request_counts'],**changes)),'reject')
    for field, value in dict(input_tokens=-1,output_tokens=True,total_tokens=1,
                             input_tokens_details=dict(cached_tokens=10000),
                             output_tokens_details=dict(reasoning_tokens=10000)).items():
        add('invalid/'+field, dict(final,usage=dict(final['usage'],**{field:value})),'reject')
    add('invalid/alias',dict(both,error_file_id=both['output_file_id']),'reject')
    add('invalid/file',dict(final,output_file_id='file_bad'),'reject')
    add('invalid/source-as-output',dict(final,output_file_id=final['input_file_id']),'reject')
    add('invalid/early-file',dict(initial,output_file_id=final['output_file_id']),'reject')
    add('invalid/empty-errors',dict(partial,errors=dict(object='list',data=[])),'reject')
    add('invalid/failed-line',dict(partial,errors=dict(object='list',data=[dict(error['data'][0],line=True)])),'reject')
    for status in (301,302,303,307,308,409,429,503,'lost'):
        add('delivery/'+str(status),dict(error=dict(code='idempotency_key_conflict' if status==409 else 'probe')),
            str(status),status)
    assert len(rows)==len({r['name'] for r in rows})
    return dict(capabilities=dict(batches=caps),key='job',rows=rows)
