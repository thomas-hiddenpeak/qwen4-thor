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
    yield from extra_cases()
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

MCP_CONFLICTS = ('mcp-name','mcp-label','mcp-arguments','mcp-choice','mcp-receipt','mcp-without-proposal',
                 'mcp-denied','mcp-executed','mcp-result-invalid','mcp-result-content',
                 'mcp-cut-label','mcp-cut-name','mcp-cut-args','mcp-cut-two')
MCP_OK = ('mcp-same','mcp-unrelated','mcp-unresolved','mcp-partial','mcp-prior','mcp-no-history',
          'mcp-result-approved','mcp-cut-match','mcp-cut-unresolved','mcp-cut-no-decision')


def extra_cases():
    proposal = dict(type='mcp_approval_request',id='ask',server_label='project',name='read',arguments='{}')
    choice = dict(type='mcp_approval_response',approval_request_id='ask',approve=True)
    call = dict(proposal,type='mcp_call',id='call',approval_request_id='ask',status='completed',output='record')
    for rule in ('previous-target','previous-no-history',*MCP_CONFLICTS,*MCP_OK):
        for route in ('ordinary','beta'):
            body = dict(input=[choice.copy()],previous_response_id='resp_previous',background=True,store=True)
            rid = 'resp_current'
            items = [proposal.copy()]
            history = dict(inherited=dict(previous_response_id='resp_previous',items=items))
            approvals = [proposal.copy()]
            if rule.startswith('previous-'):
                rid = 'resp_previous'
                body['input'] = 'status'
                items.clear()
                approvals = None
                if rule=='previous-no-history':
                    history = None
            if rule=='mcp-name':
                approvals[0]['name'] = 'other'
            if rule=='mcp-label':
                items[0]['server_label'] = 'archive'
            if rule=='mcp-arguments':
                items[0]['arguments'] = '{ }'
            if rule in ('mcp-same','mcp-choice'):
                items.append(dict(choice,id='prior',approve=rule=='mcp-same',reason='before'))
            if rule in ('mcp-receipt','mcp-without-proposal'):
                items.append(dict(call,name='other'))
                if rule=='mcp-without-proposal':
                    approvals = None
            if rule=='mcp-denied':
                error = dict(type='mcp_tool_execution_error',content=dict(code='mcp_approval_denied'))
                items.append(dict(call,status='failed',output=None,error=error))
            if rule=='mcp-executed':
                body['input'][0]['approve'] = False
                items.append(call.copy())
            if rule.startswith('mcp-result-'):
                body['input'][0]['approve'] = rule=='mcp-result-approved'
                content = dict(code='mcp_result_invalid',message='MCP result violates the native content contract')
                if rule=='mcp-result-content':
                    content = [dict(type='text',text='read failed')]
                error = dict(type='mcp_tool_execution_error',content=content)
                items.append(dict(call,status='failed',output=None,error=error))
            if rule.startswith('mcp-cut-'):
                cut = dict(call,status='incomplete',output=None,arguments='{')
                if rule=='mcp-cut-label':
                    cut['server_label'] = 'other'
                if rule=='mcp-cut-name':
                    cut['name'] = 'other'
                if rule=='mcp-cut-args':
                    cut['arguments'] = '{"line":'
                if rule in ('mcp-cut-two','mcp-cut-unresolved'):
                    items.clear()
                    approvals = None
                    cut.pop('name')
                    items.append(dict(cut,id='prior',arguments='[' if rule=='mcp-cut-two' else '{"line":'))
                if rule=='mcp-cut-no-decision':
                    body['input'][0]['approve'] = False
                items.append(cut)
            if rule=='mcp-unrelated':
                items.append(dict(choice,id='old',approval_request_id='another',approve=False))
            if rule=='mcp-unresolved':
                history = approvals = None
                body['input'].insert(0,dict(type='item_reference',id='old'))
            if rule=='mcp-no-history':
                history = None
            if rule=='mcp-partial':
                items[0].pop('arguments')
                items.append(dict(type='mcp_call',id='call',approval_request_id='ask',status='failed'))
            if rule=='mcp-prior':
                items.append(call.copy())
            saved = dict(id=rid,object='response',status='cancelled',output=[],store=True,
                         background=True,metadata={},previous_response_id='resp_previous')
            yield 'target/'+rule+'/'+route,dict(body=body,id=rid,beta=route=='beta',history=history,
                                                approvals=approvals,post=saved,stored=saved,lost=False)
