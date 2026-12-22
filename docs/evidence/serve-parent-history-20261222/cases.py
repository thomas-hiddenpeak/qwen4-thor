"""Bind the real two-stage project query to resolved and deliberately opaque histories."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-sdk-parsed-20261222'
STATES = ('original','failed','truncated')
RULES = ('verified','opaque','different','ended','missing','reordered','wrong-child',
         'different-owner','pending','incomplete-program','settled','reference','new','unknown-child','next-child','late-child')


def cases():
    data = runpy.run_path(str(BASE/'cases.py'))['fixtures'](BASE.parent)
    program,child = data['parent']['output']
    first = dict(type='message',role='user',content=data['initial']['input'])
    for key in ('previous_response_id','conversation'):
        token = data['parent']['id'] if key=='previous_response_id' else 'conv_register'
        for state in STATES:
            for rule in RULES:
                chain = [first,program,child]
                req = deepcopy(data['request'])
                submission = req['input'][0]
                capture = deepcopy(data['plan'][state])
                frames = capture['events']
                reply = frames[-1]['response']
                target = reply['output'][0]
                ref = {}
                if key=='conversation':
                    req.pop('previous_response_id')
                    req[key] = token
                    for event in frames:
                        if 'response' in event:
                            event['response'].update(previous_response_id=None,conversation=dict(id=token))
                if rule=='different':
                    target['call_id'] = 'call_prog_missing'
                if rule in ('ended','late-child'):
                    chain.extend([submission,dict(target,id='prog_out_prior')])
                    req['input'] = 'continue'
                if rule=='missing':
                    chain = []
                    req['input'] = 'continue'
                if rule=='reordered':
                    chain = [first,child,program]
                if rule=='wrong-child':
                    submission['call_id'] = 'not_the_child'
                if rule=='different-owner':
                    chain.append(dict(program,id='prog_other',call_id='other'))
                    submission['caller']['caller_id'] = 'other'
                if rule in ('pending','incomplete-program'):
                    req['input'] = 'continue'
                    if rule=='incomplete-program':
                        target['status'] = 'incomplete'
                if rule=='settled':
                    chain.append(submission)
                    req['input'] = 'continue'
                if rule=='reference':
                    ref['referenced_items'] = [dict(submission,id='resolved_result')]
                    req['input'] = [dict(type='item_reference',id='resolved_result')]
                if rule in ('new','unknown-child'):
                    chain = []
                    req['input'] = 'continue'
                if rule=='new':
                    reply['output'].insert(0,program)
                    for event in frames[2:-1]:
                        event['output_index'] += 1
                    frames[2:2] = [dict(e,output_index=0,item=program) for e in frames[2:4]]
                if rule in ('unknown-child','next-child','late-child'):
                    follow = dict(child,id='fc_follow',call_id='call_follow')
                    reply['output'] = [follow]
                    # AppendProgramItems adds a complete child. CloseItem emits
                    # arguments.done between the two item events without deltas.
                    args = dict(type='response.function_call_arguments.done',output_index=0,
                                item_id=follow['id'],name=follow['name'],arguments=follow['arguments'])
                    frames[2:-1] = [dict(frames[2],item=follow),args,dict(frames[3],item=follow)]
                for i,e in enumerate(frames):
                    e['sequence_number'] = i
                    if e.get('item',{}).get('type')=='program_output':
                        e['item'] = deepcopy(target)
                history = None if rule=='opaque' else dict(inherited={key:token,'items':chain},**ref)
                yield '/'.join((key,state,rule)),dict(request=req,history=history,events=frames)
