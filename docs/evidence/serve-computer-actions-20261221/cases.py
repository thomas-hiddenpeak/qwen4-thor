"""Replay a real query's function with a synthetic computer tool alongside it."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-structured-dispatch-20261220'
BASE = runpy.run_path(str(SOURCE/'cases.py'))
TAGS = BASE['BASE']['TAGS']


def variants():
    new = dict(type='computer')
    old = dict(type='computer_use_preview',environment='browser',display_width=800,display_height=600)
    click = dict(type='click',button='left',x=799,y=599)
    screenshot = dict(type='screenshot')
    check = dict(id='safety',code='review',message='confirm')
    base = dict(type='computer_call',id='cu',call_id='client',status='completed',pending_safety_checks=[])
    preview = dict(base,action=click)
    batch = dict(base,actions=[click,screenshot])
    protected = dict(batch,pending_safety_checks=[check])
    full = [click,dict(type='double_click',x=1,y=2,keys=None),
            dict(type='drag',path=[dict(x=1,y=2),dict(x=4,y=5)]),
            dict(type='keypress',keys=['Tab']),dict(type='move',x=2,y=3),
            screenshot,dict(type='scroll',x=3,y=4,scroll_x=-1,scroll_y=2),
            dict(type='type',text='receipt'),dict(type='wait')]
    for label,tool,action,expected in [
        ('undeclared',None,batch,False),
        ('preview',old,preview,True),
        ('identity',new,dict(batch,id='original'),False),
        ('id-space',new,dict(batch,id='bad id'),False),
        ('id-long',new,dict(batch,id='z'*129),False),
        ('id-limit',new,dict(batch,id='z'*128),True),
        ('echo-same',old,preview,True),
        ('echo-batch',new,batch,True),
        ('echo-missing',old,preview,False),
        ('echo-order',old,preview,False),
        ('echo-size',old,preview,False),
        ('echo-env',old,preview,False),
        ('echo-kind',old,preview,False),
        ('batch',new,batch,True),
        ('all-actions',new,dict(base,actions=full),True),
        ('protected',new,protected,True),
        ('missing',new,base,False),
        ('empty',new,dict(base,actions=[]),False),
        ('both',new,dict(batch,action=click),False),
        ('wrong-single',old,batch,False),
        ('wrong-batch',new,preview,False),
        ('outside',old,dict(base,action=dict(click,y=600)),False),
        ('fraction',new,dict(base,actions=[dict(click,x=0.5)]),False),
        ('drag',old,dict(base,action=dict(type='drag',path=[dict(x=800,y=0)])),False),
        ('key-list',new,dict(base,actions=[dict(type='keypress',keys=[])]),False),
        ('duplicate-check',new,dict(batch,pending_safety_checks=[check,check]),False),
        ('blank-check',old,dict(preview,pending_safety_checks=[dict(id='')]),False),
    ]:
        yield label,tool,action,action,expected
    for label,start,finish in [
        ('order',batch,dict(batch,actions=batch['actions'][::-1])),
        ('position',preview,dict(base,action=dict(click,x=798))),
        ('removed',protected,batch),
        ('changed',protected,dict(batch,pending_safety_checks=[dict(check,message='changed')]))]:
        yield 'stream-'+label,old if start==preview else new,start,finish,False


def cases():
    wire = BASE['BASE']['wire']
    original = BASE['cases']()['sibling/prior/stream']
    data = {}
    for label,tool,observed,terminal,ok in variants():
        frames = [json.loads(s[6:]) for s in original['wire'].splitlines() if s.startswith('data: {')]
        final = frames[-1]['response']
        final['output'][1] = terminal
        body = deepcopy(original['body'])
        if tool:
            body['tools'].append(tool)
        if label=='identity':
            body['input'] = [dict(type='message',role='user',id='original',content='lookup')]
        if label.startswith('echo-'):
            final['tools'] = deepcopy(body['tools'])
            if label=='echo-missing':
                final['tools'].pop()
            if label=='echo-order':
                final['tools'].reverse()
            if label=='echo-size':
                final['tools'][1]['display_width'] = 3
            if label=='echo-env':
                final['tools'][1]['environment'] = 'linux'
            if label=='echo-kind':
                final['tools'][1] = dict(type='computer')
        start = dict(observed,status='in_progress')
        start.pop('action',None)
        start.pop('actions',None)
        start['pending_safety_checks'] = []
        frames[-2:-1] = [dict(type='response.output_item.added',output_index=1,item=start),
                         dict(type='response.output_item.done',output_index=1,item=observed)]
        for mode in ('get','stream','numeric','lookup','key-json','key-stream'):
            cut = len(frames)-2 if mode=='numeric' else 0
            payload = wire(frames[cut:-1] if mode=='lookup' else frames[cut:],cut)
            valid = ok or (label.startswith('stream-') and mode in ('get','key-json'))
            for beta in (False,True):
                key = label+'/'+mode+('-beta' if beta else '')
                data[key] = dict(body=dict(body,stream=mode!='key-json'),rid=final['id'],mode=mode,
                                 saved=json.dumps(final),wire=payload,calls=original['calls'],beta=beta,
                                 after=cut-1 if cut else None,last=len(frames)-1,valid=valid)
    return data
