"""Read-only fixtures for the low-level, single POST replay helper."""
import json
from pathlib import Path
import sys

def fixtures():
    root=Path.cwd()
    sys.path.insert(0,str(root/'docs/evidence/serve-response-media-views-20261218'))
    from views import cases
    rows=[]
    target='/v1/conversations/conv_reference/items'
    query='?include%5B%5D=message.input_image.image_url'
    def add(name,row,expected,include=False,reference=None):
        rid=row['id']
        page=dict(object='list',has_more=False,first_id=rid,last_id=rid,data=[row])
        rows.append(dict(name=name,body=dict(items=[reference or dict(type='item_reference',id=rid)]),
                         target=target+(query if include else ''),key='test-recovery',reply=page,expected=expected))

    examples={}
    for name,row,expected in cases():
        if row['type']=='custom_tool_call_output':
            del row['status']
        examples[name]=row
        include=bool(row.get('content',[{}])[0].get('image_url'))
        add(name,row,expected,include)
    hidden=examples['original-hidden']
    visible=examples['original-included']
    rid=hidden['id']
    add('hidden-instead-of-requested-url',hidden,False,True)
    add('unrequested-url',visible,False)
    add('implicit-id',hidden,True,reference=dict(id=rid))
    add('null-id-selector',hidden,True,reference=dict(type=None,id=rid))
    add('old-truncated-message',dict(type='message',id=rid),False)
    add('empty-text',dict(hidden,content=[dict(type='input_text',text='')]),True)
    add('missing-text',dict(hidden,content=[dict(type='input_text')]),False)
    add('unresolved',dict(type='item_reference',id=rid),False)
    add('missing-tool-result',dict(type='function_call_output',status='completed',id=rid),False)
    add('valid-tool',dict(type='function_call',name='read',arguments='{}',call_id='tc',status='completed',id=rid),True)
    add('missing-tool-arguments',dict(type='function_call',name='read',call_id='tc',status='completed',id=rid),False)
    add('bad-phase',dict(hidden,phase='invalid'),False)
    add('bad-status',dict(hidden,status='deleted'),False)
    add('bad-role',dict(hidden,role='unrelated'),False)
    add('false-key',dict(hidden,id='other'),False,reference=dict(id=rid))
    for value,valid,name in [('AA==',True,'one-byte'),('AB==',False,'noncanonical'),('AAB=',False,'noncanonical-short'),
                             ('AAA=',True,'two-bytes'),('AAAA\n',False,'tail-newline'),
                             ('data:text/plain;charset=utf-8;base64,YQ==',True,'inline-file'),
                             ('data:text/plain;charset=ascii;base64,YQ==',False,'file-charset')]:
        add(name,dict(hidden,content=[dict(type='input_file',file_data=value)]),valid)
    writes=dict(application_state=dict(stored_write_receipts=dict(header='Idempotency-Key',
        match='same_client_key_target_and_body', lookup_field='q4t_replay_only',lookup_value=True,
        missing_receipt='stored_write_outcome_unknown',post_paths=['/v1/conversations/{conversation_id}/items'])))
    return dict(rows=rows,writes=writes)
