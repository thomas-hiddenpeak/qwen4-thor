"""Vary only the original history and its supplemental client action receipt."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = runpy.run_path(str(HERE.parent/'serve-response-result-owners-20261221/cases.py'))
BASE, SOURCE, BUILDER, builders = (PREVIOUS[key] for key in ('BASE','SOURCE','BUILDER','builders'))


def variants():
    ref = dict(type='item_reference', id='hidden')
    common = dict(call_id='prior', status='completed')
    patch = dict(common, type='apply_patch_call', id='edit',
                 operation=dict(type='create_file', path='a', diff='text'))
    local = dict(common, type='local_shell_call', id='local', action=dict(type='exec', command=['read']))
    computer = dict(common, type='computer_call', id='view', pending_safety_checks=[dict(id='check')],
                    action=dict(type='screenshot'))
    failed = dict(common, type='apply_patch_call_output', id='out', status='failed', output=None)
    done = dict(type='local_shell_call_output', id='out', call_id='prior', output='ok')
    screenshot = dict(type='computer_screenshot', file_id='file_1')
    screen = dict(common, type='computer_call_output', id='out', output=screenshot,
                  acknowledged_safety_checks=[dict(id='check')])
    for label, call, receipt, other in [('patch',patch,failed,local), ('local',local,done,computer),
                                        ('computer',computer,screen,patch)]:
        yield label+'-unrelated','lookup',receipt,False
        yield label+'-known',[call],receipt,True
        yield label+'-echo',[call,receipt],receipt,True
        yield label+'-cross',[other],receipt,False
        yield label+'-item',[call,receipt],dict(receipt,id='changed'),False
        yield label+'-duplicate',[call,dict(call,id='duplicate')],receipt,False
        yield 'partial-'+label+'-unknown',[ref],receipt,True
        yield 'partial-'+label+'-owner',[other,ref],receipt,False
        yield 'partial-'+label+'-key',[ref,receipt],dict(receipt,call_id='foreign'),False
        yield 'partial-'+label+'-reused',[ref,receipt],dict(receipt,id='other'),False

    omitted = {key:value for key,value in failed.items() if key!='output'}
    parent = dict(type='program',caller_id='p')
    second = dict(local,id='another',call_id='second')
    legacy = dict(type='local_shell_call_output',id='local',output='ok')
    private = dict(screen,output=dict(type='computer_screenshot',image_url='data:image/png;base64,AA=='))
    redacted = dict(screen,output=dict(type='computer_screenshot'))
    submitted = dict(type='computer_call_output',call_id='prior',output=screenshot,acknowledged_safety_checks=None)
    for row in [
        ('patch-call-id',[patch],dict(failed,id='edit'),False),
        ('patch-no-parent',[dict(patch,caller=parent)],failed,False),
        ('patch-null-parent',[dict(patch,caller=parent),dict(failed,caller=parent)],dict(failed,caller=None),False),
        ('patch-message',[patch,dict(type='message',role='user',id='out',content='help')],failed,False),
        ('patch-proposal',[patch,dict(type='mcp_approval_request',id='out',server_label='demo',
                                      name='lookup',arguments='{}')],failed,False),
        ('computer-call-id',[computer],dict(screen,id='view'),False),
        ('local-call-id',[local],dict(done,id='local'),False),
        ('local-different-call',[local,dict(patch,call_id='edit2')],dict(done,id='edit'),False),
        ('partial-patch-reference',[patch,dict(ref,id='out')],failed,True),
        ('patch-omitted',[patch,omitted],omitted,True),
        ('patch-omit-null',[patch,omitted],failed,False),
        ('patch-null-omit',[patch,failed],omitted,False),
        ('patch-null-empty',[patch,failed],dict(failed,output=''),False),
        ('patch-empty',[patch,dict(failed,output='')],dict(failed,output=''),True),
        ('local-status',[local,done],dict(done,status='incomplete'),False),
        ('local-omit-null',[local,done],dict(done,status=None),False),
        ('local-null',[local,dict(done,status=None)],dict(done,status=None),True),
        ('local-omit-status',[local,dict(done,status='completed')],done,False),
        ('computer-canonical',[computer,submitted],dict(common,type=screen['type'],id='out',output=screenshot),True),
        ('patch-parent',[dict(patch,caller=parent)],dict(failed,caller=parent),True),
        ('patch-other-parent',[dict(patch,caller=parent)],dict(failed,caller=dict(parent,caller_id='q')),False),
        ('patch-outcome',[patch,failed],dict(failed,status='completed'),False),
        ('patch-body',[patch,failed],dict(failed,output='changed'),False),
        ('local-body',[local,done],dict(done,output='changed'),False),
        ('local-alias',[local],dict(done,call_id='local'),False),
        ('local-other-id',[local,second],dict(done,id='another'),False),
        ('local-same',[dict(local,id='prior')],done,True),
        ('local-conflict',[local,dict(second,id='local')],done,False),
        ('local-legacy',[local,legacy],dict(legacy,call_id='local'),True),
        ('local-restored',[local,legacy],dict(legacy,call_id='prior'),True),
        ('local-rewritten',[local,legacy],done,False),
        ('local-return',[local,dict(legacy,id='out')],done,True),
        ('computer-default',[computer,submitted],dict(submitted,id='out',status='completed',
                                                       acknowledged_safety_checks=[]),False),
        ('computer-hidden',[computer,private],redacted,True),
        ('computer-leak',[computer,private],private,False),
        ('computer-file',[computer,screen],dict(screen,output=dict(screenshot,file_id='other')),False),
        ('computer-ack',[computer,screen],dict(screen,acknowledged_safety_checks=[dict(id='other')]),False),
        ('computer-state',[computer,screen],dict(screen,status='incomplete'),False),
        ('partial-local-alias',[local,ref],dict(done,call_id='local'),False),
    ]:
        yield row


def cases():
    data = {}
    for key,row in BASE['cases']().items():
        if not key.startswith('sibling/prior/'):
            continue
        raw = json.dumps(json.loads(row['saved'])['output'][1])
        for label,items,result,ok in variants():
            case = deepcopy(row)
            case['body']['input'] = items
            for field in ('wire','saved'):
                assert raw in case[field]
                case[field] = case[field].replace(raw,json.dumps(result))
            data[label+'/'+key.split('/')[-1]] = dict(case,baseline='tool',target='tool' if ok else 'rejected')
    return data
