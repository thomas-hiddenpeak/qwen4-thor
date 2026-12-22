"""Local ledger conflicts during cancellation of a background release lookup."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent/'serve-program-dispatch-20261222'
CONFLICTS = ('wrong-history','missing-reference','extra-reference','duplicate-reference',
             'empty-history','ended-parent','duplicate-parent','replaced-result','dispatch-id',
             'dispatch-tools','dispatch-duplicate','dispatch-missing','approval','approval-invalid',
             'schema-reference','moderation-mode')
OUTCOMES = ('complete','cancelled','no-history','no-proof','reference','opaque','lost','receipt-id','receipt-parent')


def cases():
    for name,entry in runpy.run_path(str(ORIGIN/'cases.py'))['cases']():
        key, state, variant = name.split('/')
        if (state,variant)!=('original','resolved'):
            continue
        for rule in CONFLICTS + OUTCOMES:
            row = deepcopy(entry)
            body,history,receipt = row['request'],row['history'],row['events'][-1]['response']
            rid = receipt['id']
            body['background'] = receipt['background'] = True
            inherited = history['inherited']
            items = inherited['items']
            program = items[1]
            proof = history['program_dispatches'][0]
            approvals = None
            if rule == 'wrong-history':
                inherited[key] = 'another'
            if rule == 'empty-history':
                history = {}
            if rule in ('missing-reference', 'extra-reference', 'duplicate-reference', 'reference'):
                result = dict(body['input'][0],id='item_record')
                if rule!='extra-reference':
                    body['input'][0] = dict(type='item_reference',id='item_record')
                history['referenced_items'] = [] if rule=='missing-reference' else [result]
                if rule=='duplicate-reference':
                    history['referenced_items'].append(deepcopy(result))
            if rule=='ended-parent':
                items.extend([body['input'].pop(), dict(type='program_output',id='done',
                    call_id=program['call_id'],status='completed',result='done')])
                body['input'] = 'status'
            if rule=='duplicate-parent':
                items.append(deepcopy(program))
            if rule=='replaced-result':
                body['input'][0]['output'] = '{"revision":"792"}'
            if rule=='dispatch-id':
                proof['response_id'] = 'resp_other'
            if rule=='dispatch-tools':
                proof['response']['tools'][1]['output_schema'] = dict(type='integer')
            if rule=='dispatch-duplicate':
                history['program_dispatches'].append(deepcopy(proof))
            if rule=='dispatch-missing':
                history.pop('inherited')
            if rule in ('approval','approval-invalid'):
                approvals = [dict(type='mcp_approval_request',id='ask',server_label='docs',
                                  name='read',arguments='{}')] if rule=='approval' else [None]
                history = None
            if rule=='schema-reference':
                body['text'] = dict(format=dict(type='json_schema',name='result',
                                               schema={'$ref':'#/$defs/absent'}))
                receipt['text']['format'] = deepcopy(body['text']['format'])
            if rule=='moderation-mode':
                body['moderation'] = dict(policy=dict(input=dict(mode='unknown')))
            if rule=='no-proof':
                history.pop('program_dispatches')
            if rule=='opaque':
                history = None
                body['input'] = [dict(type='item_reference',id='item_record')]
            if rule=='no-history':
                history = None
            if rule=='cancelled':
                receipt.update(status='cancelled',completed_at=None,usage=None,output=[])
            post = deepcopy(receipt)
            if rule=='receipt-id':
                post['id'] = 'resp_other'
            if rule=='receipt-parent':
                post['output'][0]['caller']['caller_id'] = 'other'
            for beta in (False,True):
                label = '/'.join((key,rule,'beta' if beta else 'ordinary'))
                yield label, dict(body=body,id=rid,beta=beta,history=history,approvals=approvals,
                                  post=post,stored=receipt,lost=rule=='lost')
