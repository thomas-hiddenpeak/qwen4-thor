"""Replay a pending release lookup with the same local facts as cancellation."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'serve-cancel-preflight-20261222'
RULES = ('complete','opaque','no-history','reference','wrong-history','dispatch-id','dispatch-duplicate',
         'replaced-result','missing-reference','schema-reference','moderation-mode','prior-id','original-id',
         'mcp-same','mcp-name','mcp-denied','mcp-cut-args','mcp-partial','receipt-id','completed','wrong-response','self-parent','original-terminal')


def cases():
    source = dict(runpy.run_path(str(PREV/'cases.py'))['cases']())
    yield from visible(source)
    for rule in RULES:
        parent = 'target' if rule.startswith('mcp-') else 'conversation' if rule in ('original-id','original-terminal') else 'previous_response_id'
        scenario = 'complete' if rule in ('original-id','prior-id','completed','wrong-response','self-parent','original-terminal') else rule
        for state in (('completed',) if rule in ('completed','wrong-response','self-parent','original-terminal') else ('queued','in_progress')):
            for method in ('key','id'):
                for route in ('ordinary','beta'):
                    row = deepcopy(source['/'.join((parent,scenario,route))])
                    body,snap = row['body'],row['stored']
                    body['stream'] = False
                    body.pop('stream_options',None)
                    if state!='completed':
                        snap.update(status=state,completed_at=None,usage=None,output=[])
                    if rule in ('prior-id','self-parent'):
                        row['history'].pop('program_dispatches')
                        snap['id'] = row['id'] = body['previous_response_id']
                    if rule in ('original-id','original-terminal'):
                        proof = row['history']['program_dispatches'][0]
                        snap['id'] = row['id'] = proof['response_id']
                    if rule in ('receipt-id','wrong-response'):
                        if method=='key':
                            snap['previous_response_id'] = 'resp_another'
                        else:
                            snap['id'] = 'resp_another'
                    yield '/'.join((rule,state,method,route)),dict(
                        body=body,stored=snap,history=row['history'],approvals=row['approvals'],
                        id=row['id'],lookup=method=='key',beta=route=='beta')


def visible(source):
    for rule in ('live-program','live-parent','live-schema','live-result','live-altered','live-prior-id',
                 'live-mcp','live-name','live-server','live-unknown','live-args','live-part','live-cut',
                 'live-reused','live-denied','live-calling','live-echo','live-wrong-echo',
                 'live-history','live-history-cut','live-history-args','live-history-name',
                 'live-calling-same','live-calling-space','live-calling-short','live-calling-local',
                 'cancel-agree','cancel-mismatch'):
        for method in ('key','id'):
            for route in ('ordinary','beta'):
                program = rule in ('live-program','live-parent','live-schema','live-result','live-altered','live-prior-id')
                scenario = 'previous_response_id/complete' if program else 'target/mcp-same'
                row = deepcopy(source[scenario+'/'+route])
                body,snap,history = row['body'],row['stored'],row['history']
                body['stream'] = False
                body.pop('stream_options',None)
                if not rule.startswith('cancel-'):
                    snap.update(status='in_progress',completed_at=None,usage=None)
                if program:
                    child = snap['output'][0]
                    if rule=='live-parent':
                        child['caller'] = dict(child['caller'],caller_id='other')
                    if rule=='live-schema':
                        child['arguments'] = '{"extra":1}'
                    if rule=='live-prior-id':
                        child['call_id'] = body['input'][0]['call_id']
                    if rule in ('live-result','live-altered'):
                        result = dict(deepcopy(body['input'][0]),id='record',status='completed')
                        if rule=='live-altered':
                            result['output'] = '{"revision": 0}'
                        snap['output'] = [result]
                elif rule.startswith('cancel-'):
                    if rule=='cancel-mismatch':
                        row['approvals'][0]['name'] = 'other'
                else:
                    item = dict(row['approvals'][0],type='mcp_call',id='call',approval_request_id='ask',
                                status='calling',output=None,error=None)
                    snap['output'] = [item]
                    if rule.startswith('live-calling-'):
                        history['inherited']['items'] = [deepcopy(item)]
                        if rule=='live-calling-local':
                            row['approvals'][0]['arguments'] = '{} '
                        else:
                            row['approvals'] = None
                        if rule=='live-calling-space':
                            item.update(arguments='{} ')
                        if rule=='live-calling-short':
                            item.update(arguments='{',status='in_progress')
                    if rule.startswith('live-history'):
                        row['approvals'] = None
                        history['inherited']['items'] = [dict(item,id='cut',arguments='{"a":',status='incomplete')]
                        item.update(arguments='{"a":1}')
                        if rule=='live-history-cut':
                            item.update(arguments='{',status='in_progress')
                        if rule=='live-history-args':
                            item.update(arguments='{"b":1}')
                        if rule=='live-history-name':
                            item.update(name='other')
                    if rule=='live-name':
                        item['name'] = 'other'
                    if rule=='live-server':
                        item['server_label'] = 'other'
                    if rule=='live-unknown':
                        item['approval_request_id'] = 'other'
                    if rule=='live-args':
                        item['arguments'] = '{ }'
                    if rule in ('live-part','live-cut'):
                        item.update(arguments='{' if rule=='live-part' else '[',status='in_progress')
                    if rule=='live-reused':
                        snap['output'].append(dict(item,id='two'))
                    if rule in ('live-denied','live-calling'):
                        body['input'][0]['approve'] = False
                        history['inherited']['items'][1]['approve'] = False
                        if rule=='live-denied':
                            item.update(status='failed',error=dict(type='mcp_tool_execution_error',
                                content=dict(code='mcp_approval_denied',message='denied')))
                    if rule in ('live-echo','live-wrong-echo'):
                        snap['output'] = [dict(history['inherited']['items'][1],
                                                request_id='ask',approve=rule=='live-echo')]
                yield '/'.join((rule,snap['status'],method,route)),dict(
                    body=body,stored=snap,history=history,approvals=row['approvals'],
                    id=row['id'],lookup=method=='key',beta=route=='beta')

    for execution in ('server','client'):
        tool = dict(type='tool_search',execution=execution)
        body = dict(input='release', background=True, store=True, stream=False, tools=[tool])
        for mode in ('open','payload','mode','id','closed'):
            item = dict(type='tool_search_call', id='ts_a', status='in_progress', execution=execution,
                        call_id='call_a' if execution=='client' else None, arguments={})
            if mode=='payload':
                item['arguments'] = {'paths':['read']}
            if mode=='mode':
                item.update(execution='server' if execution=='client' else 'client',
                            call_id=None if execution=='client' else 'call_a')
            if mode=='id':
                item.update(call_id=None if execution=='client' else 'call_a')
            snap = dict(id='resp_search',object='response',status='in_progress',store=True,background=True,
                        metadata={},tools=[tool],output=[item],completed_at=None,usage=None)
            if mode=='closed':
                snap.update(status='completed',usage=deepcopy(source['previous_response_id/complete/ordinary']['stored']['usage']))
            for method in ('key','id'):
                for route in ('ordinary','beta'):
                    yield '/'.join((execution+'-'+mode,snap['status'],method,route)),dict(
                        body=body,stored=snap,history=None,approvals=None,
                        id=snap['id'],lookup=method=='key',beta=route=='beta')

    for kind in ('function_call','custom_tool_call','computer_call','local_shell_call','tool_search_call'):
        for mode in ('open','repeat'):
            prior = dict(type='function_call',id='prior',call_id='old',name='read',arguments='{}',status='completed')
            result = dict(type='function_call_output',id='out',call_id='old',output='answer')
            body = dict(input=[prior,result],background=True,store=True,stream=False)
            item = dict(type=kind,id='current',call_id='old' if mode=='repeat' else 'fresh',status='in_progress')
            if kind=='function_call':
                item.update(name='read',arguments='{',caller={'type':'direct'})
            if kind=='custom_tool_call':
                item.update(name='read',input='part',caller={'type':'direct'})
            if kind=='computer_call':
                item['pending_safety_checks'] = []
            if kind=='local_shell_call':
                item['action'] = dict(type='exec',command=[],env={})
            if kind=='tool_search_call':
                item.update(execution='client',arguments={})
                body['tools'] = [dict(type='tool_search',execution='client')]
            elif kind=='function_call':
                body['tools'] = [dict(type='function',name='read',parameters=dict(type='object'))]
            else:
                body['previous_response_id'] = 'resp_record'
            snap = dict(id='resp_partial',object='response',status='in_progress',background=True,
                        store=True,metadata={},output=[item],completed_at=None,usage=None)
            for k in ('tools','previous_response_id'):
                if k in body:
                    snap[k] = deepcopy(body[k])
            for method in ('key','id'):
                for route in ('ordinary','beta'):
                    yield '/'.join((kind+'-'+mode,snap['status'],method,route)),dict(
                        body=body,stored=snap,history=None,approvals=None,
                        id=snap['id'],lookup=method=='key',beta=route=='beta')
