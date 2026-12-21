"""Exercise immutable managed pairs across JSON, interrupted streams and recovery."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SEEDS = runpy.run_path(str(HERE.parent/'serve-client-action-receipts-20261221/cases.py'))
TAGS = SEEDS['BASE']['BASE']['TAGS']


def pairs():
    # The Agents session projection parses arguments and drops the result
    # name. Restore the two fields written by ResponsesExecution.
    path = HERE.parent/'serve-hosted-skill-archives-20261130/native-tool-call.json'
    native = json.loads(path.read_bytes())['model_session']
    call, result = native['call'], native['output']
    assert call['turn_id'] == result['turn_id'] and call['call_id'] == result['call_id']
    assert json.loads(result['output'])['path'] == call['arguments']['path']
    common = ('id','type','call_id','status')
    yield ('skill', dict({k:call[k] for k in common}, name=call['name'],
                         arguments=json.dumps(call['arguments'],separators=(',',':'))),
           dict({k:result[k] for k in common}, name=call['name'], output=result['output']))
    # Other families use the native writer's shape with synthetic identifiers.
    for label, prefix, name, owner in (
            ('automation','agentauto_', 'manage_automation', None),
            ('root','agentop_root_', 'multi_agent_close_subagent', 'root'),
            ('child','agentop_child_', 'multi_agent_resume_subagent', 'root/reader')):
        fields = dict(name=name,call_id='known',status='completed')
        data = dict(error='tool_call_budget_exhausted')
        if owner:
            data = dict(owner=owner,result=data)
        yield (label, dict(fields,type='function_call',id=prefix+'a',arguments='{}'),
               dict(fields,type='function_call_output',id=prefix+'b',output=json.dumps(data)))


def frame(kind, seq, **values):
    if 'agent' in values.get('item',{}):
        values['agent'] = values['item']['agent']
    payload = json.dumps(dict(type=kind,sequence_number=seq,**values))
    return f'event: {kind}\r\ndata: {payload}\r\n\r\n'


def variant(row, status, output, edit):
    mode = row['mode']
    resource = dict(json.loads(row['saved']),status=status,output=output)
    if status == 'failed':
        resource['error'] = dict(code='server_error',message='stopped')
    elif status == 'incomplete':
        resource['incomplete_details'] = dict(reason='max_output_tokens')
    row['saved'] = json.dumps(resource)
    if mode in ('get','key-json'):
        return
    # Mimic AppendAgentItem. Interrupt the first pair or cut after a
    # different action. A same-ID lookup must verify the whole output.
    indices = [1,0] if edit == 'reversed-events' else [0,1]
    items = [(i,edge) for i in indices for edge in ('added','done')]
    if len(output)==4:
        second = [(i+2,edge) for i,edge in items]
        if edit=='nested':
            items[1:1] = second
        elif edit=='later-first':
            items = second+items
        else:
            items.extend(second)
    if edit=='between':
        items = [(i,edge) for i in range(6) for edge in ('added','done')]
    events = [frame('response.output_item.'+edge,n,output_index=i,item=output[i])
              for n,(i,edge) in enumerate(items,2)]
    row['last'] = len(events)+2
    terminal = frame('response.'+status,row['last'],response=resource)
    if mode == 'numeric':
        if edit=='between':
            row.update(after=5,wire=''.join(events[4:])+terminal)
        else:
            row.update(after=4,wire=events[-1]+terminal)
    else:
        start = row['wire'].split('event: response.output_item.added',1)[0]
        prefix = ''.join(events[:8]) if edit=='between' else events[0]
        row['wire'] = start + (prefix if mode=='lookup' else ''.join(events)+terminal)


def cases():
    rows = {}
    families = list(pairs())
    for name, seed in SEEDS['cases']().items():
        if not name.startswith('computer-hidden/'):
            continue
        mode = seed['mode']
        for status in ('failed','incomplete','cancelled'):
            if status == 'cancelled' and mode not in ('get','key-json'):
                continue
            for family, call, result in families:
                edits = {'pair':[call,result], 'target':[call,dict(result,call_id='different')]}
                if family in ('root','child'):
                    data = json.loads(result['output'])
                    data['owner'] = 'root/reader' if family == 'root' else 'root'
                    edits['owner'] = [call,dict(result,output=json.dumps(data))]
                if mode in ('get','key-json'):
                    edits.update(orphan=[result], open=[call], empty=[], reverse=[result,call],
                                 duplicate=[call,result,dict(call,id=call['id']+'2'),dict(result,id=result['id']+'2')])
                elif mode in ('stream','key-stream'):
                    edits['reversed-events'] = [call,result]
                if family=='child':
                    deep = dict(owner='root'+('/'+'a'*64)*4,result={})
                    edits['deep'] = [call,dict(result,output=json.dumps(deep))]
                    edits['disabled'] = [call,result]
                if mode in ('stream','key-stream') and family=='skill':
                    tail = [dict(x,id=x['id']+'b',call_id='next') for x in (call,result)]
                    for label in ('two','nested','later-first'):
                        edits[label] = [call,result,*tail]
                if mode in ('get','key-json') and family=='skill':
                    for label, key in [('shared',call['call_id']),('other','separate')]:
                        fields = dict(agent=dict(agent_name='root'),action='list_agents',call_id=key)
                        action = dict(fields,id='a',type='multi_agent_call',arguments='{}')
                        receipt = dict(fields,id='b',type='multi_agent_call_output',
                                       output=[dict(type='output_text',text='{"agents":[]}')])
                        edits[label] = [call,result,action,receipt]
                if mode in ('numeric','lookup') and family=='skill':
                    # The cut lies outside the four immutable frames.
                    fields = dict(agent=dict(agent_name='root'),action='list_agents',call_id='separate')
                    action = dict(fields,id='a',type='multi_agent_call',arguments='{}')
                    receipt = dict(fields,id='b',type='multi_agent_call_output',
                                   output=[dict(type='output_text',text='{"agents":[]}')])
                    tail = [dict(x,id=x['id']+'b',call_id='next') for x in (call,result)]
                    edits['between'] = [call,result,action,receipt,*tail]
                for edit, output in edits.items():
                    row = deepcopy(seed)
                    row['body'].update(input='lookup',session='test',tools=[])
                    if edit in ('disabled','shared','other','between'):
                        row['body']['multi_agent'] = dict(enabled=edit!='disabled')
                    row.update(include=[],calls=[],baseline=status,
                               target=status if edit in ('pair','empty','deep','other','two','between') else 'rejected')
                    variant(row,status,output,edit)
                    key = '/'.join((status,family,edit,name.split('/')[-1]))
                    assert key not in rows
                    rows[key] = row
    return rows
