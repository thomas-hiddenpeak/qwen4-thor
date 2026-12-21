"""Check the original early dispatch controls and variants with real input history."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-structured-dispatch-20261220'
BASE = runpy.run_path(str(SOURCE/'cases.py'))
BUILDER = HERE.parent/'serve-tool-result-builder-20261221'


def variants():
    prior = dict(type='function_call', id='fc_prior', name='lookup', arguments='{}',
                 call_id='prior', status='completed')
    custom = dict(type='custom_tool_call', id='tc_prior', name='lookup', input='query',
                  call_id='prior', status='completed')
    receipt = dict(type='function_call_output', id='out', call_id='prior', output='record',
                   status='completed')
    other = dict(receipt, type='custom_tool_call_output')
    direct = dict(type='direct')
    parent = dict(type='program', caller_id='p')
    ref = dict(type='item_reference',id=prior['id'])
    submitted = dict(type='function_call_output', call_id='prior', output='record')
    hidden = dict(type='custom_tool_call_output', id='out', call_id='prior', output='record')
    parts = [dict(type='input_text',text='record'),dict(type='input_image',detail='low',file_id='f')]
    media = dict(receipt,output=parts)
    patch = dict(type='apply_patch_call',id='edit',call_id='prior',status='completed',
                 operation=dict(type='create_file',path='a',diff='text'))
    done = dict(type='apply_patch_call_output',id='q',call_id='prior',status='failed',output=None)
    for label, items, result, ok in [
        ('bound',[prior],receipt,True),
        ('custom',[custom],other,True),
        ('visible',[prior,receipt],dict(receipt,name='lookup',caller=direct),True),
        ('opaque',[ref],receipt,True),
        ('gap',[prior,dict(ref,id='other')],other,False),
        ('unknown',[dict(prior,call_id='distant')],receipt,False),
        ('wrong-name',[prior],dict(receipt,name='unrelated'),False),
        ('wrong-space',[prior],dict(receipt,namespace='elsewhere'),False),
        ('wrong-function',[custom],receipt,False),
        ('wrong-custom',[prior],other,False),
        ('program',[dict(prior,caller=parent)],dict(receipt,caller=parent),True),
        ('wrong-parent',[dict(prior,caller=parent)],dict(receipt,caller=dict(parent,caller_id='q')),False),
        ('duplicate',[prior,dict(prior,id='another')],receipt,False),
        ('default',[prior,submitted],receipt,True),
        ('custom-hidden',[custom,hidden],dict(other,status='incomplete'),True),
        ('custom-incomplete',[custom,dict(other,status='incomplete')],dict(other,status='incomplete'),True),
        ('media-order',[prior,media],dict(receipt,output=[
            dict(text='record',type='input_text'),dict(detail='low',file_id='f',type='input_image')]),True),
        ('visible-parent',[dict(prior,caller=parent),dict(receipt,caller=parent)],receipt,True),
        ('changed-text',[prior,receipt],dict(receipt,output='different'),False),
        ('changed-default',[prior,submitted],dict(receipt,status='in_progress'),False),
        ('changed-status',[prior,receipt],dict(receipt,status='incomplete'),False),
        ('changed-custom',[custom,other],dict(other,output='different'),False),
        ('changed-custom-status',[custom,dict(other,status='incomplete')],other,False),
        ('changed-id',[prior,receipt],dict(receipt,id='other'),False),
        ('changed-media',[prior,media],dict(receipt,output=[parts[0],dict(parts[1],file_id='g')]),False),
        ('changed-order',[prior,media],dict(receipt,output=parts[::-1]),False),
        ('duplicate-result',[prior,receipt,dict(receipt,id='again')],receipt,False),
        ('partial-pair',[patch,done,ref],receipt,False),
        ('partial-action',[ref,patch],other,False),
        ('partial-result',[done,ref],receipt,False),
        ('partial-known',[ref,receipt],receipt,True),
    ]:
        yield label,items,result,ok


def cases():
    old = BASE['cases']()
    data = {}
    for key,row in old.items():
        prefix = key.rsplit('/',1)[0]
        if prefix in ('sibling/collision','sibling/wrong-family','sibling/prior',
                      'review/owner','review/owner-eof','review/unchanged','function/native','custom/native'):
            anchored = prefix in ('function/native','custom/native')
            data[key] = dict(row,baseline=row['expected'],target=row['expected'] if anchored else 'rejected')
        if prefix != 'sibling/prior':
            continue
        for label,items,result,ok in variants():
            case = deepcopy(row)
            case['body']['input'] = items
            raw = json.dumps(json.loads(case['saved'])['output'][1])
            for field in ('wire','saved'):
                assert raw in case[field]
                case[field] = case[field].replace(raw,json.dumps(result))
            data[label+'/'+key.split('/')[-1]] = dict(case,baseline='tool',target='tool' if ok else 'rejected')
    return data


def builders(rows):
    result = {}
    for label,row in rows.items():
        if not label.endswith('/get') or row['baseline'] != 'tool':
            continue
        if label.startswith(('review/','opaque/','gap/','partial-')):
            continue
        for fetch in (False,True):
            item = dict(type='function_call_output',call_id='call_878',output='792')
            name = ('fetch-' if fetch else 'local-')+label[:-4]
            result[name] = dict(resource=json.loads(row['saved']),request=row['body'],results={'call_878':'792'},
                                expected=[item],confirmed=[],get=fetch,valid=row['target']=='tool')
    return result
