"""Use the saved TLS bytes as the oracle and exercise SDK HTTP adapters offline."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-stored-receipt-recovery-20261216'
DENSE = HERE.parent / 'serve-dense-object-reply-20261217'


def cases():
    b = json.loads(gzip.decompress((PRIOR/'observation.json.gz').read_bytes()))['after']['business']
    receipt = json.loads(b['wire']['capabilities'])['application_state']['stored_write_receipts']
    rows = []
    for r in b['requests']:
        if not (r['name'].endswith('-lookup') or r['status'] == 409):
            continue
        body = json.loads(r['body'])
        assert body.pop('q4t_replay_only') is True
        answer = json.loads(b['wire'][r['name']])
        expect = 'ok' if r['status']==200 else answer['error']['code']
        rows.append(dict(name=r['name'], path=r['path'], key=r['stored'], body=body,
                         status=r['status'], reply=answer, expect=expect))
    assert len(rows)==18
    append = next(r for r in rows if r['name'].endswith('-append-lookup'))
    for i,query in enumerate(('include%5B%5D=file_search_call.results&include%5B%5D=web_search_call.results',
                              'include=message.output_text.logprobs','include[]=reasoning.encrypted_content')):
        rows.append(dict(append,name='query-'+str(i),path=append['path']+'?'+query))
    dense = json.loads(gzip.decompress((DENSE/'wire.json.gz').read_bytes()))
    for code in ('object_reply_memory_exhausted','object_commit_unknown','object_write_memory_exhausted'):
        answer = json.loads(dense['append.wire'])
        answer['error']['code'] = code
        rows.append(dict(append,name=code,status=503,reply=answer,expect=code))
    rows.append(dict(append,name='disconnect',status=0,reply=None,expect='disconnect'))
    for i,change in enumerate(('first_id','last_id','has_more','text','count','type')):
        changed=deepcopy(append['reply'])
        if change=='count':
            changed['data']=[]
        elif change=='text':
            changed['data'][0]['content'][0]['text']='wrong'
        elif change=='type':
            changed['data'][0]['type']='custom_tool_call'
        else:
            changed[change]=True if change=='has_more' else 'wrong'
        rows.append(dict(append,name='page-'+change,reply=changed,expect='protocol'))
    for op in ('create','conversation','chat'):
        row=next(r for r in rows if r['name'].endswith('-'+op+'-lookup'))
        for field,value in [('id','wrong'),('object','response'),('metadata',{'writer':'later'})]:
            rows.append(dict(row,name=op+'-'+field,reply=dict(row['reply'],**{field:value}),expect='protocol'))
    return dict(receipt=receipt,rows=rows)
